"""Tests de `kota.cli`: los dos comandos de terminal, de punta a punta.

`test_renderizar_carpeta_produce_el_video_con_la_duracion_del_guion` es el test
que importa de verdad: arranca de una carpeta con `guion.txt` + `imagenes/` y
llega al MP4 con FFmpeg real, sin red (inyecta `ProveedorDeVozFalso`) y sin
pasar por un subprocess. El resto cubre el comando `pedido` y los errores de
carpeta mal armada, que son los que va a ver el usuario el primer día.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest
from PIL import Image

from kota import cli
from kota.core.errores import ErrorDeUsuario
from kota.core.ffmpeg import encontrar_ffmpeg
from kota.core.guion import dividir_guion
from kota.core.plan_de_render import PAUSA_ENTRE_ESCENAS_POR_DEFECTO
from kota.providers.falso import ProveedorDeVozFalso
from kota.providers.tiempos import duracion_estimada

GUION_DE_PRUEBA = """Kota arma videos doodle a partir de un guion simple.
Cada escena usa una imagen numerada para mostrar su idea.
El video final queda listo para subirlo a YouTube."""
"""Tres oraciones que la heurística de división corta en tres escenas (una por
oración). Los tests que generan imágenes lo verifican antes de usarlas, así que
si la heurística cambiara, el test falla diciendo exactamente eso."""

# Video chico y lento en cuadros: lo que se prueba es que el recorrido completo
# encastre, no la calidad de imagen (mismo criterio que `tests/test_render.py`).
FPS_DE_PRUEBA = 10
LADO_DE_PRUEBA = 64


def _imagen(ruta: Path, color: tuple[int, int, int] = (180, 40, 40)) -> Path:
    """Una imagen de 4x4 (Pillow es dependencia de dev)."""
    Image.new("RGB", (4, 4), color).save(ruta)
    return ruta


def _carpeta_de_video(
    raiz: Path, *, texto: str = GUION_DE_PRUEBA, numeros: list[int] | None = None
) -> Path:
    """Arma una carpeta con la convención de `kota render` y devuelve su ruta.

    `numeros` son los números de escena que van a tener imagen; `None` las crea
    todas.
    """
    carpeta = raiz / "mi video"
    (carpeta / cli.NOMBRE_CARPETA_DE_IMAGENES).mkdir(parents=True, exist_ok=True)
    (carpeta / cli.NOMBRE_DEL_GUION).write_text(texto, encoding="utf-8")

    escenas = dividir_guion(texto)
    for numero in numeros if numeros is not None else [escena.numero for escena in escenas]:
        _imagen(carpeta / cli.NOMBRE_CARPETA_DE_IMAGENES / f"{numero:03d}.png")
    return carpeta


def _duracion_esperada(texto: str) -> float:
    """Duración del video que va a salir con `ProveedorDeVozFalso`.

    El proveedor falso hace durar cada bloque `palabras / PALABRAS_POR_SEGUNDO`,
    y el plan de render agrega una pausa después de cada escena menos la última.
    """
    escenas = dividir_guion(texto)
    narrado = sum(duracion_estimada(escena.texto) for escena in escenas)
    return narrado + PAUSA_ENTRE_ESCENAS_POR_DEFECTO * (len(escenas) - 1)


def _duracion_de(ruta: Path) -> float:
    """Duración (segundos) de un video, parseada del stderr de FFmpeg.

    El binario de `imageio-ffmpeg` no trae `ffprobe`, así que se usa el propio
    `ffmpeg` (mismo truco que `tests/test_render.py`).
    """
    resultado = subprocess.run(
        [str(encontrar_ffmpeg()), "-i", str(ruta), "-f", "null", "-"],
        capture_output=True,
        timeout=60,
    )
    texto = resultado.stderr.decode("utf-8", errors="replace")
    linea = next(linea for linea in texto.splitlines() if "Duration:" in linea)
    horas, minutos, segundos = linea.split("Duration:", 1)[1].strip().split(",")[0].split(":")
    return int(horas) * 3600 + int(minutos) * 60 + float(segundos)


# --- construir_proveedor (change `proyecto-voz-id-v4`) -----------------------


def test_construir_proveedor_edge_usa_el_voz_id_pedido() -> None:
    proveedor = cli.construir_proveedor(cli.VOZ_EDGE, voz_id="es-MX-DaliaNeural")

    assert proveedor.voz == "es-MX-DaliaNeural"


def test_construir_proveedor_edge_sin_voz_id_usa_el_default() -> None:
    from kota.providers.edge_tts import VOZ_POR_DEFECTO

    proveedor = cli.construir_proveedor(cli.VOZ_EDGE, voz_id=None)

    assert proveedor.voz == VOZ_POR_DEFECTO


def test_construir_proveedor_azure_usa_el_voz_id_pedido() -> None:
    proveedor = cli.construir_proveedor(cli.VOZ_AZURE, voz_id="es-CO-GonzaloNeural")

    assert proveedor.voz == "es-CO-GonzaloNeural"


def test_construir_proveedor_falso_ignora_el_voz_id() -> None:
    """El proveedor falso no sintetiza una voz real: pedirle una no debe romper nada."""
    proveedor = cli.construir_proveedor(cli.VOZ_FALSA, voz_id="cualquier-cosa")

    from kota.providers.falso import ProveedorDeVozFalso

    assert isinstance(proveedor, ProveedorDeVozFalso)


# --- kota pedido ---------------------------------------------------------------


def test_pedido_imprime_las_escenas_numeradas(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    guion = tmp_path / "guion.txt"
    guion.write_text(GUION_DE_PRUEBA, encoding="utf-8")

    assert cli.main(["pedido", str(guion)]) == cli.CODIGO_EXITO

    salida = capsys.readouterr().out
    assert "1. Kota arma videos doodle a partir de un guion simple." in salida
    assert "2. Cada escena usa una imagen numerada para mostrar su idea." in salida
    assert "3. El video final queda listo para subirlo a YouTube." in salida
    assert "Escribe exactamente 3 prompts" in salida


def test_pedido_usa_el_estilo_y_el_formato_que_se_le_pasan(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    guion = tmp_path / "guion.txt"
    guion.write_text(GUION_DE_PRUEBA, encoding="utf-8")

    cli.main(["pedido", str(guion), "--estilo", "watercolor doodle", "--formato", "9:16"])

    assert "watercolor doodle, 9:16" in capsys.readouterr().out


def test_pedido_con_guardar_escribe_el_archivo_al_lado_del_guion(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    guion = tmp_path / "guion.txt"
    guion.write_text(GUION_DE_PRUEBA, encoding="utf-8")

    assert cli.main(["pedido", str(guion), "--guardar"]) == cli.CODIGO_EXITO

    destino = tmp_path / "guion.pedido.txt"
    assert destino.is_file()
    assert "1. Kota arma videos doodle" in destino.read_text(encoding="utf-8")
    assert str(destino) in capsys.readouterr().out


def test_pedido_de_un_guion_en_blanco_levanta_error_de_usuario(tmp_path: Path) -> None:
    guion = tmp_path / "guion.txt"
    guion.write_text("   \n\n", encoding="utf-8")

    with pytest.raises(ErrorDeUsuario) as excepcion:
        cli.pedido_de_un_guion(guion)

    assert excepcion.value.codigo == "guion_vacio"


# --- Errores de carpeta mal armada --------------------------------------------


def test_renderizar_una_carpeta_inexistente_levanta_error_de_usuario(tmp_path: Path) -> None:
    with pytest.raises(ErrorDeUsuario) as excepcion:
        cli.renderizar_carpeta(tmp_path / "no-existe")

    assert excepcion.value.codigo == "carpeta_inexistente"


def test_renderizar_sin_guion_levanta_error_de_usuario(tmp_path: Path) -> None:
    carpeta = tmp_path / "sin guion"
    (carpeta / cli.NOMBRE_CARPETA_DE_IMAGENES).mkdir(parents=True)

    with pytest.raises(ErrorDeUsuario) as excepcion:
        cli.renderizar_carpeta(carpeta)

    assert excepcion.value.codigo == "guion_inexistente"
    assert cli.NOMBRE_DEL_GUION in excepcion.value.mensaje


def test_renderizar_sin_carpeta_de_imagenes_levanta_error_de_usuario(tmp_path: Path) -> None:
    carpeta = tmp_path / "sin imagenes"
    carpeta.mkdir()
    (carpeta / cli.NOMBRE_DEL_GUION).write_text(GUION_DE_PRUEBA, encoding="utf-8")

    with pytest.raises(ErrorDeUsuario) as excepcion:
        cli.renderizar_carpeta(carpeta)

    assert excepcion.value.codigo == "imagenes_inexistentes"


def test_main_sin_carpeta_de_imagenes_sale_con_codigo_de_error_y_explica_que_hacer(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    carpeta = tmp_path / "sin imagenes"
    carpeta.mkdir()
    (carpeta / cli.NOMBRE_DEL_GUION).write_text(GUION_DE_PRUEBA, encoding="utf-8")

    codigo = cli.main(["render", str(carpeta), "--voz", cli.VOZ_FALSA])

    assert codigo == cli.CODIGO_ERROR_DE_USUARIO
    error = capsys.readouterr().err
    assert cli.NOMBRE_CARPETA_DE_IMAGENES in error
    assert "imagenes_inexistentes" in error


# --- Integración de punta a punta ---------------------------------------------


def test_renderizar_carpeta_produce_el_video_con_la_duracion_del_guion(tmp_path: Path) -> None:
    """El test que da confianza real: carpeta con guion e imágenes -> MP4 en salida/."""
    carpeta = _carpeta_de_video(tmp_path)
    mensajes: list[str] = []

    destino = cli.renderizar_carpeta(
        carpeta,
        proveedor_de_voz=ProveedorDeVozFalso(),
        fps=FPS_DE_PRUEBA,
        ancho=LADO_DE_PRUEBA,
        alto=LADO_DE_PRUEBA,
        informar=mensajes.append,
    )

    assert destino == carpeta / cli.NOMBRE_CARPETA_DE_SALIDA / cli.NOMBRE_DEL_VIDEO
    assert destino.is_file()
    assert destino.stat().st_size > 0
    # El estado queda dentro de la carpeta, no en la raíz de datos global.
    assert cli.ruta_del_proyecto_local(carpeta).is_file()
    # La carpeta de trabajo del render se limpia siempre (finally de `renderizar`).
    assert not (carpeta / cli.NOMBRE_CARPETA_DE_ESTADO / "trabajo").exists()

    assert _duracion_de(destino) == pytest.approx(_duracion_esperada(GUION_DE_PRUEBA), abs=0.3)
    assert any("3 escena(s)" in mensaje for mensaje in mensajes)
    # `GUION_DE_PRUEBA` son 3 líneas sin línea en blanco entre ellas: cada línea
    # es su propio párrafo (D3 de `_parrafos`), así que siguen siendo 3 grupos
    # de síntesis (uno por escena) — solo cambia el texto del mensaje.
    assert any("Sintetizando voz... párrafo 3/3" in mensaje for mensaje in mensajes)


def test_renderizar_carpeta_avisa_de_la_imagen_que_falta_y_renderiza_igual(tmp_path: Path) -> None:
    """Falta la imagen de la escena 2: se avisa cuál falta y el video se hace igual."""
    carpeta = _carpeta_de_video(tmp_path, numeros=[1, 3])
    mensajes: list[str] = []

    destino = cli.renderizar_carpeta(
        carpeta,
        proveedor_de_voz=ProveedorDeVozFalso(),
        fps=FPS_DE_PRUEBA,
        ancho=LADO_DE_PRUEBA,
        alto=LADO_DE_PRUEBA,
        informar=mensajes.append,
    )

    aviso = next(mensaje for mensaje in mensajes if mensaje.startswith("Aviso:"))
    assert "1 escena(s): 2" in aviso
    assert destino.is_file()
    assert destino.stat().st_size > 0


def test_renderizar_dos_veces_reusa_el_proyecto_local_y_la_cache_de_voz(tmp_path: Path) -> None:
    """Re-correr sobre la misma carpeta no pierde el estado ni re-sintetiza la voz."""
    carpeta = _carpeta_de_video(tmp_path)
    proveedor = ProveedorDeVozFalso()
    argumentos = {
        "proveedor_de_voz": proveedor,
        "fps": FPS_DE_PRUEBA,
        "ancho": LADO_DE_PRUEBA,
        "alto": LADO_DE_PRUEBA,
        "informar": lambda _: None,
    }

    cli.renderizar_carpeta(carpeta, **argumentos)
    id_de_la_primera = cli.cargar_o_crear_proyecto_local(carpeta).id
    sintesis_de_la_primera = proveedor.llamadas

    destino = cli.renderizar_carpeta(carpeta, **argumentos)

    assert sintesis_de_la_primera == 3
    assert proveedor.llamadas == sintesis_de_la_primera  # todo vino de la caché
    assert cli.cargar_o_crear_proyecto_local(carpeta).id == id_de_la_primera
    assert destino.is_file()
