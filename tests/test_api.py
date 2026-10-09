"""Tests de la capa HTTP (``kota.api.app``).

Pocos y puntuales: la lógica de dominio ya está probada en ``tests/core/``,
así que acá solo se ejercita lo que agrega esta capa (validación de body,
manejo de errores, límite de subida, path traversal), no la heurística de
división de guion ni el emparejamiento de imágenes en detalle.
"""

from __future__ import annotations

import io
import shutil
from pathlib import Path

import pytest
from PIL import Image

from kota.api.app import crear_app
from kota.core.errores import ErrorDeSistema
from kota.core.ffmpeg import ejecutar_ffmpeg
from kota.estilos.catalogo import ID_DOODLE, listar_presets

TEXTO_DE_UNA_ESCENA = "Hola mundo, esto es una prueba."
"""Suficientemente corto para producir una única escena (número 1) con el
``segundos_por_imagen`` por defecto."""


@pytest.fixture
def cliente(kota_datos_tmp):
    app = crear_app()
    app.config["TESTING"] = True
    with app.test_client() as client:
        yield client


def _png_valido() -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (4, 4), color="red").save(buffer, format="PNG")
    return buffer.getvalue()


def _mp4_valido(tmp_path: Path) -> bytes:
    """Un MP4 real y corto (fuente `lavfi color=`), para probar la subida de video."""
    ruta = tmp_path / "_fuente.mp4"
    ejecutar_ffmpeg(
        [
            "-f",
            "lavfi",
            "-i",
            "color=c=blue:s=64x64:d=0.5:r=10",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            str(ruta),
        ]
    )
    return ruta.read_bytes()


def _crear_proyecto(cliente, nombre: str = "Mi video") -> str:
    respuesta = cliente.post("/api/proyectos", json={"nombre": nombre})
    assert respuesta.status_code == 201
    return respuesta.get_json()["id"]


# --- /api/estado ----------------------------------------------------------


def test_estado_responde_200_con_forma_esperada(cliente):
    respuesta = cliente.get("/api/estado")
    assert respuesta.status_code == 200
    cuerpo = respuesta.get_json()
    assert isinstance(cuerpo["ffmpeg_disponible"], bool)
    assert cuerpo["proveedores_de_voz"]["falso"] is True


# --- /api/voces (change `catalogo-de-voces-edge`) --------------------------


def test_listar_voces_no_revienta_sin_edge_tts_instalado(cliente, monkeypatch):
    """`obtener_catalogo` ya resuelve la resiliencia (ver su docstring); acá
    solo se confirma que la ruta la expone tal cual, sin romper con un 500."""
    monkeypatch.setattr(
        "kota.api.app.obtener_catalogo_de_voces",
        lambda: [],
    )

    respuesta = cliente.get("/api/voces")

    assert respuesta.status_code == 200
    assert respuesta.get_json() == []


def test_listar_voces_devuelve_la_forma_esperada(cliente, monkeypatch):
    from kota.providers.catalogo_voces import VozDisponible

    voz = VozDisponible(id="es-AR-TomasNeural", locale="es-AR", nombre="Tomas", genero="Male")
    monkeypatch.setattr("kota.api.app.obtener_catalogo_de_voces", lambda: [voz])

    respuesta = cliente.get("/api/voces")

    assert respuesta.get_json() == [
        {"id": "es-AR-TomasNeural", "locale": "es-AR", "nombre": "Tomas", "genero": "Male"}
    ]


# --- /api/proyectos ---------------------------------------------------------


def test_crear_proyecto_aparece_en_listado(cliente):
    id_proyecto = _crear_proyecto(cliente, nombre="Video de prueba")

    respuesta = cliente.get("/api/proyectos")
    assert respuesta.status_code == 200
    ids = [proyecto["id"] for proyecto in respuesta.get_json()]
    assert id_proyecto in ids


def test_cargar_proyecto_inexistente_404_con_codigo(cliente):
    respuesta = cliente.get("/api/proyectos/deadbeef")
    assert respuesta.status_code == 404
    assert respuesta.get_json()["codigo"] == "proyecto_inexistente"


# --- /api/proyectos/<id>/guion ----------------------------------------------


