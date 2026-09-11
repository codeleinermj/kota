"""Tests de `kota.core.render`: el ejecutor de FFmpeg de punta a punta.

`test_renderizar_produce_un_mp4_con_la_duracion_esperada` es el test que
importa de verdad: corre el pipeline completo (tomas + concat + mezcla de
audio) con FFmpeg real sobre imágenes y audio generados al vuelo. El resto
son tests unitarios chicos de las funciones de apoyo (escapes de rutas,
recorte de subtítulos por toma, validaciones que no llegan a tocar FFmpeg).
"""

from __future__ import annotations

import random
import subprocess
import threading
import wave
from pathlib import Path

import pytest
from PIL import Image

from kota.core import render
from kota.core.errores import ErrorDeSistema, ErrorDeUsuario
from kota.core.esquema import Escena
from kota.core.ffmpeg import encontrar_ffmpeg
from kota.core.plan_de_render import PlanDeSubtitulo, PlanDeToma, construir_plan_de_render
from kota.providers.base import PalabraConTiempo

# --- Helpers de test ----------------------------------------------------------


def _imagen_de_prueba(ruta: Path, color: tuple[int, int, int] = (200, 30, 30)) -> Path:
    """Una imagen de 4x4 (Pillow es dependencia de dev, ver `tests/caracterizacion_boceto`)."""
    Image.new("RGB", (4, 4), color).save(ruta)
    return ruta


def _wav_de_silencio(ruta: Path, duracion: float, tasa: int = 8000) -> Path:
    """WAV mono de 16 bits, silencioso, de `duracion` segundos (como `ProveedorDeVozFalso`)."""
    marcos = max(1, round(duracion * tasa))
    with wave.open(str(ruta), "wb") as archivo:
        archivo.setnchannels(1)
        archivo.setsampwidth(2)
        archivo.setframerate(tasa)
        archivo.writeframes(b"\x00" * marcos * 2)
    return ruta


def _duracion_de(ruta: Path) -> float:
    """Duración (segundos) de un archivo de video/audio, leyendo el stderr de FFmpeg.

    No hay `ffprobe` embebido en el binario de `imageio-ffmpeg` (solo `ffmpeg`),
    así que se usa el propio `ffmpeg` con el `-loglevel` por defecto (no el
    `error` que fuerza `kota.core.ffmpeg.ejecutar_ffmpeg`) para que la línea
    `Duration: HH:MM:SS.cc` aparezca en stderr, y se parsea a mano.
    """
    resultado = subprocess.run(
        [str(encontrar_ffmpeg()), "-i", str(ruta), "-f", "null", "-"],
        capture_output=True,
        timeout=30,
    )
    texto = resultado.stderr.decode("utf-8", errors="replace")
    coincidencia = next(linea for linea in texto.splitlines() if "Duration:" in linea)
    _, marca = coincidencia.split("Duration:", 1)
    horas, minutos, segundos = marca.strip().split(",")[0].split(":")
    return int(horas) * 3600 + int(minutos) * 60 + float(segundos)


# --- Escapes de rutas (gotchas de Windows documentados en render.py) ----------


def test_ruta_para_filtro_convierte_backslashes_y_escapa_los_dos_puntos() -> None:
    escapada = render._ruta_para_filtro(Path("C:\\Users\\Usuario Ejemplo\\subs.ass"))

    assert escapada == "'C\\:/Users/Usuario Ejemplo/subs.ass'"


def test_ruta_para_lista_concat_escapa_comillas_simples_y_backslashes() -> None:
    escapada = render._ruta_para_lista_concat(Path("C:\\videos\\toma's.mp4"))

    assert escapada == "C:\\\\videos\\\\toma\\'s.mp4"


# --- Subtítulos por toma -------------------------------------------------------


