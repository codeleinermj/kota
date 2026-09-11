"""Tests HTTP de `POST /crear`, `GET /progreso` (SSE) y `POST /cancelar`.

Usan `ProveedorDeVozFalso` (vía `voz=falso` en el body) y resolución/fps
chicos, el mismo criterio que los tests de integración de `kota.core.render`:
así el render real de punta a punta corre en segundos, no minutos, sin mockear
FFmpeg.
"""

from __future__ import annotations

import io
import json
from pathlib import Path

import pytest
from flask import Flask
from flask.testing import FlaskClient
from PIL import Image

from kota.api.app import crear_app
from kota.cli import construir_proveedor as _construir_proveedor_real
from kota.core.render import MODO_POP_Y_ZOOM
from kota.estilos.catalogo import ID_STICKMAN_DOODLE

GUION_DOS_ESCENAS = (
    "# Uno\nLa primera escena de esta prueba.\n\n# Dos\nLa segunda escena de esta prueba."
)


def _crear_proyecto_listo_para_renderizar(client: FlaskClient) -> str:
    """Crea un proyecto, le guarda el guion (2 escenas) y le sube 2 imágenes chicas."""
    respuesta = client.post("/api/proyectos", json={"nombre": "Test"})
    id_proyecto = respuesta.get_json()["id"]

    client.post(f"/api/proyectos/{id_proyecto}/guion", json={"texto": GUION_DOS_ESCENAS})

    for numero in (1, 2):
        buffer = io.BytesIO()
        Image.new("RGB", (4, 4), (numero * 50, 30, 30)).save(buffer, format="PNG")
        buffer.seek(0)
        client.post(
            f"/api/proyectos/{id_proyecto}/imagenes",
            data={"imagenes": (buffer, f"{numero}.png")},
            content_type="multipart/form-data",
        )
    return id_proyecto


def _eventos_del_stream(texto: str) -> list[dict[str, object]]:
    """Parsea el body de un stream SSE (`data: {...}\\n\\n`) a la lista de payloads."""
    return [
        json.loads(linea.removeprefix("data: "))
        for linea in texto.strip().split("\n\n")
        if linea.startswith("data: ")
    ]


@pytest.fixture
def app(kota_datos_tmp: Path) -> Flask:
    return crear_app()


def test_crear_devuelve_id_de_trabajo_en_curso_y_termina_completado(app: Flask) -> None:
    client = app.test_client()
    id_proyecto = _crear_proyecto_listo_para_renderizar(client)

    respuesta = client.post(
        f"/api/proyectos/{id_proyecto}/crear",
        json={"voz": "falso", "fps": 10, "ancho": 64, "alto": 64},
    )

    assert respuesta.status_code == 202
    cuerpo = respuesta.get_json()
    assert cuerpo["id_trabajo"] == id_proyecto
    assert cuerpo["fase"] == "en_curso"

    # `GET /progreso` bloquea (dentro del proceso de test) hasta que el
    # generador ve una fase terminal: no hace falta un polling manual acá.
    stream = client.get(f"/api/proyectos/{id_proyecto}/progreso")
    eventos = _eventos_del_stream(stream.get_data(as_text=True))

    assert len(eventos) >= 1
    assert eventos[-1]["fase"] == "completado"
    assert eventos[-1]["resultado"] is not None
    assert Path(eventos[-1]["resultado"]).is_file()


def test_crear_sin_escenas_devuelve_error_de_usuario(app: Flask) -> None:
    client = app.test_client()
    respuesta_proyecto = client.post("/api/proyectos", json={"nombre": "Vacío"})
    id_proyecto = respuesta_proyecto.get_json()["id"]

    respuesta = client.post(f"/api/proyectos/{id_proyecto}/crear")

    assert respuesta.status_code == 400
    assert respuesta.get_json()["codigo"] == "proyecto_sin_escenas"
    assert app.extensions["registro_de_trabajos"].obtener(id_proyecto) is None


def test_progreso_sin_ningun_trabajo_devuelve_404(app: Flask) -> None:
    client = app.test_client()
    id_proyecto = _crear_proyecto_listo_para_renderizar(client)

    respuesta = client.get(f"/api/proyectos/{id_proyecto}/progreso")

    assert respuesta.status_code == 404
    assert respuesta.get_json()["codigo"] == "trabajo_inexistente"


def test_cancelar_setea_el_evento_de_cancelacion_del_trabajo(app: Flask) -> None:
    client = app.test_client()
    id_proyecto = _crear_proyecto_listo_para_renderizar(client)
    client.post(
        f"/api/proyectos/{id_proyecto}/crear",
        json={"voz": "falso", "fps": 10, "ancho": 64, "alto": 64},
    )

    respuesta = client.post(f"/api/proyectos/{id_proyecto}/cancelar")

    assert respuesta.status_code == 200
    trabajo = app.extensions["registro_de_trabajos"].obtener(id_proyecto)
    assert trabajo is not None
    assert trabajo.cancelar.is_set()


def test_cancelar_sin_trabajo_devuelve_error_de_usuario(app: Flask) -> None:
    client = app.test_client()
    id_proyecto = _crear_proyecto_listo_para_renderizar(client)

    respuesta = client.post(f"/api/proyectos/{id_proyecto}/cancelar")

    assert respuesta.status_code == 404
    assert respuesta.get_json()["codigo"] == "trabajo_inexistente"


# --- Preset -> `ajustes_de_movimiento` (change `conectar-presets`) -----------


