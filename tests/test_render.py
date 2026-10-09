"""Tests de `kota.core.render`: el ejecutor de FFmpeg de punta a punta.

`test_renderizar_produce_un_mp4_con_la_duracion_esperada` es el test que
importa de verdad: corre el pipeline completo (tomas + concat + mezcla de
audio) con FFmpeg real sobre imágenes y audio generados al vuelo. El resto
son tests unitarios chicos de las funciones de apoyo (escapes de rutas,
recorte de subtítulos por toma, validaciones que no llegan a tocar FFmpeg).
"""

from __future__ import annotations

import math
import random
import struct
import subprocess
import threading
import time
import wave
from pathlib import Path

import pytest
from PIL import Image

from kota.core import ffmpeg, render
from kota.core.errores import ErrorDeSistema, ErrorDeUsuario
from kota.core.esquema import Escena
from kota.core.ffmpeg import ejecutar_ffmpeg, encontrar_ffmpeg
from kota.core.plan_de_render import PlanDeSubtitulo, PlanDeToma, construir_plan_de_render
from kota.providers.base import PalabraConTiempo

# --- Helpers de test ----------------------------------------------------------


def _imagen_de_prueba(ruta: Path, color: tuple[int, int, int] = (200, 30, 30)) -> Path:
    """Una imagen de 4x4 (Pillow es dependencia de dev, ver `tests/caracterizacion_boceto`)."""
    Image.new("RGB", (4, 4), color).save(ruta)
    return ruta


def _video_de_prueba(
    ruta: Path, color: str = "red", duracion: float = 1.0, fps: int = 10
) -> Path:
    """Un MP4 real y corto (fuente `lavfi color=`), para los tests del change
    `mezclar-video-e-imagenes`. Sin audio a propósito: no hace falta para
    probar que `renderizar_toma` lo descarta con `-an`."""
    ejecutar_ffmpeg(
        [
            "-f",
            "lavfi",
            "-i",
            f"color=c={color}:s=64x64:d={duracion:.6f}:r={fps}",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            str(ruta),
        ]
    )
    return ruta


def _tiene_pista_de_audio(ruta: Path) -> bool:
    """``True`` si `ruta` tiene al menos una pista de audio, leyendo el stderr de FFmpeg."""
    resultado = subprocess.run(
        [str(encontrar_ffmpeg()), "-i", str(ruta), "-f", "null", "-"],
        capture_output=True,
        timeout=30,
    )
    return "Audio:" in resultado.stderr.decode("utf-8", errors="replace")


def _wav_de_silencio(ruta: Path, duracion: float, tasa: int = 8000) -> Path:
    """WAV mono de 16 bits, silencioso, de `duracion` segundos (como `ProveedorDeVozFalso`)."""
    marcos = max(1, round(duracion * tasa))
    with wave.open(str(ruta), "wb") as archivo:
        archivo.setnchannels(1)
        archivo.setsampwidth(2)
        archivo.setframerate(tasa)
        archivo.writeframes(b"\x00" * marcos * 2)
    return ruta


def _wav_de_tono_bajo(ruta: Path, duracion: float, tasa: int = 8000) -> Path:
    """WAV mono de 16 bits con un tono parejo y bajo (no silencio digital puro).

    Solo para el test de RMS del SFX (ver `_rms_de_ventana`): `loudnorm`
    trata "silencio total + piso de ruido inaudible" como una señal casi nula
    y le aplica una ganancia enorme para llegar al LUFS objetivo (verificado:
    ~3600/32767 de RMS de salida, nada inaudible), lo que ahoga cualquier
    comparación de energía entre "con SFX" y "sin SFX" en una ventana chica.
    Un tono real (aunque bajo) le da a `loudnorm` una señal con la que
    normalizar de forma predecible, como sería con narración real de un
    proveedor de voz (que nunca es silencio digital puro).
    """
    marcos = max(1, round(duracion * tasa))
    amplitud = 3000  # bajo (~9% de escala completa), pero una señal real, no cero
    muestras = bytearray()
    for i in range(marcos):
        valor = int(amplitud * math.sin(2 * math.pi * 220 * i / tasa))
        muestras += valor.to_bytes(2, byteorder="little", signed=True)
    with wave.open(str(ruta), "wb") as archivo:
        archivo.setnchannels(1)
        archivo.setsampwidth(2)
        archivo.setframerate(tasa)
        archivo.writeframes(bytes(muestras))
    return ruta