def test_guardar_guion_sin_texto_400_sin_tocar_core(cliente, monkeypatch):
    def _no_deberia_llamarse(id_proyecto):
        raise AssertionError("un body inválido no debería llegar a core.cargar")

    monkeypatch.setattr("kota.api.app.cargar", _no_deberia_llamarse)

    respuesta = cliente.post("/api/proyectos/deadbeef/guion", json={"segundos_por_imagen": 3.0})
    assert respuesta.status_code == 400
    assert respuesta.get_json()["codigo"] == "datos_invalidos"


def test_guardar_guion_segundos_no_numerico_400_sin_tocar_core(cliente, monkeypatch):
    def _no_deberia_llamarse(id_proyecto):
        raise AssertionError("un body inválido no debería llegar a core.cargar")

    monkeypatch.setattr("kota.api.app.cargar", _no_deberia_llamarse)

    respuesta = cliente.post(
        "/api/proyectos/deadbeef/guion",
        json={"texto": "hola", "segundos_por_imagen": "muchos"},
    )
    assert respuesta.status_code == 400
    assert respuesta.get_json()["codigo"] == "datos_invalidos"


def test_guardar_guion_valido_divide_y_persiste(cliente):
    id_proyecto = _crear_proyecto(cliente)

    respuesta = cliente.post(
        f"/api/proyectos/{id_proyecto}/guion",
        json={"texto": TEXTO_DE_UNA_ESCENA, "segundos_por_imagen": 3.0},
    )
    assert respuesta.status_code == 200
    cuerpo = respuesta.get_json()
    assert len(cuerpo["escenas"]) == 1
    assert cuerpo["escenas"][0]["numero"] == 1

    # Persistido: una segunda carga (fuera de la respuesta anterior) trae lo mismo.
    recargado = cliente.get(f"/api/proyectos/{id_proyecto}").get_json()
    assert len(recargado["escenas"]) == 1
    assert recargado["guion"] == TEXTO_DE_UNA_ESCENA


# --- /api/proyectos/<id>/pedido ---------------------------------------------


def test_pedido_devuelve_texto_y_soporta_descarga(cliente):
    id_proyecto = _crear_proyecto(cliente)
    cliente.post(
        f"/api/proyectos/{id_proyecto}/guion",
        json={"texto": TEXTO_DE_UNA_ESCENA},
    )

    respuesta = cliente.get(f"/api/proyectos/{id_proyecto}/pedido")
    assert respuesta.status_code == 200
    assert "1." in respuesta.get_json()["pedido"]

    descarga = cliente.get(f"/api/proyectos/{id_proyecto}/pedido?descargar=1")
    assert descarga.status_code == 200
    assert "attachment" in descarga.headers["Content-Disposition"]


# --- /api/proyectos/<id>/imagenes -------------------------------------------


def test_subir_imagen_valida_se_empareja_con_la_escena(cliente):
    id_proyecto = _crear_proyecto(cliente)
    cliente.post(
        f"/api/proyectos/{id_proyecto}/guion",
        json={"texto": TEXTO_DE_UNA_ESCENA},
    )

    respuesta = cliente.post(
        f"/api/proyectos/{id_proyecto}/imagenes",
        data={"imagenes": (io.BytesIO(_png_valido()), "cualquier_nombre_de_flow.png")},
        content_type="multipart/form-data",
    )
    assert respuesta.status_code == 200
    cuerpo = respuesta.get_json()
    # Se renombra por orden de subida (bug real: Google Flow no da nombres con
    # número de escena utilizable), no se conserva el nombre original.
    assert cuerpo["guardadas"] == ["001.png"]
    assert cuerpo["escenas_sin_imagen"] == []

    servido = cliente.get(f"/p/{id_proyecto}/imagenes/001.png")
    assert servido.status_code == 200
    assert servido.data == _png_valido()


