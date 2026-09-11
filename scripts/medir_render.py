"""Mide cuánto tarda el render de Kota, de verdad y sobre un proyecto sintético.

Por qué existe (change ``medir-y-paralelizar``)
--------------------------------------------------------------------------------
``PLAN.md`` tenía la hipótesis "paralelizar las tomas da 2–3× más rápido, a
confirmar midiendo". Esto es el instrumento para confirmarla o desmentirla: arma
un proyecto de prueba (imágenes generadas con Pillow + un guion que las
acompaña), sintetiza la voz con
:class:`~kota.providers.falso.ProveedorDeVozFalso` —sin red, sin Azure, sin
depender del clima— y corre :func:`kota.core.render.renderizar` midiendo con
``time.perf_counter``.

No es código de producción: vive en ``scripts/`` y no bajo ``src/kota/`` a
propósito, no tiene tests y puede imprimir por ``print()`` (la prohibición de
``print`` aplica a ``core/``, que tiene que poder correr dentro de una GUI).

Qué mide, y por qué no alcanza con el total
--------------------------------------------------------------------------------
El wall-clock total del pipeline incluye la síntesis de voz, el armado de la
narración y la mezcla de audio final, que son pasos que el paralelismo de tomas
**no** toca. Para que el número sea comparable entre corridas hace falta aislar
la fase de render de tomas, y para eso este script envuelve
``render.renderizar_toma`` con un cronómetro (ver :class:`Cronometro`): con las
marcas de inicio/fin de cada toma se obtiene el wall-clock de la fase
(``max(fin) - min(inicio)``, que es lo correcto tanto en secuencial como en
paralelo), el tiempo medio por toma y la cantidad de llamadas.

Envolver desde afuera en vez de agregarle un hook a ``renderizar()`` mantiene la
API del núcleo sin parámetros que existen solo para medir, y mide exactamente lo
mismo antes y después del cambio de paralelismo.

Uso
--------------------------------------------------------------------------------
``python scripts/medir_render.py`` con los defaults, o por ejemplo::

    python scripts/medir_render.py --escenas 25 --ancho 1280 --alto 720 --fps 30
"""

from __future__ import annotations

import argparse
import os
import shutil
import statistics
import tempfile
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from PIL import Image, ImageDraw

from kota.cli import armar_narracion
from kota.core import render
from kota.core.esquema import Escena
from kota.core.plan_de_render import construir_plan_de_render
from kota.providers.falso import ProveedorDeVozFalso
from kota.providers.tiempos import repartir_palabras_por_silabas

ESCENAS_POR_DEFECTO = 25
ANCHO_POR_DEFECTO = 1280
ALTO_POR_DEFECTO = 720
FPS_POR_DEFECTO = 30
ANCHO_DE_IMAGEN = 640
ALTO_DE_IMAGEN = 360

_PALABRAS = (
    "kota arma el video solo con tu guion",
    "cada escena muestra su imagen con un zoom suave",
    "los subtitulos se queman encima del cuadro",
    "la voz marca el ritmo de todas las tomas",
    "el render junta las tomas sin recomprimir nada",
)
"""Frases base del guion sintético. Se rotan por escena para que el texto (y por
lo tanto la duración del audio falso, que es proporcional a las palabras) no sea
idéntico en todas: así el plan tiene tomas de largos distintos, como un proyecto
real."""


@dataclass
class Cronometro:
    """Marca el inicio y el fin de cada llamada a ``renderizar_toma``.

    ``marcas`` guarda pares ``(inicio, fin)`` en la escala de
    ``time.perf_counter``. El wall-clock de la fase es ``max(fin) - min(inicio)``
    y **no** la suma de las duraciones: con varias tomas en paralelo las
    duraciones se solapan y sumarlas daría el tiempo de CPU, no el del reloj.
    """

    marcas: list[tuple[float, float]] = field(default_factory=list)

    def envolver(self, original: Callable[..., None]) -> Callable[..., None]:
        """Devuelve ``original`` envuelta para que se cronometre cada llamada."""

        def envuelta(*argumentos: object, **claves: object) -> None:
            inicio = time.perf_counter()
            try:
                original(*argumentos, **claves)
            finally:
                self.marcas.append((inicio, time.perf_counter()))

        return envuelta

    @property
    def llamadas(self) -> int:
        return len(self.marcas)

    @property
    def wall_clock(self) -> float:
        """Wall-clock de la fase completa de render de tomas."""
        if not self.marcas:
            return 0.0
        return max(fin for _, fin in self.marcas) - min(inicio for inicio, _ in self.marcas)

    @property
    def promedio_por_toma(self) -> float:
        """Duración media de *una* toma (tiempo de pared de cada llamada)."""
        if not self.marcas:
            return 0.0
        return statistics.fmean(fin - inicio for inicio, fin in self.marcas)