def _rms_de_ventana(ruta: Path, inicio: float, duracion: float, tmp_path: Path) -> float:
    """RMS (energía) de una ventana de audio de `ruta` (video o WAV), extraída con FFmpeg.

    Usado por la verificación real del SFX de pop (change `doodle-sonidos`):
    no hay forma de "escuchar" en un test, así que se mide. Se extrae la
    ventana a un WAV PCM 16 bits mono (`-acodec pcm_s16le`) y se calcula el
    RMS a mano con `wave`/`struct` — sin `audioop` (removido en Python 3.13)
    ni `numpy` (no es una dependencia de Kota).
    """
    ventana = tmp_path / "_ventana_rms.wav"
    ejecutar_ffmpeg(
        [
            "-i",
            str(ruta),
            "-ss",
            f"{inicio:.6f}",
            "-t",
            f"{duracion:.6f}",
            "-vn",
            "-acodec",
            "pcm_s16le",
            "-ar",
            "44100",
            "-ac",
            "1",
            str(ventana),
        ]
    )
    with wave.open(str(ventana), "rb") as archivo:
        datos = archivo.readframes(archivo.getnframes())
    muestras = struct.unpack(f"<{len(datos) // 2}h", datos)
    if not muestras:
        return 0.0
    return math.sqrt(sum(muestra * muestra for muestra in muestras) / len(muestras))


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


# --- Clips de video en vez de imagen fija (change `mezclar-video-e-imagenes`) --


def test_renderizar_toma_con_video_mas_corto_congela_el_ultimo_cuadro(tmp_path: Path) -> None:
    """El video mide 1s pero la toma necesita 2s: se sostiene el último cuadro
    (decisión con el usuario), no se estira el video ni se corta la toma."""
    toma = PlanDeToma(
        numero_de_escena=1,
        imagen=_video_de_prueba(tmp_path / "001.mp4", "blue", duracion=1.0, fps=10),
        cuadro_inicial=0,
        cuadros=20,  # 2s a 10 fps
        inicio=0.0,
        fin=2.0,
    )
    destino = tmp_path / "toma.mp4"

    render.renderizar_toma(toma, 64, 64, 10, None, destino)

    assert _duracion_de(destino) == pytest.approx(2.0, abs=0.1)


def test_renderizar_toma_con_video_mas_largo_lo_recorta(tmp_path: Path) -> None:
    """El video mide 4s pero la toma necesita 2s: se corta a los 2s del plan."""
    toma = PlanDeToma(
        numero_de_escena=1,
        imagen=_video_de_prueba(tmp_path / "001.mp4", "blue", duracion=4.0, fps=10),
        cuadro_inicial=0,
        cuadros=20,  # 2s a 10 fps
        inicio=0.0,
        fin=2.0,
    )
    destino = tmp_path / "toma.mp4"

    render.renderizar_toma(toma, 64, 64, 10, None, destino)

    assert _duracion_de(destino) == pytest.approx(2.0, abs=0.1)


def test_renderizar_toma_con_video_descarta_el_audio_del_clip(tmp_path: Path) -> None:
    """La narración de Kota es la única pista de audio del video final: el
    audio que traiga el clip de origen (si trae) se descarta siempre."""
    toma = PlanDeToma(
        numero_de_escena=1,
        imagen=_video_de_prueba(tmp_path / "001.mp4", "green", duracion=1.0, fps=10),
        cuadro_inicial=0,
        cuadros=10,
        inicio=0.0,
        fin=1.0,
    )
    destino = tmp_path / "toma.mp4"

    render.renderizar_toma(toma, 64, 64, 10, None, destino)

    assert not _tiene_pista_de_audio(destino)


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


