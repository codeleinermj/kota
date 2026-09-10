"""Configuración central de logging del núcleo de Kota.

Cada módulo del núcleo obtiene su logger con::

    from kota.core.registro import obtener_logger

    logger = obtener_logger(__name__)

``obtener_logger`` aplica la configuración central (formato, nivel,
handler) una única vez por proceso —la primera vez que se llama, desde
cualquier módulo— y después se comporta como el
``logging.getLogger(__name__)`` estándar. No hay estado por módulo que
mantener a mano ni riesgo de handlers duplicados por reconfigurar dos
veces: llamadas repetidas a :func:`configurar_logging` son no-ops.

Convención de niveles (para todo el núcleo, no solo logging.py)
-----------------------------------------------------------------
- ``DEBUG``: detalle técnico completo, incluido el comando externo exacto
  que se va a ejecutar. El ejecutor de FFmpeg (todavía no implementado)
  va a loguear acá la línea de comando completa antes de correrla, por
  ejemplo ``logger.debug("Comando ffmpeg: %s", comando)`` — la interfaz
  ya está lista para eso, no hace falta ninguna API adicional.
- ``INFO``: progreso normal (arrancó/terminó una etapa del pipeline).
- ``WARNING``: algo recuperable o degradado, pero la operación continúa.
- ``ERROR``: una operación falló. Es el nivel que se usa junto con las
  excepciones de :mod:`kota.core.errores` — se loguea el error (con
  ``exc_info=True`` si conviene ver el traceback) y opcionalmente se
  relanza como :class:`~kota.core.errores.ErrorDeUsuario` o
  :class:`~kota.core.errores.ErrorDeSistema` según corresponda.

Nada de ``print()``: todo mensaje de diagnóstico del núcleo pasa por un
logger obtenido acá.
"""

from __future__ import annotations

import logging

_FORMATO = "%(asctime)s %(levelname)-8s %(name)s: %(message)s"
_FORMATO_FECHA = "%Y-%m-%d %H:%M:%S"

_configurado = False


def configurar_logging(nivel: int = logging.INFO) -> None:
    """Aplica la configuración central de logging (formato + nivel).

    Idempotente: solo la primera llamada tiene efecto en todo el proceso;
    las siguientes son no-ops, incluso con un ``nivel`` distinto. Esto
    evita handlers duplicados (y líneas de log repetidas) si varios
    módulos importan y llaman a esta función, o si `obtener_logger` la
    dispara implícitamente antes de que el punto de entrada de la
    aplicación (CLI, servidor web) la llame explícitamente.
    """
    global _configurado
    if _configurado:
        return
    logging.basicConfig(level=nivel, format=_FORMATO, datefmt=_FORMATO_FECHA)
    _configurado = True


def obtener_logger(nombre: str) -> logging.Logger:
    """Devuelve el logger para ``nombre`` (típicamente ``__name__``).

    Aplica :func:`configurar_logging` con el nivel por defecto si todavía
    no se configuró nada en el proceso, así cualquier módulo del núcleo
    puede llamar a esta función sin depender de un orden de imports ni de
    que el punto de entrada haya configurado el logging antes.
    """
    if not _configurado:
        configurar_logging()
    return logging.getLogger(nombre)
