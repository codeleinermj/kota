"""Proveedor de voz de prueba: WAV de silencio, sin red ni dependencias externas.

Decisión de diseño (change ``core-voz-enchufable``, D4 en la propuesta)
--------------------------------------------------------------------------------
Este es el proveedor que van a usar **todos** los tests de voz de acá en
adelante, así que su única virtud obligatoria es ser simple y confiable: nada de
red, nada de azar, nada de reloj. El mismo texto siempre produce el mismo
resultado.

Escribe un WAV **real** de silencio (módulo ``wave`` de la stdlib) y no un
archivo vacío ni un ``touch()``, porque lo que viene después va a abrir ese
archivo: FFmpeg para concatenar, un probe para medir duración, un test de
integración para chequear que el audio existe y no está corrupto. Un archivo de
0 bytes convierte todos esos tests futuros en tests que mockean FFmpeg, que es
exactamente la clase de test que no prueba nada. Un WAV de silencio es válido
para cualquier herramienta y cuesta ceros: ~44 KB por segundo.

Es configurable en los **dos** modos de tiempos (``con_tiempos=True/False``)
porque "el proveedor no dio tiempos" es un camino de código real —``edge-tts``
con una versión vieja, o sin eventos ``WordBoundary``, cae ahí— y si el falso
siempre diera tiempos, ese camino nunca se ejercitaría con un proveedor de
verdad.
"""

from __future__ import annotations

import wave
from pathlib import Path

from kota.core.errores import ErrorDeSistema
from kota.core.guion import PALABRAS_POR_SEGUNDO
from kota.core.registro import obtener_logger
from kota.providers.base import ProveedorDeVoz, ResultadoSintesis, validar_texto
from kota.providers.tiempos import duracion_estimada, repartir_palabras_por_silabas

logger = obtener_logger(__name__)

TASA_DE_MUESTREO = 22050
"""Hz del WAV generado. Alcanza para voz y mantiene chicos los archivos de test."""

_CANALES = 1
_BYTES_POR_MUESTRA = 2  # 16 bits, el formato que cualquier herramienta acepta
_SILENCIO = b"\x00"


class ProveedorDeVozFalso(ProveedorDeVoz):
    """Proveedor determinista para tests: silencio de duración proporcional al texto.

    Args:
        con_tiempos: Si ``True`` (default) devuelve ``palabras`` repartidas por
            sílabas; si ``False`` devuelve ``None``, simulando un proveedor que
            no informa tiempos.
        palabras_por_segundo: Ritmo de narración a simular. El default es el
            mismo que usa la heurística de división de escenas.

    Atributos:
        llamadas: Cuántas veces se sintetizó de verdad. Es el *test seam* que
            usan los tests de caché para afirmar "no se volvió a sintetizar" sin
            envolver nada en un mock: más barato y más legible, y este objeto
            existe justamente para tests.
    """

    def __init__(
        self,
        *,
        con_tiempos: bool = True,
        palabras_por_segundo: float = PALABRAS_POR_SEGUNDO,
    ) -> None:
        self.con_tiempos = con_tiempos
        self.palabras_por_segundo = palabras_por_segundo
        self.llamadas = 0

    @property
    def identificador(self) -> str:
        """Incluye el ritmo y el modo de tiempos: los dos cambian el resultado."""
        modo = "con-tiempos" if self.con_tiempos else "sin-tiempos"
        return f"falso:{self.palabras_por_segundo}:{modo}"

    def sintetizar(self, texto: str, destino: Path) -> ResultadoSintesis:
        """Escribe un WAV de silencio en ``destino`` y devuelve su resultado.

        La duración es ``cantidad de palabras / palabras_por_segundo``, así que
        un texto más largo siempre dura más: es la única propiedad del audio que
        los tests de las capas de arriba necesitan que sea realista.
        """
        validar_texto(texto)
        duracion = duracion_estimada(texto, self.palabras_por_segundo)
        self._escribir_silencio(Path(destino), duracion)
        self.llamadas += 1

        palabras = repartir_palabras_por_silabas(texto, 0.0, duracion) if self.con_tiempos else None
        logger.debug("Voz falsa generada en %s (%.3f s).", destino, duracion)
        return ResultadoSintesis(ruta=Path(destino), duracion=duracion, palabras=palabras)

    def _escribir_silencio(self, destino: Path, duracion: float) -> None:
        """Escribe un WAV mono de 16 bits con ``duracion`` segundos de silencio.

        Levanta:
            ErrorDeSistema: con ``codigo="escritura_de_audio_fallida"`` ante
                cualquier ``OSError`` (permisos, disco lleno, ruta inválida).
        """
        marcos = max(1, round(duracion * TASA_DE_MUESTREO))
        try:
            destino.parent.mkdir(parents=True, exist_ok=True)
            with wave.open(str(destino), "wb") as archivo:
                archivo.setnchannels(_CANALES)
                archivo.setsampwidth(_BYTES_POR_MUESTRA)
                archivo.setframerate(TASA_DE_MUESTREO)
                archivo.writeframes(_SILENCIO * (marcos * _CANALES * _BYTES_POR_MUESTRA))
        except OSError as excepcion_original:
            raise ErrorDeSistema(
                "No se pudo escribir el archivo de audio.",
                codigo="escritura_de_audio_fallida",
            ) from excepcion_original