def test_renderizar_en_paralelo_pasa_cancelar_a_cada_toma(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """El branch de `ThreadPoolExecutor` (`max_workers>1`) también propaga `cancelar`.

    La cancelación real (matar el proceso en curso) depende de que cada toma
    reciba el mismo `threading.Event`, sin importar si corre secuencial o en
    uno de los workers del pool.
    """
    imagenes = {n: _imagen_de_prueba(tmp_path / f"{n}.png") for n in range(1, 4)}
    escenas = [Escena(numero=n, texto=f"Escena {n}.") for n in range(1, 4)]
    fps = 10
    plan = construir_plan_de_render(
        escenas, [0.2] * 3, [[] for _ in escenas], imagenes=imagenes, fps=fps
    )
    narracion = _wav_de_silencio(tmp_path / "narracion.wav", plan.duracion_total)

    cancelares_recibidos: list[threading.Event | None] = []
    original = render.renderizar_toma

    def _renderizar_toma_y_registrar(toma, *args, **kwargs):  # noqa: ANN001, ANN002, ANN003
        cancelares_recibidos.append(kwargs.get("cancelar"))
        return original(toma, *args, **kwargs)

    monkeypatch.setattr(render, "renderizar_toma", _renderizar_toma_y_registrar)

    cancelar = threading.Event()
    render.renderizar(
        plan,
        tmp_path / "trabajo",
        tmp_path / "paralelo2.mp4",
        narracion=narracion,
        ancho=64,
        alto=64,
        max_workers=2,
        cancelar=cancelar,
    )

    assert len(cancelares_recibidos) == 3
    assert all(recibido is cancelar for recibido in cancelares_recibidos)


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
    """Cancelar corta el render: ninguna toma posterior a la cancelación arranca.

    Este test cubre el chequeo barato "entre tomas" (`renderizar_toma` está
    mockeado acá, así que no llega a ejercitar la muerte real del proceso de
    FFmpeg -- eso lo cubre `test_ffmpeg.py` y
    `test_renderizar_mata_el_proceso_de_ffmpeg_a_mitad_de_una_toma` más abajo).
    Se simula "el usuario canceló mientras se renderizaba la toma 1" seteando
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


def test_renderizar_mata_el_proceso_de_ffmpeg_a_mitad_de_una_toma(tmp_path: Path) -> None:
    """Cancelar a mitad de la PRIMERA toma en curso (no entre tomas) también corta rápido.

    A diferencia de `test_renderizar_con_cancelacion_corta_entre_tomas` (que
    mockea `renderizar_toma` y nunca llega a tocar FFmpeg), acá corre FFmpeg
    de verdad de punta a punta: dos tomas de duración generosa a resolución
    real, y `cancelar` se activa desde otro hilo mientras la primera sigue
    codificando. Es la prueba de que el arreglo de raíz (matar el proceso en
    curso, no solo dejar de arrancar el siguiente) funciona a través de todo
    `renderizar()`, no solo en `ejecutar_ffmpeg` en aislamiento.
    """
    imagenes = {
        1: _imagen_de_prueba(tmp_path / "1.png"),
        2: _imagen_de_prueba(tmp_path / "2.png"),
    }
    escenas = [Escena(numero=1, texto="Escena 1."), Escena(numero=2, texto="Escena 2.")]
    fps = 24
    # Duración/resolución generosas: si las dos tomas corrieran completas
    # tardarían bastante más que la ventana de cancelación (~0.4s) más el
    # margen de este assert.
    plan = construir_plan_de_render(
        escenas, [6.0, 6.0], [[] for _ in escenas], imagenes=imagenes, fps=fps
    )
    narracion = _wav_de_silencio(tmp_path / "narracion.wav", plan.duracion_total)

    cancelar = threading.Event()
    threading.Timer(0.4, cancelar.set).start()

    inicio = time.monotonic()
    with pytest.raises(ErrorDeUsuario) as excepcion:
        render.renderizar(
            plan,
            tmp_path / "trabajo",
            tmp_path / "salida.mp4",
            narracion=narracion,
            ancho=960,
            alto=540,
            ajustes_de_textura=render.AjustesDeTextura(activada=True),
            cancelar=cancelar,
        )
    transcurrido = time.monotonic() - inicio

    assert excepcion.value.codigo == "render_cancelado"
    assert transcurrido < 5.0  # muy por debajo de lo que tardarían las dos tomas completas
    assert not (tmp_path / "salida.mp4").exists()
    assert not (tmp_path / "trabajo").exists()  # el `finally` de `renderizar` corrió igual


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


def test_renderizar_toma_usa_un_timeout_corto_para_cancelar_rapido(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Cancelar no debe esperar el timeout genérico de 10 minutos por una toma colgada."""
    kwargs_capturados: dict[str, object] = {}

    def _ejecutar_falso(argumentos: list[str], **kwargs: object) -> subprocess.CompletedProcess:
        kwargs_capturados.update(kwargs)
        Path(argumentos[-1]).write_bytes(b"\x00")
        return subprocess.CompletedProcess(argumentos, 0)

    monkeypatch.setattr(render, "ejecutar_ffmpeg", _ejecutar_falso)

    toma = PlanDeToma(
        numero_de_escena=1, imagen=None, cuadro_inicial=0, cuadros=3, inicio=0.0, fin=0.3
    )
    render.renderizar_toma(toma, 64, 64, 10, None, tmp_path / "t.mp4")

    assert kwargs_capturados["timeout"] == render.TIMEOUT_POR_TOMA
    assert render.TIMEOUT_POR_TOMA < 120  # bien por debajo del timeout genérico (600s)


def test_renderizar_toma_pasa_cancelar_a_ejecutar_ffmpeg(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """`cancelar` tiene que llegar tal cual hasta `ejecutar_ffmpeg` (no perderse en el camino)."""
    kwargs_capturados: dict[str, object] = {}

    def _ejecutar_falso(argumentos: list[str], **kwargs: object) -> subprocess.CompletedProcess:
        kwargs_capturados.update(kwargs)
        Path(argumentos[-1]).write_bytes(b"\x00")
        return subprocess.CompletedProcess(argumentos, 0)

    monkeypatch.setattr(render, "ejecutar_ffmpeg", _ejecutar_falso)

    cancelar = threading.Event()
    toma = PlanDeToma(
        numero_de_escena=1, imagen=None, cuadro_inicial=0, cuadros=3, inicio=0.0, fin=0.3
    )
    render.renderizar_toma(toma, 64, 64, 10, None, tmp_path / "t.mp4", cancelar=cancelar)

    assert kwargs_capturados["cancelar"] is cancelar


def test_render_cancelado_es_el_mismo_codigo_en_ffmpeg_y_en_render() -> None:
    """`render.RENDER_CANCELADO` reexporta la constante de `ffmpeg.py`, no una copia separada.

    Ver el comentario junto a la reexportación en `render.py`: la cancelación
    detectada *entre* tomas (`render.py`) y la detectada *durante* una toma
    (`ffmpeg.ejecutar_ffmpeg`, matando el proceso) tienen que dar el mismo
    `codigo`, para que quien atrapa el error no tenga que distinguir de dónde
    vino.
    """
    assert render.RENDER_CANCELADO is ffmpeg.RENDER_CANCELADO
    assert render.RENDER_CANCELADO == "render_cancelado"


# --- Zoom alternado y continuo entre tomas (change `zoom-alternado-y-continuo`) --


def _toma_con_imagen(numero: int, cuadros: int, imagen: Path | None) -> PlanDeToma:
    return PlanDeToma(
        numero_de_escena=numero,
        imagen=imagen,
        cuadro_inicial=0,
        cuadros=cuadros,
        inicio=0.0,
        fin=cuadros / 30,
    )


def test_zooms_de_entrada_alterna_direccion_y_encadena_el_nivel(tmp_path: Path) -> None:
    """Pedido real del usuario: no siempre para adelante, y sin salto en el corte."""
    imagen = _imagen_de_prueba(tmp_path / "001.png")
    tomas = [_toma_con_imagen(n, cuadros=100, imagen=imagen) for n in (1, 2, 3)]

    zooms = render._zooms_de_entrada_por_toma(tomas, render.ZOOM_INCREMENTO_POR_CUADRO, 1.15)

    # Escena 1: arranca en 1.0 acercando.
    assert zooms[0] == (1.0, 1)
    zoom_final_1 = min(1.0 + render.ZOOM_INCREMENTO_POR_CUADRO * 100, 1.15)
    # Escena 2: arranca EXACTAMENTE donde terminó la 1 (sin salto), alejando.
    assert zooms[1][0] == pytest.approx(zoom_final_1)
    assert zooms[1][1] == -1
    zoom_final_2 = max(zoom_final_1 - render.ZOOM_INCREMENTO_POR_CUADRO * 100, 1.0)
    # Escena 3: arranca donde terminó la 2, acercando otra vez.
    assert zooms[2][0] == pytest.approx(zoom_final_2)
    assert zooms[2][1] == 1


def test_zooms_de_entrada_no_avanza_la_cadena_en_tomas_sin_imagen_ni_con_video(
    tmp_path: Path,
) -> None:
    """Una toma sin imagen (fondo liso) o con video no usa este filtro: no debe
    "gastar" un paso de la alternancia ni cortar la continuidad de la cadena."""
    imagen = _imagen_de_prueba(tmp_path / "001.png")
    video = _video_de_prueba(tmp_path / "002.mp4")
    tomas = [
        _toma_con_imagen(1, cuadros=100, imagen=imagen),
        _toma_con_imagen(2, cuadros=50, imagen=None),  # fondo liso
        _toma_con_imagen(3, cuadros=50, imagen=video),  # video
        _toma_con_imagen(4, cuadros=100, imagen=imagen),
    ]

    zooms = render._zooms_de_entrada_por_toma(tomas, render.ZOOM_INCREMENTO_POR_CUADRO, 1.15)

    zoom_final_1 = min(1.0 + render.ZOOM_INCREMENTO_POR_CUADRO * 100, 1.15)
    # Las tomas 2 y 3 heredan el estado tal cual, sin avanzarlo ni alternar.
    assert zooms[1] == (zoom_final_1, -1)
    assert zooms[2] == (zoom_final_1, -1)
    # La toma 4 sigue la cadena desde la 1 (la 2 y 3 fueron transparentes),
    # alejando —la alternancia avanzó una sola vez, no tres.
    assert zooms[3][0] == pytest.approx(zoom_final_1)
    assert zooms[3][1] == -1


def test_filtro_zoom_suave_con_direccion_negativa_aleja_en_vez_de_acercar() -> None:
    filtro_acercando = render._filtro_zoom_suave(64, 64, 30, zoom_de_entrada=1.1, direccion=1)
    filtro_alejando = render._filtro_zoom_suave(64, 64, 30, zoom_de_entrada=1.1, direccion=-1)

    assert "min(1.1+" in filtro_acercando
    assert "max(1.1-" in filtro_alejando
    assert filtro_acercando != filtro_alejando


def test_renderizar_toma_zoom_suave_default_arranca_en_1_acercando() -> None:
    """El default de `renderizar_toma` (sin pasar los parámetros nuevos)
    reproduce el filtro de siempre: arrancar en 1.0, acercando."""
    assert render._filtro_zoom_suave(64, 64, 30) == render._filtro_zoom_suave(
        64, 64, 30, zoom_de_entrada=1.0, direccion=1
    )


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


# --- SFX de pop (change `doodle-sonidos`) --------------------------------------


def test_filtro_sfx_arma_asplit_adelay_por_evento_y_los_suma_en_un_amix() -> None:
    filtro = render._filtro_sfx(5, [0.0, 0.25, 1.0], 0.2)

    assert filtro.startswith("[5:a]asplit=3[sfx0][sfx1][sfx2];")
    assert "[sfx0]adelay=0:all=1[sfxd0]" in filtro
    assert "[sfx1]adelay=250:all=1[sfxd1]" in filtro
    assert "[sfx2]adelay=1000:all=1[sfxd2]" in filtro
    assert filtro.endswith(
        "[sfxd0][sfxd1][sfxd2]amix=inputs=3:duration=longest:"
        "dropout_transition=0:normalize=0,volume=0.2[sfx_mix]"
    )


def test_mezclar_audio_sin_sfx_da_el_filtro_de_siempre(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Regresión: `sfx=None` (el default) no cambia el filtergraph de antes de este change."""
    comandos: list[list[str]] = []

    def _ejecutar_falso(argumentos: list[str], **_: object) -> subprocess.CompletedProcess:
        comandos.append(argumentos)
        return subprocess.CompletedProcess(argumentos, 0)

    monkeypatch.setattr(render, "ejecutar_ffmpeg", _ejecutar_falso)

    render.mezclar_audio(
        tmp_path / "video.mp4",
        tmp_path / "narracion.wav",
        None,
        0.25,
        tmp_path / "final.mp4",
    )

    filtro = comandos[0][comandos[0].index("-filter_complex") + 1]
    assert "adelay" not in filtro
    assert "sfx" not in filtro
    assert str(tmp_path / "video.mp4") in comandos[0]


def test_mezclar_audio_con_sfx_agrega_asplit_adelay_y_lo_suma_al_amix_final(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    comandos: list[list[str]] = []

    def _ejecutar_falso(argumentos: list[str], **_: object) -> subprocess.CompletedProcess:
        comandos.append(argumentos)
        return subprocess.CompletedProcess(argumentos, 0)

    monkeypatch.setattr(render, "ejecutar_ffmpeg", _ejecutar_falso)

    render.mezclar_audio(
        tmp_path / "video.mp4",
        tmp_path / "narracion.wav",
        None,
        0.25,
        tmp_path / "final.mp4",
        sfx=tmp_path / "pop.wav",
        tiempos_de_sfx=[0.0, 1.2],
        volumen_sfx=0.18,
    )

    assert str(tmp_path / "pop.wav") in comandos[0]
    filtro = comandos[0][comandos[0].index("-filter_complex") + 1]
    assert "asplit=2" in filtro
    assert "adelay=0:all=1" in filtro
    assert "adelay=1200:all=1" in filtro
    assert "volume=0.18[sfx_mix]" in filtro
    assert filtro.count("dropout_transition=200") == 1  # el amix final (voz + sfx_mix)


def test_renderizar_sin_ajustes_de_sonido_no_mezcla_ningun_sfx(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Regresión: sin `ajustes_de_sonido`, `renderizar` llama a `mezclar_audio` con `sfx=None`."""
    llamadas: list[dict[str, object]] = []
    mezclar_audio_original = render.mezclar_audio

    def _mezclar_audio_espia(*args: object, **kwargs: object) -> None:
        llamadas.append(kwargs)
        mezclar_audio_original(*args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(render, "mezclar_audio", _mezclar_audio_espia)

    imagen = tmp_path / "001.png"
    Image.new("RGB", (4, 4), (200, 30, 30)).save(imagen)
    escenas = [Escena(numero=1, texto="Una escena.")]
    plan = construir_plan_de_render(escenas, [0.4], [[]], imagenes={1: imagen}, fps=10)
    narracion = _wav_de_silencio(tmp_path / "narracion.wav", plan.duracion_total)

    render.renderizar(
        plan, tmp_path / "trabajo", tmp_path / "final.mp4", narracion=narracion, ancho=64, alto=64
    )

    assert llamadas[0]["sfx"] is None
    assert llamadas[0]["tiempos_de_sfx"] == []


def test_renderizar_con_pop_activado_produce_mas_energia_en_la_ventana_del_pop(
    tmp_path: Path,
) -> None:
    """Verificación real (no simulada): el WAV de pop sintético sí suma energía audible.

    Renderiza el mismo plan dos veces (misma narración, mismas imágenes) —
    una con `AjustesDeSonido(pop_activado=True)` y otra sin ningún ajuste de
    sonido — y compara el RMS de la ventana `[0, POP_DURACION_SEGUNDOS]` de
    cada MP4 final (ver `_rms_de_ventana`).

    Usa `_wav_de_tono_bajo`, no `_wav_de_silencio`: se midió a mano que
    `loudnorm` sobre silencio digital puro (más el piso de ruido "inaudible"
    de `RUIDO_DE_PISO_AMPLITUD`) le aplica una ganancia enorme para llegar al
    LUFS objetivo — el resultado ronda el 11% de la escala completa, nada
    inaudible, y ahoga cualquier comparación de energía entre "con SFX" y
    "sin SFX" en una ventana chica (las dos salen con RMS parecido, dominado
    por el ruido amplificado). Con narración real de un proveedor de voz esto
    no pasa (nunca es silencio puro); un tono bajo emula esa realidad sin
    depender de FFmpeg/red para generarlo.
    """
    imagenes = {
        1: _imagen_de_prueba(tmp_path / "001.png", (200, 30, 30)),
        2: _imagen_de_prueba(tmp_path / "002.png", (30, 30, 200)),
    }
    escenas = [
        Escena(numero=1, texto="Primera escena."),
        Escena(numero=2, texto="Segunda escena."),
    ]
    duraciones = [0.8, 0.8]
    fps = 10
    plan = construir_plan_de_render(escenas, duraciones, [[], []], imagenes=imagenes, fps=fps)
    narracion = _wav_de_tono_bajo(tmp_path / "narracion.wav", plan.duracion_total)

    destino_con_pop = tmp_path / "con_pop.mp4"
    render.renderizar(
        plan,
        tmp_path / "trabajo_con_pop",
        destino_con_pop,
        narracion=narracion,
        ancho=64,
        alto=64,
        ajustes_de_sonido=render.AjustesDeSonido(pop_activado=True),
        carpeta_de_sonidos=tmp_path / "sonidos_cache",
    )

    destino_sin_pop = tmp_path / "sin_pop.mp4"
    render.renderizar(
        plan,
        tmp_path / "trabajo_sin_pop",
        destino_sin_pop,
        narracion=narracion,
        ancho=64,
        alto=64,
    )

    ventana_segundos = 0.18  # ~`sonidos.POP_DURACION_SEGUNDOS`, la ventana donde suena el pop
    rms_con_pop = _rms_de_ventana(destino_con_pop, 0.0, ventana_segundos, tmp_path)
    rms_sin_pop = _rms_de_ventana(destino_sin_pop, 0.0, ventana_segundos, tmp_path)

    # Umbral realista, no "el doble": el pop es deliberadamente sutil (no debe
    # tapar la narración, ver `VOLUMEN_SFX_POP_POR_DEFECTO`) y esta narración
    # de prueba ya suena fuerte en toda la ventana (el caso más desfavorable
    # para medir la diferencia). Medido a mano con el envolvente/volumen
    # actuales: ~3.6% de diferencia, consistente entre corridas. 1.02 deja
    # margen por debajo de eso sin exigir un pop que domine la mezcla.
    assert rms_con_pop > rms_sin_pop * 1.02
