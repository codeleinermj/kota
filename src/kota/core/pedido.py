"""Texto del pedido de prompts de imagen para un LLM. Función pura.

Por qué el estilo entra como ``str`` y no desde un catálogo (D9)
--------------------------------------------------------------------------------
El ``pedido_para_ia`` del boceto hacía ``ESTILOS.get(estilo_id)`` adentro: para
generar un pedido había que pasar por un ``dict`` hardcodeado de 6 entradas, y
un estilo nuevo significaba editar el módulo que arma el texto. Acá el estilo es
un ``str`` libre —el fragmento en inglés que se pega al final de cada prompt—
así que el catálogo de presets (change ``estilos-como-presets``) puede definir
los estilos que quiera, incluso leyéndolos de archivos declarativos, sin volver
a tocar este módulo.

Numeración: cada línea de la sección ``ESCENAS:`` se numera con
``escena.numero``, **sin ceros a la izquierda** (``1.``, ``2.``, …, ``147.``).
Ese es el mismo número que
:func:`kota.core.imagenes.numero_de_escena_en_nombre` busca después en el nombre
del archivo, y el emparejamiento ignora el padding (``int("047") == 47``), así
que el usuario puede guardar ``47.png`` o ``047.png`` indistintamente. Sin
padding porque es lo que un LLM reproduce de forma fiable cuando se le piden 200
líneas numeradas; pedirle ``047.`` invita a que se lo invente distinto a mitad
de camino.

Qué **no** está acá: la instrucción al humano ("guardá cada imagen con el número
de su escena en el nombre") es texto de UI y vive en la capa que muestre el
pedido. Y el guard de "este proyecto no tiene escenas" vive en
:mod:`kota.core.escenas`, que es la capa que conoce el ``Proyecto``.
"""

from __future__ import annotations

from collections.abc import Sequence

from kota.core.esquema import Escena

ESTILO_POR_DEFECTO = "simple clean illustration"
"""Fragmento de estilo que se usa si no se pasa ninguno (el fallback del modo
``libre`` del boceto). Es el único texto de estilo que este módulo contiene: el
resto llega por parámetro."""

FORMATO_POR_DEFECTO = "16:9"
"""Relación de aspecto que se le pide al generador de imágenes."""


def texto_del_pedido(
    escenas: Sequence[Escena], *, estilo: str, formato: str = FORMATO_POR_DEFECTO
) -> str:
    """Arma el texto del pedido de prompts para pegarlo en un LLM.

    Args:
        escenas: Las escenas del proyecto. Cada una aporta una línea numerada
            con su propio ``numero``, no con su posición en la lista.
        estilo: Fragmento de estilo en inglés que cierra cada prompt. Vacío o
            en blanco usa :data:`ESTILO_POR_DEFECTO`, sin levantar excepción.
        formato: Relación de aspecto pedida.

    Returns:
        Solo el texto para el LLM. Con una lista vacía devuelve un pedido de
        cero escenas: el guard de "el proyecto no tiene escenas" es de
        :func:`kota.core.escenas.generar_pedido`, que es quien conoce el
        proyecto.
    """
    estilo_final = (estilo or "").strip() or ESTILO_POR_DEFECTO
    lineas = "\n".join(f"{escena.numero}. {escena.texto}" for escena in escenas)

    return f"""Necesito un prompt de imagen para cada escena de mi video de YouTube.

REGLAS:
- Escribe exactamente {len(escenas)} prompts, uno por escena y en el mismo orden.
- Una línea por prompt, empezando con el número de escena. Ejemplo: "1. ..."
- Usa EXACTAMENTE los números de escena de la lista: no los renumeres, no los \
cambies y no omitas ninguno.
- Los prompts van en INGLÉS. Si en la imagen aparecen carteles o palabras, que sean \
cortas y en ESPAÑOL.
- Cada prompt muestra de forma concreta lo que dice su escena (objetos, acciones, lugares).
- Mantén el MISMO personaje y el MISMO estilo en todas las imágenes.
- Termina cada prompt con este estilo: "{estilo_final}, {formato}"
- No escribas nada más que la lista de prompts.
- Si son muchas escenas y no alcanzas a terminar, detente y yo te escribiré "continúa".

ESCENAS:
{lineas}
"""