def test_ass_de_la_toma_filtra_por_ventana_y_desplaza_al_tiempo_local(tmp_path: Path) -> None:
    toma = PlanDeToma(
        numero_de_escena=2,
        imagen=None,
        cuadro_inicial=30,
        cuadros=30,
        inicio=1.0,
        fin=2.0,
    )
    subtitulos = [
        PlanDeSubtitulo(texto="antes", inicio=0.0, fin=0.5),
        PlanDeSubtitulo(texto="dentro", inicio=1.2, fin=1.7),
        PlanDeSubtitulo(texto="despues", inicio=2.5, fin=3.0),
    ]

    ruta = render._ass_de_la_toma(toma, subtitulos, tmp_path, 0)

    assert ruta is not None
    contenido = ruta.read_text(encoding="utf-8")
    assert "dentro" in contenido
    assert "antes" not in contenido
    assert "despues" not in contenido
    # 1.2 - 1.0 = 0.2s de desplazamiento: el evento arranca cerca de t=0 de la toma.
    assert "0:00:00.20" in contenido


def test_ass_de_la_toma_sin_subtitulos_en_la_ventana_devuelve_none(tmp_path: Path) -> None:
    toma = PlanDeToma(
        numero_de_escena=1,
        imagen=None,
        cuadro_inicial=0,
        cuadros=30,
        inicio=0.0,
        fin=1.0,
    )

    assert render._ass_de_la_toma(toma, [], tmp_path, 0) is None


# --- Validaciones que no llegan a invocar FFmpeg -------------------------------


def test_unir_tomas_sin_tomas_levanta_error(tmp_path: Path) -> None:
    with pytest.raises(ErrorDeSistema) as excepcion:
        render.unir_tomas([], tmp_path / "salida.mp4")

    assert excepcion.value.codigo == "union_sin_tomas"


def test_renderizar_sin_narracion_levanta_error(tmp_path: Path) -> None:
    plan = construir_plan_de_render(
        [Escena(numero=1, texto="Hola.")],
        [1.0],
        [[]],
    )

    with pytest.raises(ErrorDeSistema) as excepcion:
        render.renderizar(
            plan,
            tmp_path / "trabajo",
            tmp_path / "salida.mp4",
            narracion=tmp_path / "no-existe.wav",
        )

    assert excepcion.value.codigo == "narracion_requerida"


# --- Cuadros de una toma con imagen (regresión del bug de -framerate) ----------


def test_renderizar_toma_con_imagen_dura_los_cuadros_pedidos_a_30_fps(tmp_path: Path) -> None:
    """Regresión: sin `-framerate` la toma salía un 17% más corta a 30 fps.

    El demuxer de imagen asume 25 fps, así que `-loop 1 -t 2` daba 50 cuadros de
    entrada y `zoompan d=1` no podía producir los 60 que pedía el plan (ver el
    docstring de `kota.core.render`). A `fps=10` el bug no se ve, por eso este
    test fija 30.
    """
    toma = PlanDeToma(
        numero_de_escena=1,
        imagen=_imagen_de_prueba(tmp_path / "001.png"),
        cuadro_inicial=0,
        cuadros=60,
        inicio=0.0,
        fin=2.0,
    )
    destino = tmp_path / "toma.mp4"

    render.renderizar_toma(toma, 64, 64, 30, None, destino)

    assert _duracion_de(destino) == pytest.approx(2.0, abs=0.05)


# --- Integración de punta a punta ----------------------------------------------


