"""Operaciones de escenas sobre un ``Proyecto``: dividir, pedir prompts, comparar.

Esta es la **única** capa del change que recibe y devuelve un ``Proyecto``
(D1): :mod:`kota.core.guion`, :mod:`kota.core.imagenes` y
:mod:`kota.core.pedido` son funciones puras que no saben que un proyecto
existe. Ese corte es lo que deja que los tests de la heurística de división
sean ``texto -> lista esperada`` y nada más, sin construir un proyecto con id
válido ni tocar disco.

Y **tampoco escribe a disco**: cada función devuelve un ``Proyecto`` nuevo
(``model_copy(update=...)``, revalidado) y el llamador decide cuándo hacer
``kota.core.proyecto.guardar()``. :mod:`kota.core.proyecto` sigue siendo el
único módulo de todo Kota con permiso de escribir un ``proyecto.json``; si este
módulo guardara por su cuenta, habría dos lugares escribiendo y el orden de las
escrituras dejaría de ser obvio.

División congelada (D8)
--------------------------------------------------------------------------------
Generar el pedido de prompts setea ``pedido_generado_en``. A partir de ahí, el
usuario puede haber bajado 200 imágenes numeradas contra **esa** división, así
que re-dividir de forma que cambie la correspondencia levanta
``ErrorDeUsuario(codigo="division_congelada")`` en vez de renumerar en silencio.
``forzar=True`` aplica igual y resetea ``pedido_generado_en`` a ``None``: dejarlo
seteado mentiría, diría que existe un pedido que matchea estas escenas.

Re-dividir con el **mismo** resultado es un no-op sin error, aunque el proyecto
esté congelado: un botón "Dividir" tocado dos veces no tiene por qué asustar a
nadie.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from kota.core.errores import ErrorDeUsuario
from kota.core.esquema import Escena, Proyecto
from kota.core.guion import dividir_guion
from kota.core.pedido import FORMATO_POR_DEFECTO, texto_del_pedido
from kota.core.registro import obtener_logger

logger = obtener_logger(__name__)


@dataclass(frozen=True)
class CambioDeDivision:
    """Diferencia entre la división guardada y una división nueva.

    Es el detalle que una UI puede pedir para explicar el error de división
    congelada: el ``ErrorDeUsuario`` lleva solo ``mensaje`` y ``codigo``
    (``errores.py`` argumenta explícitamente contra multiplicar subclases), así
    que el diff completo se consigue llamando a :func:`comparar_division`, que
    es pura y no tiene efectos.
    """

    escenas_antes: int
    escenas_despues: int
    numeros_con_texto_distinto: list[int]
    rompe_correspondencia: bool


def comparar_division(
    escenas_guardadas: list[Escena], escenas_nuevas: list[Escena]
) -> CambioDeDivision:
    """Compara dos divisiones. Pura: no modifica nada ni mira el reloj.

    ``rompe_correspondencia`` es ``True`` si cambia la cantidad de escenas o el
    texto de alguna escena ya numerada. Eso es exactamente lo que invalida las
    imágenes que el usuario ya bajó: el número 47 dejaría de señalar el mismo
    trozo de narración.
    """
    numeros_con_texto_distinto = [
        guardada.numero
        for guardada, nueva in zip(escenas_guardadas, escenas_nuevas, strict=False)
        if guardada.texto != nueva.texto
    ]
    cambia_la_cantidad = len(escenas_guardadas) != len(escenas_nuevas)
    return CambioDeDivision(
        escenas_antes=len(escenas_guardadas),
        escenas_despues=len(escenas_nuevas),
        numeros_con_texto_distinto=numeros_con_texto_distinto,
        rompe_correspondencia=cambia_la_cantidad or bool(numeros_con_texto_distinto),
    )


def _con_cambios(proyecto: Proyecto, **cambios: Any) -> Proyecto:
    """Copia ``proyecto`` con ``cambios`` aplicados, revalidando el resultado.

    ``model_copy(update=...)`` no vuelve a correr los validadores de Pydantic,
    así que la copia se revalida: un ``segundos_por_imagen`` fuera de rango
    tiene que fallar acá y no más tarde, cuando el proyecto se vuelva a cargar
    del disco.
    """
    copia = proyecto.model_copy(update=cambios)
    return Proyecto.model_validate(copia.model_dump())


def aplicar_division(
    proyecto: Proyecto,
    texto: str,
    *,
    segundos_por_imagen: float | None = None,
    forzar: bool = False,
) -> Proyecto:
    """Divide ``texto`` en escenas y devuelve el proyecto actualizado.

    Guarda en el proyecto nuevo el ``guion`` crudo, las ``escenas`` resultantes
    y el ``segundos_por_imagen`` usado (lo que hace comparables dos divisiones).

    Args:
        proyecto: El proyecto a actualizar. **No** se modifica.
        texto: El guion crudo.
        segundos_por_imagen: Ritmo a usar. ``None`` reutiliza el que ya tiene
            el proyecto.
        forzar: Aplicar la división aunque rompa la correspondencia de un
            pedido ya generado. Resetea ``pedido_generado_en`` y loguea un
            ``warning``.

    Returns:
        Un ``Proyecto`` nuevo. No se escribe nada en disco: el llamador decide
        cuándo guardar.

    Levanta:
        ErrorDeUsuario: con ``codigo="division_congelada"`` si ya se generó el
            pedido de prompts y la división nueva cambiaría la cantidad de
            escenas o el texto de alguna, y ``forzar`` es ``False``. El
            proyecto queda intacto.
    """
    segundos = proyecto.segundos_por_imagen if segundos_por_imagen is None else segundos_por_imagen
    escenas_nuevas = dividir_guion(texto, segundos_por_imagen=segundos)
    cambio = comparar_division(proyecto.escenas, escenas_nuevas)

    pedido_generado_en = proyecto.pedido_generado_en
    if pedido_generado_en is not None and cambio.rompe_correspondencia:
        if not forzar:
            raise ErrorDeUsuario(
                "Ya pediste los prompts para esta división y volver a dividir el guion la "
                f"cambiaría: pasaría de {cambio.escenas_antes} a {cambio.escenas_despues} "
                "escenas, así que las imágenes que ya bajaste dejarían de corresponder. "
                "Confirmá de nuevo si querés dividir igual.",
                codigo="division_congelada",
            )
        logger.warning(
            "Se fuerza una división nueva sobre un pedido ya generado: de %s a %s escenas. "
            "Las imágenes ya descargadas pueden no corresponder; hay que volver a pedir los "
            "prompts.",
            cambio.escenas_antes,
            cambio.escenas_despues,
        )
        pedido_generado_en = None

    return _con_cambios(
        proyecto,
        guion=texto,
        escenas=escenas_nuevas,
        segundos_por_imagen=segundos,
        pedido_generado_en=pedido_generado_en,
    )


def generar_pedido(
    proyecto: Proyecto,
    *,
    estilo: str,
    formato: str = FORMATO_POR_DEFECTO,
    cantidad_de_video: int = 0,
) -> tuple[Proyecto, str]:
    """Arma el pedido de prompts y congela la división.

    Args:
        cantidad_de_video: Ver :func:`kota.core.pedido.texto_del_pedido`.
            ``0`` (el default) es el pedido de siempre, todo imagen.

    Returns:
        El proyecto con ``pedido_generado_en`` seteado (UTC) y el texto del
        pedido. Como siempre en este módulo, no se escribe nada en disco.

    Levanta:
        ErrorDeUsuario: con ``codigo="sin_escenas"`` si el proyecto todavía no
            tiene escenas: no hay nada que pedir.
    """
    if not proyecto.escenas:
        raise ErrorDeUsuario(
            "Todavía no hay escenas: dividí el guion antes de pedir los prompts.",
            codigo="sin_escenas",
        )

    texto = texto_del_pedido(
        proyecto.escenas,
        estilo=estilo,
        formato=formato,
        nombre=proyecto.nombre,
        cantidad_de_video=cantidad_de_video,
        segundos_por_video=proyecto.segundos_por_imagen,
    )
    actualizado = _con_cambios(proyecto, pedido_generado_en=datetime.now(UTC))
    logger.info(
        "Pedido de prompts generado para %s escena(s) del proyecto %s.",
        len(proyecto.escenas),
        proyecto.id,
    )
    return actualizado, texto