def test_crear_con_preset_pasa_ajustes_de_movimiento_al_render(
    app: Flask, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Con `preset_id` seteado, `renderizar()` recibe un `ajustes_de_movimiento`
    no-`None` derivado del preset (interceptando la llamada real, sin
    necesidad de inspeccionar el MP4 resultante)."""
    client = app.test_client()
    id_proyecto = _crear_proyecto_listo_para_renderizar(client)
    client.post(f"/api/proyectos/{id_proyecto}/preset", json={"preset_id": ID_STICKMAN_DOODLE})

    llamadas: list[dict[str, object]] = []

    def _renderizar_falso(plan, carpeta_de_trabajo, destino, **kwargs):
        del plan, carpeta_de_trabajo
        llamadas.append(kwargs)
        return destino

    monkeypatch.setattr("kota.api.trabajos.renderizar", _renderizar_falso)

    client.post(
        f"/api/proyectos/{id_proyecto}/crear",
        json={"voz": "falso", "fps": 10, "ancho": 64, "alto": 64},
    )
    stream = client.get(f"/api/proyectos/{id_proyecto}/progreso")
    eventos = _eventos_del_stream(stream.get_data(as_text=True))

    assert eventos[-1]["fase"] == "completado"
    assert len(llamadas) == 1
    ajustes = llamadas[0]["ajustes_de_movimiento"]
    assert ajustes is not None
    assert ajustes.modo == MODO_POP_Y_ZOOM
    assert ajustes.pop_activado is True


def test_crear_sin_preset_pasa_ajustes_de_movimiento_none(
    app: Flask, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Regresión: sin `preset_id` (el default), el render sigue llamando a
    `renderizar()` con `ajustes_de_movimiento=None` — el comportamiento de
    siempre ("zoom suave"), sin cambios para quien no elige preset."""
    client = app.test_client()
    id_proyecto = _crear_proyecto_listo_para_renderizar(client)

    llamadas: list[dict[str, object]] = []

    def _renderizar_falso(plan, carpeta_de_trabajo, destino, **kwargs):
        del plan, carpeta_de_trabajo
        llamadas.append(kwargs)
        return destino

    monkeypatch.setattr("kota.api.trabajos.renderizar", _renderizar_falso)

    client.post(
        f"/api/proyectos/{id_proyecto}/crear",
        json={"voz": "falso", "fps": 10, "ancho": 64, "alto": 64},
    )
    stream = client.get(f"/api/proyectos/{id_proyecto}/progreso")
    eventos = _eventos_del_stream(stream.get_data(as_text=True))

    assert eventos[-1]["fase"] == "completado"
    assert len(llamadas) == 1
    assert llamadas[0]["ajustes_de_movimiento"] is None


# --- Proyecto.voz_id -> construir_proveedor (change `proyecto-voz-id-v4`) -----


def test_voz_id_del_proyecto_llega_al_proveedor_construido(
    app: Flask, monkeypatch: pytest.MonkeyPatch
) -> None:
    """El riesgo real de este change: se podía construir el selector entero
    y que `voz_id` no tuviera ningún efecto si no se conectaba hasta acá —
    un bug silencioso, invisible en la UI. Este test intercepta
    `construir_proveedor` (no `renderizar`, que es un paso después) para
    confirmar que el `voz_id` guardado en el proyecto llega tal cual."""
    client = app.test_client()
    id_proyecto = _crear_proyecto_listo_para_renderizar(client)
    respuesta = client.post(
        f"/api/proyectos/{id_proyecto}/voz", json={"voz_id": "es-MX-DaliaNeural"}
    )
    assert respuesta.status_code == 200
    assert respuesta.get_json()["voz_id"] == "es-MX-DaliaNeural"

    llamadas: list[dict[str, object]] = []
    original = _construir_proveedor_real

    def _construir_proveedor_espia(nombre, **kwargs):
        llamadas.append({"nombre": nombre, **kwargs})
        return original(nombre, **kwargs)

    monkeypatch.setattr("kota.api.app.construir_proveedor", _construir_proveedor_espia)

    client.post(
        f"/api/proyectos/{id_proyecto}/crear",
        json={"voz": "falso", "fps": 10, "ancho": 64, "alto": 64},
    )
    stream = client.get(f"/api/proyectos/{id_proyecto}/progreso")
    _eventos_del_stream(stream.get_data(as_text=True))

    assert len(llamadas) == 1
    assert llamadas[0]["voz_id"] == "es-MX-DaliaNeural"


def test_sin_voz_id_construir_proveedor_recibe_none(
    app: Flask, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Regresión: sin `voz_id` elegido (el default), sigue pasando `None` —
    el comportamiento de siempre (la voz por defecto de cada proveedor)."""
    client = app.test_client()
    id_proyecto = _crear_proyecto_listo_para_renderizar(client)

    llamadas: list[dict[str, object]] = []
    original = _construir_proveedor_real

    def _construir_proveedor_espia(nombre, **kwargs):
        llamadas.append({"nombre": nombre, **kwargs})
        return original(nombre, **kwargs)

    monkeypatch.setattr("kota.api.app.construir_proveedor", _construir_proveedor_espia)

    client.post(
        f"/api/proyectos/{id_proyecto}/crear",
        json={"voz": "falso", "fps": 10, "ancho": 64, "alto": 64},
    )
    stream = client.get(f"/api/proyectos/{id_proyecto}/progreso")
    _eventos_del_stream(stream.get_data(as_text=True))

    assert len(llamadas) == 1
    assert llamadas[0]["voz_id"] is None


def test_cada_app_tiene_su_propio_registro_de_trabajos(kota_datos_tmp: Path) -> None:
    """Sin estado global: dos apps no comparten trabajos (mismo criterio que `max_subida_bytes`)."""
    app_a = crear_app()
    app_b = crear_app()

    assert app_a.extensions["registro_de_trabajos"] is not app_b.extensions["registro_de_trabajos"]