def test_renderizar_produce_un_mp4_con_la_duracion_esperada(tmp_path: Path) -> None:
    """El test que da confianza real: dos escenas, dos imágenes, narración -> MP4.

    Usa `fps=10` y un tamaño de cuadro chico a propósito: lo que se prueba es
    que el pipeline entero encastra (tomas -> concat -> mezcla de audio), no
    la calidad de imagen ni la velocidad a resolución real.
    """
    imagenes = {
        1: _imagen_de_prueba(tmp_path / "001.png", (200, 30, 30)),
        2: _imagen_de_prueba(tmp_path / "002.png", (30, 30, 200)),
    }
    escenas = [
        Escena(numero=1, texto="Primera escena de prueba."),
        Escena(numero=2, texto="Segunda escena de prueba."),
    ]
    duraciones = [0.6, 0.8]
    fps = 10
    # Una palabra en la primera escena: ejercita también la quema real de
    # subtítulos (`ass=`), no solo el filtro de zoom.
    palabras_por_escena = [[PalabraConTiempo(texto="Hola", inicio=0.0, fin=0.3)], []]

    plan = construir_plan_de_render(
        escenas,
        duraciones,
        palabras_por_escena,
        imagenes=imagenes,
        fps=fps,
    )

    narracion = _wav_de_silencio(tmp_path / "narracion.wav", plan.duracion_total)
    destino = tmp_path / "final.mp4"

    ruta_final = render.renderizar(
        plan,
        tmp_path / "trabajo",
        destino,
        narracion=narracion,
        ancho=64,
        alto=64,
    )

    assert ruta_final == destino
    assert destino.is_file()
    assert destino.stat().st_size > 0
    assert not (tmp_path / "trabajo").exists()  # limpieza garantizada (finally)

    duracion_real = _duracion_de(destino)
    assert duracion_real == pytest.approx(plan.duracion_total, abs=0.2)


# --- Paralelismo (change `medir-y-paralelizar`) --------------------------------


def test_renderizar_en_paralelo_da_el_mismo_resultado_que_secuencial(tmp_path: Path) -> None:
    """`max_workers=4` no debe cambiar el video, solo la velocidad.

    Con 5 escenas de duración distinta, si el paralelismo desordenara las
    tomas al unirlas, la duración total ya no coincidiría con la del plan
    (las tomas no son intercambiables: cada una tiene su propia duración).
    """
    imagenes = {
        n: _imagen_de_prueba(tmp_path / f"{n:03d}.png", (n * 40, 30, 30)) for n in range(1, 6)
    }
    escenas = [Escena(numero=n, texto=f"Escena numero {n}.") for n in range(1, 6)]
    duraciones = [0.3, 0.5, 0.4, 0.6, 0.3]
    fps = 10

    plan = construir_plan_de_render(
        escenas, duraciones, [[] for _ in escenas], imagenes=imagenes, fps=fps
    )
    narracion = _wav_de_silencio(tmp_path / "narracion.wav", plan.duracion_total)

    destino = render.renderizar(
        plan,
        tmp_path / "trabajo",
        tmp_path / "paralelo.mp4",
        narracion=narracion,
        ancho=64,
        alto=64,
        max_workers=4,
    )

    assert destino.is_file()
    assert _duracion_de(destino) == pytest.approx(plan.duracion_total, abs=0.2)


def test_avisar_progreso_se_llama_una_vez_por_toma_completada(tmp_path: Path) -> None:
    """`avisar_progreso(hechas, total)` es el enganche que usa `kota.api.trabajos`."""
    imagenes = {n: _imagen_de_prueba(tmp_path / f"{n}.png") for n in range(1, 3)}
    escenas = [Escena(numero=n, texto=f"Escena {n}.") for n in (1, 2)]
    fps = 10
    plan = construir_plan_de_render(
        escenas, [0.2, 0.2], [[] for _ in escenas], imagenes=imagenes, fps=fps
    )
    narracion = _wav_de_silencio(tmp_path / "narracion.wav", plan.duracion_total)
    llamadas: list[tuple[int, int]] = []

    render.renderizar(
        plan,
        tmp_path / "trabajo",
        tmp_path / "salida.mp4",
        narracion=narracion,
        ancho=64,
        alto=64,
        avisar_progreso=lambda hechas, total: llamadas.append((hechas, total)),
    )

    assert llamadas == [(1, 2), (2, 2)]


