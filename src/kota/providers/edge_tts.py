"""Proveedor de voz real: voces neuronales de Microsoft vía ``edge-tts`` (gratis).

Decisión de diseño (change ``core-voz-enchufable``, D5/D6/D10 en la propuesta)
--------------------------------------------------------------------------------
``edge-tts`` es una dependencia **opcional** (extra ``voz-edge``): Kota tiene que
poder instalarse y correr sin voz, y mañana el usuario puede querer otro
proveedor. El import es **perezoso** (dentro de la función, no arriba del
módulo), así que ``import kota.providers.edge_tts`` funciona con la librería
ausente y la falta se convierte en un ``ErrorDeUsuario`` accionable recién cuando
alguien intenta sintetizar.

El constructor acepta ``modulo=`` para inyectar un doble: **ningún test de la
suite le pega a la red**. Y la librería no está en el extra ``dev`` justamente
para que no pueda: si no está instalada en el entorno de tests, es imposible que
un test haga una llamada real por accidente.

Gotcha de naming: este módulo se llama ``edge_tts.py`` y adentro hace
``import edge_tts``. No se sombrea a sí mismo — en Python 3 los imports son
absolutos, y este módulo vive en ``sys.modules`` como
``kota.providers.edge_tts``—, pero es lo bastante raro para merecer el
comentario.

Gotcha de ``asyncio``: la librería es async y :meth:`ProveedorDeVozEdge.sintetizar`
es sync, así que usa ``asyncio.run``, que **falla si ya hay un event loop
corriendo en el hilo**. Desde código async hay que llamarlo con
``asyncio.to_thread(proveedor.sintetizar, ...)``.

Duración sin FFmpeg (D10): se toma del ``fin`` de la última palabra de
``WordBoundary``, o se estima por cantidad de palabras si no hubo eventos. Medir
el MP3 de verdad necesita FFmpeg, que llega con ``render-ffmpeg``; la
aproximación se queda corta por el silencio de cola (décimas) y alcanza para
ordenar bloques y posicionar subtítulos relativos.
"""

from __future__ import annotations

import asyncio
import re
from pathlib import Path
from types import ModuleType
from typing import Any

from kota.core.errores import ErrorDeSistema, ErrorDeUsuario, KotaError
from kota.core.registro import obtener_logger
from kota.providers.base import (
    PalabraConTiempo,
    ProveedorDeVoz,
    ResultadoSintesis,
    validar_texto,
)
from kota.providers.tiempos import DURACION_MINIMA, duracion_estimada

logger = obtener_logger(__name__)

VOZ_POR_DEFECTO = "es-AR-TomasNeural"
"""Voz usada si no se pide otra. El catálogo de voces es un tema de UI, no de acá."""

NOMBRE_DEL_PROVEEDOR = "edge-tts"
BOUNDARY_DE_PALABRA = "WordBoundary"
"""Valor que hay que pasarle a ``Communicate`` para recibir tiempos por palabra."""

UNIDADES_POR_SEGUNDO = 1e7
"""``edge-tts`` informa ``offset`` y ``duration`` en unidades de 100 ns."""

TAMANO_MINIMO_DE_AUDIO = 1000
"""Bytes. Menos que esto es un "audio" que existe y dura 0 segundos (del boceto)."""

VENTANA_DE_BUSQUEDA_DE_TOKEN = 4
"""Cuántos tokens del texto original se miran para recuperar una palabra plana."""

_NO_ALFANUMERICO = re.compile(r"[^\w]")
_DECIMALES = 3


def formato_de_velocidad(porcentaje: int | float | None) -> str:
    """Formatea la velocidad como la espera ``edge-tts``: ``"+0%"``, ``"-10%"``.

    Se porta de ``_velocidad`` del boceto. El signo explícito es obligatorio
    para la librería: ``"10%"`` no es un ``rate`` válido.
    """
    return f"{int(porcentaje or 0):+d}%"


def _normalizar(texto: str) -> str:
    """Deja solo caracteres de palabra, en minúscula (para comparar tokens)."""
    return _NO_ALFANUMERICO.sub("", texto.lower())


