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

Tandas de :data:`TAMANO_DE_TANDA_DE_IMAGENES` (bug real reportado por el
usuario)
--------------------------------------------------------------------------------
Google Flow (la herramienta que el usuario usa para generar las imágenes)
genera de a 20 por vez. Con más de 20 escenas, la sección de escenas se separa
en "Tanda 1 (escenas 1 a 20)", "Tanda 2 (escenas 21 a 40)", etc. — no cambia
qué prompts hay que escribir ni en qué orden, solo hace visualmente obvio
dónde cortar para ir a generar 20 a la vez sin tener que contar líneas a
mano. Con 20 escenas o menos (el caso de casi todos los tests) hay una sola
tanda y el encabezado sigue siendo ``ESCENAS:``, como antes.

Instrucciones para el paso de generar las imágenes (mismo bug real)
--------------------------------------------------------------------------------
El usuario generaba las imágenes "libremente" (sin seguir el pedido línea por
línea) y después no sabía qué imagen le tocaba a qué escena al subir — la
causa real de un desfase que no era de tiempos, era de que la imagen no era
la que correspondía. El pedido ahora también le pide explícitamente a quien
genere las imágenes que las nombre con el número de escena (no con un nombre
descriptivo) y las junte ya ordenadas en una colección — para que seguir el
pedido al pie de la letra sea el camino más fácil, no uno que hay que
acordarse de tomar.

Escenas de video, repartidas a lo largo de todo el video (pedido del usuario)
--------------------------------------------------------------------------------
Kota mezcla imágenes fijas y clips de video cortos por escena (change
``mezclar-video-e-imagenes``); lo único que faltaba era ayudar a decidir
**cuáles** conviene que sean video. :func:`escenas_de_video` elige, repartidas
parejo de punta a punta del video (nunca todas juntas al principio o al
final), la cantidad que pida el usuario — la cuenta la sigue haciendo una
persona (cuántas quiere, no cuáles: elegir cuáles es mecánico y repetitivo,
justo lo que conviene automatizar). Las escenas elegidas se marcan
``[VIDEO]`` en la lista y el pedido le agrega a la LLM una regla aparte para
esas líneas: describir también el movimiento, no solo la escena. Ninguna
escena se persiste como "es video": la marca vive solo en el texto de este
pedido, generado de nuevo cada vez — así, cambiar de opinión sobre cuántas
querés no es más que pedir el pedido de nuevo con otro número.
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

TAMANO_DE_TANDA_DE_IMAGENES = 20
"""Cuántas imágenes genera Google Flow a la vez (dato de la herramienta que
usa el usuario, no de Kota). El pedido separa las escenas en tandas de este
tamaño; ver el docstring del módulo."""


def _tandas(escenas: Sequence[Escena], tamano: int) -> list[Sequence[Escena]]:
    """Parte ``escenas`` en grupos consecutivos de a lo sumo ``tamano``."""
    return [escenas[i : i + tamano] for i in range(0, len(escenas), tamano)]


def escenas_de_video(escenas: Sequence[Escena], cantidad: int) -> frozenset[int]:
    """Elige, repartidas parejo de punta a punta, ``cantidad`` escenas para marcar
    como video en el pedido (ver el docstring del módulo).

    Reparte por el **centro** de cada uno de ``cantidad`` tramos iguales del
    video (``(i + 0.5) * total / cantidad``), no por sus bordes: así la
    primera escena elegida no cae pegada a la escena 1 ni la última pegada a
    la escena final — quedan repartidas a lo largo de *todo* el tramo, que es
    justo el pedido ("de principio a fin"). Determinístico: mismas escenas y
    mismo ``cantidad`` siempre eligen las mismas posiciones.

    ``cantidad`` se recorta a ``[0, len(escenas)]`` sin levantar excepción —
    pedir más video del que hay escenas, o un número negativo, no es un error
    de la persona que llena un formulario, es un valor a corregir en
    silencio. Con escenas muy pocas y ``cantidad`` grande, dos tramos pueden
    redondear a la misma posición: el resultado tiene como mucho ``cantidad``
    elementos, pero puede tener menos.
    """
    total = len(escenas)
    cantidad = max(0, min(cantidad, total))
    if cantidad == 0:
        return frozenset()
    if cantidad == total:
        # Caso degenerado del reparto por centro de tramo: con `cantidad ==
        # total` cada centro (i + 0.5) cae exactamente en un límite .5, donde
        # el redondeo "al par más cercano" de Python puede repetir un índice
        # y saltear otro. No hay ambigüedad real que resolver acá: "todas"
        # es la única respuesta con sentido.
        return frozenset(escena.numero for escena in escenas)
    indices = {min(round((i + 0.5) * total / cantidad), total - 1) for i in range(cantidad)}
    return frozenset(escenas[indice].numero for indice in indices)