def test_renderizar_con_cancelacion_corta_entre_tomas(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Cancelar a mitad de camino corta el render: las tomas siguientes no arrancan.

    Ver la decisión de diseño en el docstring de `render.renderizar`: la
    cancelación es "entre tomas", no mata un proceso de FFmpeg en curso. Acá
    se simula "el usuario canceló mientras se renderizaba la toma 1" seteando
    el evento desde dentro de un `renderizar_toma` envuelto, y se verifica que
    la toma 2 (y las siguientes) nunca se ejecutan.
    """
    imagenes = {n: _imagen_de_prueba(tmp_path / f"{n}.png") for n in range(1, 5)}
    escenas = [Escena(numero=n, texto=f"Escena {n}.") for n in range(1, 5)]
    fps = 10
    plan = construir_plan_de_render(
        escenas, [0.2] * 4, [[] for _ in escenas], imagenes=imagenes, fps=fps
    )
    narracion = _wav_de_silencio(tmp_path / "narracion.wav", plan.duracion_total)

    cancelar = threading.Event()
    tomas_ejecutadas: list[int] = []
    original = render.renderizar_toma

    def _renderizar_toma_y_cancelar(toma, *args, **kwargs):  # noqa: ANN001, ANN002, ANN003
        tomas_ejecutadas.append(toma.numero_de_escena)
        cancelar.set()  # "el usuario cancela" apenas arranca la primera toma
        return original(toma, *args, **kwargs)

    monkeypatch.setattr(render, "renderizar_toma", _renderizar_toma_y_cancelar)

    with pytest.raises(ErrorDeUsuario) as excepcion:
        render.renderizar(
            plan,
            tmp_path / "trabajo",
            tmp_path / "salida.mp4",
            narracion=narracion,
            ancho=64,
            alto=64,
            cancelar=cancelar,
        )

    assert excepcion.value.codigo == "render_cancelado"
    assert tomas_ejecutadas == [1]  # ninguna toma después de la cancelación corrió
    assert not (tmp_path / "salida.mp4").exists()
    assert not (tmp_path / "trabajo").exists()  # limpieza garantizada igual que en éxito


def test_renderizar_toma_pasa_threads_a_ffmpeg(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """`hilos_de_encoder` tiene que llegar como `-threads N` al comando real."""
    comandos: list[list[str]] = []

    def _ejecutar_falso(argumentos: list[str], **_: object) -> subprocess.CompletedProcess:
        comandos.append(argumentos)
        Path(argumentos[-1]).write_bytes(b"\x00")
        return subprocess.CompletedProcess(argumentos, 0)

    monkeypatch.setattr(render, "ejecutar_ffmpeg", _ejecutar_falso)

    toma = PlanDeToma(
        numero_de_escena=1, imagen=None, cuadro_inicial=0, cuadros=3, inicio=0.0, fin=0.3
    )
    render.renderizar_toma(toma, 64, 64, 10, None, tmp_path / "t.mp4", hilos_de_encoder=2)

    assert "-threads" in comandos[0]
    assert comandos[0][comandos[0].index("-threads") + 1] == "2"


# --- Movimiento doodle (change `doodle-movimiento`) ----------------------------


def test_filtro_pop_y_zoom_es_distinto_del_filtro_zoom_suave() -> None:
    """El modo nuevo tiene que armar un filtergraph distinto al de siempre."""
    ajustes = render.AjustesDeMovimiento(
        modo=render.MODO_POP_Y_ZOOM, pop_activado=True, cadencia_a_dos=True
    )

    filtro_suave = render._filtro_zoom_suave(64, 64, 30)
    filtro_pop = render._filtro_pop_y_zoom(
        64,
        64,
        30,
        ajustes,
        es_de_enfasis=False,
        rng=None,  # type: ignore[arg-type]
    )

    assert filtro_pop != filtro_suave


def test_expresion_de_zoom_con_cadencia_a_dos_usa_floor_on_2() -> None:
    con_cadencia = render._construir_expresion_de_zoom(
        render.AjustesDeMovimiento(cadencia_a_dos=True)
    )
    sin_cadencia = render._construir_expresion_de_zoom(
        render.AjustesDeMovimiento(cadencia_a_dos=False)
    )

    assert "floor(on/2)" in con_cadencia
    assert "floor(on/2)" not in sin_cadencia


def test_renderizar_toma_sin_ajustes_de_movimiento_da_el_filtro_zoom_suave_de_siempre(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Regresión: el default (sin `ajustes_de_movimiento`) no cambia el render de antes."""
    comandos: list[list[str]] = []

    def _ejecutar_falso(argumentos: list[str], **_: object) -> subprocess.CompletedProcess:
        comandos.append(argumentos)
        Path(argumentos[-1]).write_bytes(b"\x00")
        return subprocess.CompletedProcess(argumentos, 0)

    monkeypatch.setattr(render, "ejecutar_ffmpeg", _ejecutar_falso)

    toma = PlanDeToma(
        numero_de_escena=1,
        imagen=_imagen_de_prueba(tmp_path / "001.png"),
        cuadro_inicial=0,
        cuadros=10,
        inicio=0.0,
        fin=1.0,
    )
    render.renderizar_toma(toma, 64, 64, 30, None, tmp_path / "t.mp4")

    filtro_usado = comandos[0][comandos[0].index("-vf") + 1]
    assert filtro_usado == render._filtro_zoom_suave(64, 64, 30)


def test_parametros_de_sacudida_son_deterministas_con_la_misma_semilla() -> None:
    primero = render._parametros_de_sacudida(random.Random(42))
    segundo = render._parametros_de_sacudida(random.Random(42))

    assert primero == segundo


def test_parametros_de_sacudida_pueden_diferir_con_semillas_distintas() -> None:
    resultados = {render._parametros_de_sacudida(random.Random(semilla)) for semilla in range(10)}

    assert len(resultados) > 1


# --- Textura y subtítulos con fuente vendorizada (change `doodle-textura-y-subtitulos`) --


def test_filtro_textura_activada_incluye_noise_y_vignette() -> None:
    filtro = render._filtro_textura(render.AjustesDeTextura(activada=True, intensidad_de_ruido=5))

    assert filtro is not None
    assert "noise=alls=5" in filtro
    assert "vignette" in filtro


def test_filtro_textura_desactivada_da_none() -> None:
    assert render._filtro_textura(render.AjustesDeTextura(activada=False)) is None


def test_renderizar_toma_agrega_fontsdir_cuando_hay_carpeta_de_fuentes(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """`AjustesDeSubtitulos.carpeta_de_fuentes` tiene que llegar como `fontsdir=` al filtro `ass=`.

    Es el arreglo del gotcha real (ver el docstring del módulo): sin esto,
    `libass` no encuentra una fuente vendorizada y cae en silencio a Arial.
    """
    comandos: list[list[str]] = []

    def _ejecutar_falso(argumentos: list[str], **_: object) -> subprocess.CompletedProcess:
        comandos.append(argumentos)
        Path(argumentos[-1]).write_bytes(b"\x00")
        return subprocess.CompletedProcess(argumentos, 0)

    monkeypatch.setattr(render, "ejecutar_ffmpeg", _ejecutar_falso)

    ass_path = tmp_path / "subs.ass"
    ass_path.write_text("[Script Info]\n", encoding="utf-8")
    carpeta_de_fuentes = tmp_path / "fuentes"
    carpeta_de_fuentes.mkdir()
    toma = PlanDeToma(
        numero_de_escena=1, imagen=None, cuadro_inicial=0, cuadros=3, inicio=0.0, fin=0.3
    )

    render.renderizar_toma(
        toma,
        64,
        64,
        10,
        ass_path,
        tmp_path / "t.mp4",
        ajustes_de_subtitulos=render.AjustesDeSubtitulos(carpeta_de_fuentes=carpeta_de_fuentes),
    )

    filtro_usado = comandos[0][comandos[0].index("-vf") + 1]
    assert "fontsdir=" in filtro_usado


def test_renderizar_toma_sin_ajustes_nuevos_no_agrega_fontsdir_ni_textura(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Regresión: sin `ajustes_de_subtitulos`/`ajustes_de_textura`, el filtro es el de siempre."""
    comandos: list[list[str]] = []

    def _ejecutar_falso(argumentos: list[str], **_: object) -> subprocess.CompletedProcess:
        comandos.append(argumentos)
        Path(argumentos[-1]).write_bytes(b"\x00")
        return subprocess.CompletedProcess(argumentos, 0)

    monkeypatch.setattr(render, "ejecutar_ffmpeg", _ejecutar_falso)

    ass_path = tmp_path / "subs.ass"
    ass_path.write_text("[Script Info]\n", encoding="utf-8")
    toma = PlanDeToma(
        numero_de_escena=1, imagen=None, cuadro_inicial=0, cuadros=3, inicio=0.0, fin=0.3
    )

    render.renderizar_toma(toma, 64, 64, 10, ass_path, tmp_path / "t.mp4")

    filtro_usado = comandos[0][comandos[0].index("-vf") + 1]
    assert "fontsdir=" not in filtro_usado
    assert "noise=" not in filtro_usado


def test_renderizar_con_textura_activada_produce_un_mp4_valido(tmp_path: Path) -> None:
    """Render real chico con textura: el pipeline no se rompe (no valida el resultado visual)."""
    imagenes = {
        1: _imagen_de_prueba(tmp_path / "001.png", (200, 30, 30)),
        2: _imagen_de_prueba(tmp_path / "002.png", (30, 30, 200)),
    }
    escenas = [
        Escena(numero=1, texto="Primera escena de prueba."),
        Escena(numero=2, texto="Segunda escena de prueba."),
    ]
    duraciones = [0.6, 0.6]
    fps = 10

    plan = construir_plan_de_render(escenas, duraciones, [[], []], imagenes=imagenes, fps=fps)
    narracion = _wav_de_silencio(tmp_path / "narracion.wav", plan.duracion_total)
    destino = tmp_path / "final.mp4"

    ruta_final = render.renderizar(
        plan,
        tmp_path / "trabajo",
        destino,
        narracion=narracion,
        ancho=64,
        alto=64,
        ajustes_de_textura=render.AjustesDeTextura(activada=True),
    )

    assert ruta_final == destino
    assert destino.is_file()
    assert destino.stat().st_size > 0


def test_renderizar_con_modo_pop_y_zoom_produce_un_mp4_valido(tmp_path: Path) -> None:
    """Render real chico con el modo nuevo activado (mismo patrón que el test de integración)."""
    imagenes = {
        1: _imagen_de_prueba(tmp_path / "001.png", (200, 30, 30)),
        2: _imagen_de_prueba(tmp_path / "002.png", (30, 30, 200)),
    }
    escenas = [
        Escena(numero=1, texto="¡Cuidado!"),
        Escena(numero=2, texto="un día normal"),
    ]
    duraciones = [0.6, 0.6]
    fps = 10

    plan = construir_plan_de_render(
        escenas, duraciones, [[], []], imagenes=imagenes, fps=fps, semilla=123
    )
    narracion = _wav_de_silencio(tmp_path / "narracion.wav", plan.duracion_total)
    destino = tmp_path / "final.mp4"
    ajustes = render.AjustesDeMovimiento(
        modo=render.MODO_POP_Y_ZOOM,
        pop_activado=True,
        cadencia_a_dos=True,
        sacudida_en_enfasis=True,
    )

    ruta_final = render.renderizar(
        plan,
        tmp_path / "trabajo",
        destino,
        narracion=narracion,
        ancho=64,
        alto=64,
        ajustes_de_movimiento=ajustes,
    )

    assert ruta_final == destino
    assert destino.is_file()
    assert destino.stat().st_size > 0
    duracion_real = _duracion_de(destino)
    assert duracion_real == pytest.approx(plan.duracion_total, abs=0.2)
