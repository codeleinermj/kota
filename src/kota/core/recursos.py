"""Detecta cuántas tomas conviene renderizar en paralelo en ESTA máquina.

Por qué existe (change ``recursos-de-la-maquina``)
--------------------------------------------------------------------------------
``kota.core.render.renderizar`` soporta ``max_workers`` desde el change
``medir-y-paralelizar``, pero ningún llamador (``cli.py``, ``api/trabajos.py``)
lo usaba: todo render corría secuencial pese a que el paralelismo ya estaba
medido y andando. El motivo era que no hay un número "óptimo" universal — depende
de la máquina de cada quien — y la alternativa de pedírselo al usuario (otro
campo más en el formulario) no es lo que alguien que clona el repo para
colaborar espera tener que resolver antes de poder rendear.

Este módulo reemplaza esa pregunta por una medición automática, rápida (una
llamada a ``os.cpu_count()`` y a ``psutil``, sin benchmarking real al
arrancar) con dos señales:

CPU: medido con ``scripts/medir_render.py`` en una máquina de 16 núcleos, el
salto grande es de 1 a 4 *workers*; de ahí en adelante la curva se achata (8 y
16 no rinden casi nada más que 4). Por eso :data:`TOPE_POR_DEFECTO` es 4, no
``os.cpu_count()``: no hay razón para arriesgar más procesos de los que ya se
sabe que no aportan.

RAM: medido con el mismo script, un solo proceso de FFmpeg renderizando a
1920×1080 llega a un pico de ~650 MB; 4 en paralelo, a un pico combinado de
~2.5 GB. En una máquina con poca RAM libre, 4 *workers* fijos pueden ahogarla
(swapping, o el proceso que se queda sin memoria) — algo que en una máquina
con mucha RAM libre (como la que se usó para medir) nunca se nota, así que no
alcanza con probarlo en una sola máquina para confiar en el número. De ahí
:data:`GB_POR_TOMA_POR_DEFECTO`: el presupuesto de RAM por *worker* en
paralelo, con margen sobre el pico medido.

Si no se puede leer la RAM disponible (``psutil`` no instalado o la
plataforma no lo soporta), la recomendación cae a mirar solo la CPU: la
señal de RAM es una cota adicional, nunca una condición sin la cual no se
puede decidir nada.
"""

from __future__ import annotations

import os

from kota.core.registro import obtener_logger

logger = obtener_logger(__name__)

GB_POR_TOMA_POR_DEFECTO = 0.8
"""Presupuesto de RAM (GB) por toma en paralelo. Medido: un proceso de FFmpeg
a 1920×1080 llega a un pico de ~650 MB; se redondea para arriba (contenido
más pesado, o un pico más alto que el de la muestra, no deberían dejar a la
máquina sin margen)."""

FRACCION_DE_RAM_A_USAR = 0.7
"""No se presupuesta el 100% de la RAM libre para el render: el resto queda
para el sistema operativo, el navegador si está abierta la web de Kota,
etc."""

TOPE_POR_DEFECTO = 4
"""Tope de `max_workers` aunque CPU y RAM sobren. Medido con
`scripts/medir_render.py`: de 4 *workers* en adelante la ganancia real es
nula en una máquina de 16 núcleos — no hay razón para arriesgar más procesos
de los que ya se sabe que no rinden más."""

VARIABLE_DE_ENTORNO = "KOTA_MAX_WORKERS"
"""Override manual, mismo patrón que `KOTA_DATOS` (`kota.core.rutas`): si
está seteada con un entero >= 1, gana sobre la detección automática —
para la máquina rara donde la heurística se equivoca."""


def _limite_por_cpu(cpus: int, tope: int) -> int:
    """Cuántos *workers* en paralelo conviene según núcleos disponibles.

    Escala conservadora, no `cpus // N`: con pocos núcleos (una máquina
    modesta) no vale la pena competir por ellos; con muchos, el tope ya
    mide 4 (ver el docstring del módulo), así que más núcleos no suman.
    """
    if cpus <= 2:
        return 1
    if cpus <= 4:
        return min(2, tope)
    return tope


def _ram_disponible_bytes() -> int | None:
    """RAM disponible ahora, en bytes, o `None` si no se puede medir.

    `None` (sin `psutil`, o la plataforma no lo soporta) hace que la
    recomendación final se apoye solo en CPU — nunca que falle el render
    por no poder leer un dato que es, en el peor caso, una optimización.
    """
    try:
        import psutil
    except ImportError:
        return None
    try:
        return psutil.virtual_memory().available
    except Exception:  # noqa: BLE001 - cualquier fallo acá cae al límite por CPU
        logger.warning("No se pudo leer la RAM disponible; se decide solo por CPU.")
        return None


def max_workers_recomendados(
    *,
    gb_por_toma: float = GB_POR_TOMA_POR_DEFECTO,
    fraccion_de_ram: float = FRACCION_DE_RAM_A_USAR,
    tope: int = TOPE_POR_DEFECTO,
) -> int:
    """Cuántas tomas renderizar en paralelo en esta máquina, ahora mismo.

    Combina CPU y RAM disponible y devuelve el más chico de los dos límites
    (nunca el que más convenga a uno solo de los dos recursos): de nada
    sirve tener núcleos libres si no hay memoria para sostener esos
    procesos, ni tener RAM de sobra en una máquina de un solo núcleo.

    Args:
        gb_por_toma: Presupuesto de RAM por *worker* (ver
            :data:`GB_POR_TOMA_POR_DEFECTO`).
        fraccion_de_ram: Fracción de la RAM disponible a presupuestar (ver
            :data:`FRACCION_DE_RAM_A_USAR`).
        tope: Máximo de *workers* aunque CPU y RAM sobren (ver
            :data:`TOPE_POR_DEFECTO`).

    Returns:
        Un entero ``>= 1`` siempre (``1`` = secuencial, el comportamiento de
        siempre si CPU o RAM son escasos). Si :data:`VARIABLE_DE_ENTORNO`
        está seteada con un entero válido ``>= 1``, se devuelve tal cual,
        sin medir nada.
    """
    override = os.environ.get(VARIABLE_DE_ENTORNO, "").strip()
    if override:
        try:
            forzado = int(override)
        except ValueError:
            logger.warning(
                "%s=%r no es un entero válido; se ignora y se mide la máquina.",
                VARIABLE_DE_ENTORNO,
                override,
            )
        else:
            return max(1, forzado)

    cpus = os.cpu_count() or 1
    limite_por_cpu = _limite_por_cpu(cpus, tope)

    ram_disponible = _ram_disponible_bytes()
    if ram_disponible is None:
        return limite_por_cpu

    presupuesto = ram_disponible * fraccion_de_ram
    limite_por_ram = max(1, int(presupuesto // (gb_por_toma * 1024**3)))

    recomendado = max(1, min(limite_por_cpu, limite_por_ram))
    if limite_por_ram < limite_por_cpu:
        logger.info(
            "RAM disponible limita el paralelismo del render: %s worker(s) "
            "(CPU permitiría %s).",
            recomendado,
            limite_por_cpu,
        )
    return recomendado