def restaurar_puntuacion(palabras: list[PalabraConTiempo], texto: str) -> list[PalabraConTiempo]:
    """Devuelve las palabras con la puntuación y las mayúsculas del texto original.

    ``edge-tts`` informa las palabras "planas": en minúscula y sin puntuación. Un
    subtítulo que dice ``hola mundo cruel`` en vez de ``Hola, mundo cruel.`` se
    nota en el primer segundo de video.

    El algoritmo se porta tal cual de ``_restaurar_puntuacion`` del boceto, sin
    cambiarle el comportamiento (está congelado en
    ``tests/caracterizacion_boceto/test_voz.py``): para cada palabra se busca,
    dentro de una ventana de :data:`VENTANA_DE_BUSQUEDA_DE_TOKEN` tokens del
    texto original, el primero que la **contenga** normalizada; si lo encuentra,
    la palabra adopta ese token completo y el puntero avanza; si no, se conserva
    tal cual vino, con sus tiempos intactos.

    Se compara con ``in`` y no con ``==`` porque es lo que tolera que el servicio
    devuelva ``"dos"`` donde el texto dice ``"dos,"``, o que corte
    ``"veintitrés"`` en dos eventos. Con ``==`` el fallback se dispararía seguido
    y los subtítulos perderían puntuación justo en los casos donde el servicio se
    portó raro.

    Gotcha (el guard de palabra vacía): ``_normalizar("...")`` es ``""`` y
    ``"" in cualquier_cosa`` es ``True``. Sin el chequeo de que la palabra
    normalizada no sea vacía, una palabra así matchearía el primer token de la
    ventana, le robaría el texto y dejaría **corrido el puntero para todas las
    palabras siguientes** — un desfase global a partir de un evento raro. Es de
    los guards que se "limpian" en una refactorización distraída.

    La ventana de 4 es una apuesta del boceto: si el servicio se come 5 tokens
    seguidos, el resto del bloque queda desalineado. No se cambia acá (sería
    cambiar comportamiento sin evidencia) y el caso está cubierto por el
    fallback, que nunca rompe ni pierde tiempos.
    """
    tokens = texto.split()
    siguiente_token = 0
    salida: list[PalabraConTiempo] = []

    for palabra in palabras:
        normalizada = _normalizar(palabra.texto)
        limite = min(siguiente_token + VENTANA_DE_BUSQUEDA_DE_TOKEN, len(tokens))
        for indice in range(siguiente_token, limite):
            if normalizada and normalizada in _normalizar(tokens[indice]):
                salida.append(palabra.model_copy(update={"texto": tokens[indice]}))
                siguiente_token = indice + 1
                break
        else:
            salida.append(palabra)
    return salida


def _importar_edge_tts() -> ModuleType:
    """Importa la librería ``edge-tts``, o explica cómo instalarla.

    El import es absoluto (Python 3), así que trae el paquete de PyPI y no este
    módulo homónimo.

    Levanta:
        ErrorDeUsuario: con ``codigo="edge_tts_no_instalado"`` si falta. Es un
            ``ErrorDeUsuario`` y no un ``ErrorDeSistema`` porque hay una acción
            concreta que esta persona puede ejecutar: instalar el extra.
    """
    try:
        import edge_tts
    except ImportError as excepcion_original:
        raise ErrorDeUsuario(
            "La voz gratuita necesita el paquete «edge-tts», que no está instalado. "
            "Si usás Iniciar.bat, cerrá esta ventana y volvé a abrirlo (ya debería "
            "instalarse solo). Si corrés Kota a mano, instalalo con: "
            "uv sync --extra voz-edge",
            codigo="edge_tts_no_instalado",
        ) from excepcion_original
    return edge_tts