def _texto_de_las_tandas(
    escenas: Sequence[Escena], tamano_de_tanda: int, escenas_de_video: frozenset[int]
) -> str:
    tandas = _tandas(escenas, tamano_de_tanda)
    bloques = []
    for indice, tanda in enumerate(tandas, start=1):
        lineas = "\n".join(
            f"{escena.numero}. [VIDEO] {escena.texto}"
            if escena.numero in escenas_de_video
            else f"{escena.numero}. {escena.texto}"
            for escena in tanda
        )
        if len(tandas) == 1:
            bloques.append(f"ESCENAS:\n{lineas}")
        else:
            desde, hasta = tanda[0].numero, tanda[-1].numero
            bloques.append(f"Tanda {indice} (escenas {desde} a {hasta}):\n{lineas}")
    return "\n\n".join(bloques)


def texto_del_pedido(
    escenas: Sequence[Escena],
    *,
    estilo: str,
    formato: str = FORMATO_POR_DEFECTO,
    nombre: str = "",
    tamano_de_tanda: int = TAMANO_DE_TANDA_DE_IMAGENES,
    cantidad_de_video: int = 0,
    segundos_por_video: float | None = None,
) -> str:
    """Arma el texto del pedido de prompts para pegarlo en un LLM.

    Args:
        escenas: Las escenas del proyecto. Cada una aporta una línea numerada
            con su propio ``numero``, no con su posición en la lista.
        estilo: Fragmento de estilo en inglés que cierra cada prompt. Vacío o
            en blanco usa :data:`ESTILO_POR_DEFECTO`, sin levantar excepción.
        formato: Relación de aspecto pedida.
        nombre: Nombre del video, para nombrar la colección de imágenes.
            Vacío o en blanco usa "mi video", sin levantar excepción — el
            pedido tiene que poder armarse aunque el proyecto todavía no
            tenga un nombre elegido.
        tamano_de_tanda: Cuántas escenas van por tanda (ver
            :data:`TAMANO_DE_TANDA_DE_IMAGENES`).
        cantidad_de_video: Cuántas escenas marcar ``[VIDEO]`` en vez de
            imagen fija, repartidas de punta a punta (ver
            :func:`escenas_de_video`). ``0`` (el default) es "todas imagen",
            el pedido de siempre, sin la sección de reglas de video.
        segundos_por_video: Si no es ``None``, se le suma a la regla de video
            una duración aproximada sugerida. Pensado para pasar
            ``Proyecto.segundos_por_imagen`` tal cual — un video más largo o
            más corto que su propia escena Kota lo acomoda igual (congela el
            último cuadro o recorta, ver :mod:`kota.core.render`), así que
            esto es una sugerencia para la LLM, no una restricción real.

    Returns:
        Solo el texto para el LLM. Con una lista vacía devuelve un pedido de
        cero escenas: el guard de "el proyecto no tiene escenas" es de
        :func:`kota.core.escenas.generar_pedido`, que es quien conoce el
        proyecto.
    """
    estilo_final = (estilo or "").strip() or ESTILO_POR_DEFECTO
    nombre_final = (nombre or "").strip() or "mi video"
    videos = escenas_de_video(escenas, cantidad_de_video)
    texto_de_escenas = _texto_de_las_tandas(escenas, tamano_de_tanda, videos)

    regla_de_video = ""
    if videos:
        duracion = (
            f" de aproximadamente {segundos_por_video:.1f} segundos" if segundos_por_video else ""
        )
        regla_de_video = (
            f'\n- Las líneas marcadas "[VIDEO]" son para un clip de video corto{duracion}, no una '
            "imagen fija: además de describir la escena, indicá qué movimiento debería tener "
            "(de cámara, del personaje o del entorno) acorde a lo que se narra en ese momento. "
            "Las demás líneas siguen siendo para una imagen fija, como siempre."
        )

    generan_video = " Y LOS VIDEOS" if videos else ""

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
- Si son muchas escenas y no alcanzas a terminar, detente y yo te escribiré "continúa".\
{regla_de_video}

{texto_de_escenas}

CUANDO GENERES LAS IMÁGENES{generan_video} (en Google Flow u otra herramienta):
- Generalas de a {tamano_de_tanda}, siguiendo el orden de las tandas de arriba.
- Nombrá cada archivo con el NÚMERO de su escena (no con un nombre descriptivo), sea \
imagen o video: así, al descargarlos, ya se sabe cuál corresponde a cuál escena.
- Guardalos todos juntos en una colección llamada "{nombre_final}".
- Al terminar de generar todo, ordená la colección numéricamente \
(1, 2, 3, ... hasta la última) antes de descargarla.
"""