@dataclass(frozen=True)
class Medicion:
    """El resultado de una corrida."""

    workers: int
    hilos_de_encoder: int | None
    total: float
    fase_de_tomas: float
    promedio_por_toma: float
    tomas: int
    duracion_del_video: float


def generar_imagen(ruta: Path, indice: int, ancho: int, alto: int) -> Path:
    """Genera una imagen sintética determinística con algo de detalle para encodear.

    Un color plano le haría el trabajo demasiado fácil a ``libx264`` y la
    medición no se parecería a un doodle real; esto dibuja un degradado de
    fondo más unas figuras, que alcanza para que el encoder tenga algo que
    hacer sin depender de ningún archivo de prueba versionado en el repo.
    """
    imagen = Image.new("RGB", (ancho, alto))
    dibujo = ImageDraw.Draw(imagen)
    base = (indice * 37) % 256
    for y in range(0, alto, 4):
        tono = (base + y // 4) % 256
        dibujo.rectangle([0, y, ancho, y + 4], fill=(tono, (tono * 3) % 256, 255 - tono))
    for n in range(12):
        x = (indice * 53 + n * 97) % ancho
        y = (indice * 31 + n * 61) % alto
        radio = 20 + (n * 7) % 60
        dibujo.ellipse(
            [x - radio, y - radio, x + radio, y + radio],
            outline=((n * 40) % 256, 255 - (n * 20) % 256, (indice * 11) % 256),
            width=3,
        )
    imagen.save(ruta)
    return ruta


def armar_proyecto_sintetico(
    carpeta: Path,
    escenas_pedidas: int,
    ancho_de_imagen: int,
    alto_de_imagen: int,
) -> tuple[list[Escena], dict[int, Path]]:
    """Crea las escenas y sus imágenes emparejadas 1:1 por número.

    Devuelve las escenas y el mapa ``numero de escena -> imagen``, que es
    exactamente la forma que espera
    :func:`~kota.core.plan_de_render.construir_plan_de_render` (la misma que
    produce :func:`kota.core.imagenes.emparejar_por_numero`).
    """
    carpeta_de_imagenes = carpeta / "imagenes"
    carpeta_de_imagenes.mkdir(parents=True, exist_ok=True)

    escenas: list[Escena] = []
    imagenes: dict[int, Path] = {}
    for numero in range(1, escenas_pedidas + 1):
        texto = f"{_PALABRAS[(numero - 1) % len(_PALABRAS)]} numero {numero}."
        escenas.append(Escena(numero=numero, texto=texto))
        imagenes[numero] = generar_imagen(
            carpeta_de_imagenes / f"{numero:03d}.png",
            numero,
            ancho_de_imagen,
            alto_de_imagen,
        )
    return escenas, imagenes


def medir_una_corrida(
    carpeta: Path,
    escenas: list[Escena],
    imagenes: dict[int, Path],
    *,
    ancho: int,
    alto: int,
    fps: int,
    max_workers: int | None = None,
    hilos_de_encoder: int | None = None,
) -> Medicion:
    """Corre el pipeline completo una vez y devuelve sus tiempos.

    Replica lo que hace :func:`kota.cli.renderizar_carpeta` pero con el
    proveedor falso y sin tocar el proyecto en disco del usuario: sintetiza la
    voz de cada escena, arma el plan, concatena la narración (reusando
    :func:`kota.cli.armar_narracion`, que es la que sabe anclar cada tramo a su
    toma) y finalmente renderiza.
    """
    carpeta_de_estado = carpeta / ".kota"
    carpeta_de_audio = carpeta_de_estado / "voz"
    carpeta_de_audio.mkdir(parents=True, exist_ok=True)

    proveedor = ProveedorDeVozFalso()
    duraciones: list[float] = []
    palabras_por_escena = []
    audios: list[Path] = []
    for escena in escenas:
        destino = carpeta_de_audio / f"escena_{escena.numero:03d}.wav"
        resultado = proveedor.sintetizar(escena.texto, destino)
        palabras = resultado.palabras
        if palabras is None:
            palabras = repartir_palabras_por_silabas(escena.texto, 0.0, resultado.duracion)
        duraciones.append(resultado.duracion)
        palabras_por_escena.append(palabras)
        audios.append(resultado.ruta)

    plan = construir_plan_de_render(
        escenas,
        duraciones,
        palabras_por_escena,
        imagenes=imagenes,
        fps=fps,
    )
    narracion = armar_narracion(plan, audios, carpeta_de_estado)

    cronometro = Cronometro()
    original = render.renderizar_toma
    render.renderizar_toma = cronometro.envolver(original)  # type: ignore[assignment]
    inicio = time.perf_counter()
    try:
        render.renderizar(
            plan,
            carpeta_de_estado / "trabajo",
            carpeta / "salida" / "video.mp4",
            narracion=narracion,
            ancho=ancho,
            alto=alto,
            max_workers=max_workers,
            hilos_de_encoder=hilos_de_encoder,
        )
    finally:
        total = time.perf_counter() - inicio
        render.renderizar_toma = original  # type: ignore[assignment]

    return Medicion(
        workers=max_workers or 1,
        hilos_de_encoder=hilos_de_encoder,
        total=total,
        fase_de_tomas=cronometro.wall_clock,
        promedio_por_toma=cronometro.promedio_por_toma,
        tomas=cronometro.llamadas,
        duracion_del_video=plan.duracion_total,
    )


def informar(medicion: Medicion, *, ancho: int, alto: int, fps: int) -> None:
    """Imprime una medición de forma legible."""
    print("")
    print(f"  workers ................. {medicion.workers}")
    print(f"  hilos por proceso ........ {medicion.hilos_de_encoder or 'auto'}")
    print(f"  tomas renderizadas ...... {medicion.tomas}")
    print(
        f"  video resultante ........ {medicion.duracion_del_video:.2f} s "
        f"({ancho}x{alto} @ {fps} fps)"
    )
    print(f"  wall-clock total ........ {medicion.total:.2f} s")
    print(f"  wall-clock fase tomas ... {medicion.fase_de_tomas:.2f} s")
    print(f"  promedio por toma ....... {medicion.promedio_por_toma:.2f} s")


def main() -> None:
    analizador = argparse.ArgumentParser(description="Mide el render de Kota.")
    analizador.add_argument("--escenas", type=int, default=ESCENAS_POR_DEFECTO)
    analizador.add_argument("--ancho", type=int, default=ANCHO_POR_DEFECTO)
    analizador.add_argument("--alto", type=int, default=ALTO_POR_DEFECTO)
    analizador.add_argument("--fps", type=int, default=FPS_POR_DEFECTO)
    analizador.add_argument(
        "--workers", type=int, default=None, help="Tomas en paralelo (default: secuencial)."
    )
    analizador.add_argument(
        "--hilos-por-proceso",
        type=int,
        default=None,
        dest="hilos_por_proceso",
        help="-threads de FFmpeg por toma (default: automático).",
    )
    argumentos = analizador.parse_args()

    print(f"Máquina: os.cpu_count() = {os.cpu_count()}")
    print(f"Proyecto sintético: {argumentos.escenas} escena(s).")

    carpeta = Path(tempfile.mkdtemp(prefix="kota_medicion_"))
    try:
        escenas, imagenes = armar_proyecto_sintetico(
            carpeta, argumentos.escenas, ANCHO_DE_IMAGEN, ALTO_DE_IMAGEN
        )
        medicion = medir_una_corrida(
            carpeta,
            escenas,
            imagenes,
            ancho=argumentos.ancho,
            alto=argumentos.alto,
            fps=argumentos.fps,
            max_workers=argumentos.workers,
            hilos_de_encoder=argumentos.hilos_por_proceso,
        )
        informar(medicion, ancho=argumentos.ancho, alto=argumentos.alto, fps=argumentos.fps)
    finally:
        shutil.rmtree(carpeta, ignore_errors=True)


if __name__ == "__main__":
    main()