def test_subir_un_video_valido_se_acepta_y_conserva_su_extension(cliente, tmp_path):
    """Change `mezclar-video-e-imagenes`: una escena puede ilustrarse con un
    clip de video corto en vez de una imagen fija."""
    id_proyecto = _crear_proyecto(cliente)

    respuesta = cliente.post(
        f"/api/proyectos/{id_proyecto}/imagenes",
        data={"imagenes": (io.BytesIO(_mp4_valido(tmp_path)), "clip.mp4")},
        content_type="multipart/form-data",
    )

    assert respuesta.status_code == 200
    cuerpo = respuesta.get_json()
    assert cuerpo["guardadas"] == ["001.mp4"]
    assert cuerpo["rechazadas"] == []


def test_subir_un_archivo_con_extension_de_video_pero_contenido_invalido_es_rechazado(cliente):
    respuesta = cliente.post(
        f"/api/proyectos/{_crear_proyecto(cliente)}/imagenes",
        data={"imagenes": (io.BytesIO(b"esto no es un video, es texto plano"), "clip.mp4")},
        content_type="multipart/form-data",
    )

    assert respuesta.status_code == 200
    cuerpo = respuesta.get_json()
    assert cuerpo["guardadas"] == []
    assert cuerpo["rechazadas"] == ["clip.mp4"]


def test_subir_imagenes_y_videos_mezclados_en_una_sola_subida_se_numeran_juntos(cliente, tmp_path):
    respuesta = cliente.post(
        f"/api/proyectos/{_crear_proyecto(cliente)}/imagenes",
        data={
            "imagenes": [
                (io.BytesIO(_png_valido()), "una_imagen.png"),
                (io.BytesIO(_mp4_valido(tmp_path)), "un_video.mp4"),
            ]
        },
        content_type="multipart/form-data",
    )

    assert respuesta.status_code == 200
    assert respuesta.get_json()["guardadas"] == ["001.png", "002.mp4"]


def test_subir_varias_imagenes_las_numera_por_orden_de_subida_no_por_su_nombre(cliente):
    """Bug real reportado por el usuario: subía las imágenes en el orden
    correcto pero Kota las desordenaba. Causa: se guardaban con su nombre
    original, y Google Flow no las nombra con un número de escena utilizable
    (no hay evidencia real de su convención — ver `kota.core.imagenes`), así
    que el emparejamiento por número quedaba a la suerte de lo que hubiera en
    el nombre. Ahora se numeran por la posición en la que llegan en la
    subida, sin importar el nombre original."""
    id_proyecto = _crear_proyecto(cliente)
    texto_de_tres_escenas = (
        "Primera escena de la prueba.\n\n"
        "Segunda escena de la prueba.\n\n"
        "Tercera escena de la prueba."
    )
    cliente.post(
        f"/api/proyectos/{id_proyecto}/guion",
        json={"texto": texto_de_tres_escenas, "segundos_por_imagen": 3.0},
    )

    respuesta = cliente.post(
        f"/api/proyectos/{id_proyecto}/imagenes",
        data={
            "imagenes": [
                (io.BytesIO(_png_valido()), "IMG_9981.png"),  # sería la escena 9981
                (io.BytesIO(_png_valido()), "descarga (12).png"),  # sería la escena 12
                (io.BytesIO(_png_valido()), "Untitled.png"),  # no tiene ningún número
            ]
        },
        content_type="multipart/form-data",
    )

    assert respuesta.status_code == 200
    cuerpo = respuesta.get_json()
    assert cuerpo["guardadas"] == ["001.png", "002.png", "003.png"]
    assert cuerpo["escenas_sin_imagen"] == []  # las 3 escenas quedaron emparejadas


def test_subir_archivo_que_no_es_imagen_de_verdad_es_rechazado(cliente):
    id_proyecto = _crear_proyecto(cliente)

    respuesta = cliente.post(
        f"/api/proyectos/{id_proyecto}/imagenes",
        data={"imagenes": (io.BytesIO(b"esto no es un png, es texto plano"), "1.png")},
        content_type="multipart/form-data",
    )
    assert respuesta.status_code == 200
    cuerpo = respuesta.get_json()
    assert cuerpo["guardadas"] == []
    assert cuerpo["rechazadas"] == ["1.png"]