class ProveedorDeVozEdge(ProveedorDeVoz):
    """Voz neuronal de Microsoft vía ``edge-tts``. Devuelve MP3 con tiempos por palabra.

    Args:
        voz: Id de voz de la librería (``"es-AR-TomasNeural"``). Es un ``str``
            libre: el catálogo de voces con sus nombres lindos es de la capa de
            UI, no del proveedor.
        velocidad: Porcentaje de variación de velocidad (``0``, ``-10``, ``+20``).
        modulo: Módulo ``edge_tts`` a usar. ``None`` (default) lo importa
            perezosamente. Inyectarlo es el seam que permite testear el armado
            de la llamada sin red.
    """

    def __init__(
        self,
        *,
        voz: str = VOZ_POR_DEFECTO,
        velocidad: int | float | None = 0,
        modulo: ModuleType | Any | None = None,
    ) -> None:
        self.voz = voz
        self.velocidad = formato_de_velocidad(velocidad)
        self._modulo = modulo

    @property
    def identificador(self) -> str:
        """Nombre del proveedor + voz + velocidad: todo lo que cambia el audio."""
        return f"{NOMBRE_DEL_PROVEEDOR}:{self.voz}:{self.velocidad}"

    @property
    def extension_de_audio(self) -> str:
        """``edge-tts`` devuelve MP3; convertir a WAV necesita FFmpeg (D10)."""
        return ".mp3"

    def sintetizar(self, texto: str, destino: Path) -> ResultadoSintesis:
        """Sintetiza ``texto`` con ``edge-tts`` y escribe el MP3 en ``destino``.

        Gotcha: usa ``asyncio.run``, que falla si ya hay un event loop corriendo
        en este hilo. Desde código async, llamalo con
        ``asyncio.to_thread(proveedor.sintetizar, texto, destino)``.

        Levanta:
            ErrorDeUsuario: ``texto_de_voz_vacio`` si el bloque está en blanco;
                ``edge_tts_no_instalado`` si falta la librería.
            ErrorDeSistema: ``voz_no_disponible`` ante cualquier fallo de red o
                de la librería (con la causa en ``__cause__``), o
                ``voz_sin_audio`` si el servicio devolvió un audio vacío.
        """
        validar_texto(texto)
        modulo = self._modulo if self._modulo is not None else _importar_edge_tts()
        destino = Path(destino)
        destino.parent.mkdir(parents=True, exist_ok=True)

        try:
            palabras = asyncio.run(self._sintetizar(modulo, texto, destino))
        except KotaError:
            # Un error ya tipado (por ejemplo `voz_sin_audio`) sale tal cual: si
            # lo envolviéramos en `voz_no_disponible` perderíamos la precisión
            # del `codigo`, que es todo el punto de tenerlo.
            raise
        except Exception as excepcion_original:
            raise ErrorDeSistema(
                "No se pudo generar la voz. Revisá tu conexión a internet.",
                codigo="voz_no_disponible",
            ) from excepcion_original

        if destino.stat().st_size < TAMANO_MINIMO_DE_AUDIO:
            raise ErrorDeSistema(
                "El servicio de voz devolvió un audio vacío.",
                codigo="voz_sin_audio",
            )

        if not palabras:
            # Sin eventos `WordBoundary` no hay tiempos: `None` (nunca `[]`) es
            # la señal para que el consumidor use el reparto aproximado.
            logger.warning(
                "El servicio de voz no devolvió tiempos por palabra; se usará una estimación."
            )
            return ResultadoSintesis(
                ruta=destino,
                duracion=duracion_estimada(texto),
                palabras=None,
            )

        con_puntuacion = restaurar_puntuacion(palabras, texto)
        duracion = max(con_puntuacion[-1].fin, DURACION_MINIMA)
        return ResultadoSintesis(ruta=destino, duracion=duracion, palabras=con_puntuacion)

    async def _sintetizar(self, modulo: Any, texto: str, destino: Path) -> list[PalabraConTiempo]:
        """Consume el stream de ``edge-tts``: escribe el audio, junta los tiempos."""
        comunicacion = self._comunicacion(modulo, texto)
        palabras: list[PalabraConTiempo] = []
        with destino.open("wb") as archivo:
            async for trozo in comunicacion.stream():
                tipo = trozo.get("type")
                if tipo == "audio":
                    archivo.write(trozo["data"])
                elif tipo == BOUNDARY_DE_PALABRA:
                    palabras.append(_palabra_de_trozo(trozo))
        return palabras

    def _comunicacion(self, modulo: Any, texto: str) -> Any:
        """Construye el ``Communicate`` pidiendo tiempos por palabra.

        El fallback por ``TypeError`` se porta del boceto: las versiones viejas
        de ``edge-tts`` no aceptan ``boundary``, y ahí se sintetiza igual pero
        sin tiempos (el resultado cae en el camino de ``palabras=None``).
        """
        try:
            return modulo.Communicate(
                texto,
                self.voz,
                rate=self.velocidad,
                boundary=BOUNDARY_DE_PALABRA,
            )
        except TypeError:
            logger.warning(
                "Esta versión de edge-tts no soporta boundary=%s: no habrá tiempos por palabra.",
                BOUNDARY_DE_PALABRA,
            )
            return modulo.Communicate(texto, self.voz, rate=self.velocidad)


def _palabra_de_trozo(trozo: dict) -> PalabraConTiempo:
    """Convierte un evento ``WordBoundary`` (unidades de 100 ns) a segundos."""
    inicio = trozo["offset"] / UNIDADES_POR_SEGUNDO
    fin = inicio + trozo["duration"] / UNIDADES_POR_SEGUNDO
    return PalabraConTiempo(
        texto=trozo["text"],
        inicio=round(inicio, _DECIMALES),
        fin=round(fin, _DECIMALES),
    )