def test_subir_imagen_mas_grande_que_el_limite_es_rechazada(kota_datos_tmp):
    app = crear_app(max_subida_bytes=200)
    app.config["TESTING"] = True
    with app.test_client() as cliente:
        id_proyecto = _crear_proyecto(cliente)
        contenido_grande = _png_valido() + b"0" * 2000

        respuesta = cliente.post(
            f"/api/proyectos/{id_proyecto}/imagenes",
            data={"imagenes": (io.BytesIO(contenido_grande), "1.png")},
            content_type="multipart/form-data",
        )
        assert respuesta.status_code == 413
        assert respuesta.get_json()["codigo"] == "archivo_demasiado_grande"


# --- GET/DELETE /api/proyectos/<id>/imagenes ---------------------------------
# (changes `listar-imagenes-de-proyecto` / `borrar-imagenes`)


def _subir(cliente, id_proyecto: str, nombre: str) -> None:
    cliente.post(
        f"/api/proyectos/{id_proyecto}/imagenes",
        data={"imagenes": (io.BytesIO(_png_valido()), nombre)},
        content_type="multipart/form-data",
    )


def test_listar_imagenes_devuelve_lo_ya_subido(cliente):
    """El gotcha real: retomar un proyecto no mostraba nada sin esto."""
    id_proyecto = _crear_proyecto(cliente)
    _subir(cliente, id_proyecto, "1.png")
    _subir(cliente, id_proyecto, "2.png")

    respuesta = cliente.get(f"/api/proyectos/{id_proyecto}/imagenes")

    assert respuesta.status_code == 200
    imagenes = respuesta.get_json()["imagenes"]
    # Numeradas por orden de subida, no por el nombre original del archivo.
    assert [i["nombre"] for i in imagenes] == ["001.png", "002.png"]
    assert imagenes[0]["numero_de_escena"] == 1
    assert imagenes[0]["url"] == f"/p/{id_proyecto}/imagenes/001.png"


def test_listar_imagenes_de_proyecto_sin_imagenes_devuelve_lista_vacia(cliente):
    id_proyecto = _crear_proyecto(cliente)

    respuesta = cliente.get(f"/api/proyectos/{id_proyecto}/imagenes")

    assert respuesta.get_json()["imagenes"] == []


def test_borrar_una_imagen_la_saca_de_la_lista(cliente):
    id_proyecto = _crear_proyecto(cliente)
    _subir(cliente, id_proyecto, "1.png")
    _subir(cliente, id_proyecto, "2.png")

    respuesta = cliente.delete(f"/api/proyectos/{id_proyecto}/imagenes/001.png")

    assert respuesta.status_code == 200
    assert respuesta.get_json()["borrada"] == "001.png"
    restantes = cliente.get(f"/api/proyectos/{id_proyecto}/imagenes").get_json()["imagenes"]
    assert [i["nombre"] for i in restantes] == ["002.png"]


def test_borrar_imagen_inexistente_da_404(cliente):
    id_proyecto = _crear_proyecto(cliente)

    respuesta = cliente.delete(f"/api/proyectos/{id_proyecto}/imagenes/no-existe.png")

    assert respuesta.status_code == 404
    assert respuesta.get_json()["codigo"] == "imagen_inexistente"


def test_borrar_imagen_con_traversal_en_el_nombre_es_rechazado(cliente):
    id_proyecto = _crear_proyecto(cliente)
    _subir(cliente, id_proyecto, "1.png")

    respuesta = cliente.delete(f"/api/proyectos/{id_proyecto}/imagenes/..%2F..%2Fproyecto.json")

    assert respuesta.status_code in (400, 404)


def test_borrar_todas_las_imagenes_vacia_la_carpeta(cliente):
    id_proyecto = _crear_proyecto(cliente)
    _subir(cliente, id_proyecto, "1.png")
    _subir(cliente, id_proyecto, "2.png")

    respuesta = cliente.delete(f"/api/proyectos/{id_proyecto}/imagenes")

    assert respuesta.status_code == 200
    assert sorted(respuesta.get_json()["borradas"]) == ["001.png", "002.png"]
    assert cliente.get(f"/api/proyectos/{id_proyecto}/imagenes").get_json()["imagenes"] == []


# --- POST /api/proyectos/<id>/imagenes/orden (change `reordenar-imagenes-drag-and-drop`) ---


def test_reordenar_imagenes_renombra_segun_el_orden_pedido(cliente):
    id_proyecto = _crear_proyecto(cliente)
    _subir(cliente, id_proyecto, "1.png")
    _subir(cliente, id_proyecto, "2.png")
    _subir(cliente, id_proyecto, "3.png")
    # Subidas en orden, así que ya quedaron numeradas 001/002/003 al subir.

    respuesta = cliente.post(
        f"/api/proyectos/{id_proyecto}/imagenes/orden",
        json={"orden": ["003.png", "001.png", "002.png"]},
    )

    assert respuesta.status_code == 200
    assert respuesta.get_json()["orden"] == ["001.png", "002.png", "003.png"]
    imagenes = cliente.get(f"/api/proyectos/{id_proyecto}/imagenes").get_json()["imagenes"]
    assert [i["nombre"] for i in imagenes] == ["001.png", "002.png", "003.png"]
    # La que era "003.png" pasó a la posición 1 → sigue siendo la misma imagen.
    assert cliente.get(f"/p/{id_proyecto}/imagenes/001.png").data == _png_valido()


def test_reordenar_con_un_nombre_inexistente_no_toca_nada(cliente):
    id_proyecto = _crear_proyecto(cliente)
    _subir(cliente, id_proyecto, "1.png")

    respuesta = cliente.post(
        f"/api/proyectos/{id_proyecto}/imagenes/orden",
        json={"orden": ["001.png", "no-existe.png"]},
    )

    assert respuesta.status_code == 404
    # Nada se renombró: la validación corre ANTES de tocar cualquier archivo.
    imagenes = cliente.get(f"/api/proyectos/{id_proyecto}/imagenes").get_json()["imagenes"]
    assert [i["nombre"] for i in imagenes] == ["001.png"]


def test_reordenar_imagenes_no_pierde_archivos_si_falla_a_mitad_de_camino(cliente, monkeypatch):
    """El renombrado de dos fases: si la copia de la segunda imagen falla,
    la primera (ya copiada a un temporal) no debe perderse, y los originales
    tienen que seguir intactos — nunca menos imágenes que las que había."""
    id_proyecto = _crear_proyecto(cliente)
    _subir(cliente, id_proyecto, "1.png")
    _subir(cliente, id_proyecto, "2.png")

    llamadas = 0
    original = shutil.copy2

    def _copy2_que_falla_la_segunda_vez(origen, destino):
        nonlocal llamadas
        llamadas += 1
        if llamadas == 2:
            raise OSError("disco lleno (simulado)")
        return original(origen, destino)

    monkeypatch.setattr("kota.api.app.shutil.copy2", _copy2_que_falla_la_segunda_vez)

    respuesta = cliente.post(
        f"/api/proyectos/{id_proyecto}/imagenes/orden",
        json={"orden": ["001.png", "002.png"]},
    )

    assert respuesta.status_code == 500
    assert respuesta.get_json()["codigo"] == "reordenar_imagenes_fallido"
    imagenes = cliente.get(f"/api/proyectos/{id_proyecto}/imagenes").get_json()["imagenes"]
    assert sorted(i["nombre"] for i in imagenes) == ["001.png", "002.png"]
    # Sin temporales huérfanos.
    carpeta = _carpeta_de_imagenes_de(cliente, id_proyecto)
    assert not list(carpeta.glob(".__reorder_*"))


def _carpeta_de_imagenes_de(cliente, id_proyecto: str) -> Path:
    from kota.core.proyecto import carpeta_de_proyecto

    return carpeta_de_proyecto(id_proyecto) / "imagenes"


# --- /p/<id>/<ruta> -----------------------------------------------------------


def test_path_traversal_no_sirve_nada_fuera_de_la_carpeta(cliente, kota_datos_tmp: Path):
    secreto = kota_datos_tmp / "secreto.txt"
    secreto.write_text("no deberías poder leer esto", encoding="utf-8")
    id_proyecto = _crear_proyecto(cliente)

    respuesta = cliente.get(f"/p/{id_proyecto}/../../secreto.txt")
    assert respuesta.status_code == 404
    assert b"no deber" not in respuesta.data


# --- Errores de sistema -------------------------------------------------------


def test_error_de_sistema_no_filtra_el_mensaje_interno(cliente, monkeypatch):
    detalle_interno = "fallo en C:/ruta/interna/secreta/del/servidor"

    def _cargar_que_falla(id_proyecto):
        raise ErrorDeSistema(detalle_interno, codigo="fallo_simulado")

    monkeypatch.setattr("kota.api.app.cargar", _cargar_que_falla)

    respuesta = cliente.get("/api/proyectos/deadbeef")
    assert respuesta.status_code == 500
    cuerpo = respuesta.get_json()
    assert cuerpo["codigo"] == "fallo_simulado"
    assert detalle_interno not in respuesta.get_data(as_text=True)


# --- Seguridad: verificación de Origin en mutaciones (change
# ``endurecer-bind-local``) ---------------------------------------------------


def test_post_sin_header_origin_pasa(cliente):
    """Clientes que no mandan Origin/Referer (curl, etc.) no se bloquean."""
    respuesta = cliente.post("/api/proyectos", json={"nombre": "x"})
    assert respuesta.status_code == 201


def test_post_con_origin_local_y_puerto_correcto_pasa(cliente):
    respuesta = cliente.post(
        "/api/proyectos",
        json={"nombre": "x"},
        base_url="http://127.0.0.1:5000",
        headers={"Origin": "http://127.0.0.1:5000"},
    )
    assert respuesta.status_code == 201


def test_post_con_origin_externo_es_rechazado_con_403(cliente):
    respuesta = cliente.post(
        "/api/proyectos", json={"nombre": "x"}, headers={"Origin": "http://evil.com"}
    )
    assert respuesta.status_code == 403
    assert respuesta.get_json()["codigo"] == "origen_no_permitido"


def test_post_con_referer_externo_es_rechazado_como_fallback(cliente):
    """Sin Origin, se usa Referer como fallback (algunos navegadores/clientes)."""
    respuesta = cliente.post(
        "/api/proyectos",
        json={"nombre": "x"},
        headers={"Referer": "http://evil.com/pagina-maliciosa"},
    )
    assert respuesta.status_code == 403


def test_post_con_origin_local_pero_puerto_distinto_es_rechazado(cliente):
    respuesta = cliente.post(
        "/api/proyectos",
        json={"nombre": "x"},
        base_url="http://127.0.0.1:5000",
        headers={"Origin": "http://127.0.0.1:9999"},
    )
    assert respuesta.status_code == 403


def test_get_estado_no_se_ve_afectado_por_la_verificacion_de_origen(cliente):
    """La verificación solo aplica a mutaciones: un GET con Origin externo pasa igual."""
    respuesta = cliente.get("/api/estado", headers={"Origin": "http://evil.com"})
    assert respuesta.status_code == 200


# --- /api/estilos, /api/proyectos/<id>/preset (change `conectar-presets`) ---


def test_listar_estilos_devuelve_los_presets_del_catalogo(cliente):
    respuesta = cliente.get("/api/estilos")

    assert respuesta.status_code == 200
    ids = {preset["id"] for preset in respuesta.get_json()}
    assert ids == {preset.id for preset in listar_presets()}


def test_establecer_preset_valido_lo_guarda_en_el_proyecto(cliente):
    id_proyecto = _crear_proyecto(cliente)

    respuesta = cliente.post(
        f"/api/proyectos/{id_proyecto}/preset", json={"preset_id": ID_DOODLE}
    )

    assert respuesta.status_code == 200
    assert respuesta.get_json()["preset_id"] == ID_DOODLE
    # Se persiste de verdad: releer el proyecto lo confirma.
    releido = cliente.get(f"/api/proyectos/{id_proyecto}")
    assert releido.get_json()["preset_id"] == ID_DOODLE


def test_establecer_preset_inexistente_devuelve_404_sin_guardar(cliente):
    id_proyecto = _crear_proyecto(cliente)

    respuesta = cliente.post(
        f"/api/proyectos/{id_proyecto}/preset", json={"preset_id": "no-existe"}
    )

    assert respuesta.status_code == 404
    assert respuesta.get_json()["codigo"] == "preset_no_encontrado"
    releido = cliente.get(f"/api/proyectos/{id_proyecto}")
    assert releido.get_json()["preset_id"] is None
