"""Plan de render: qué toma y qué subtítulo va en cada cuadro del video.

Qué es esta capa (change ``core-plan-de-render``)
--------------------------------------------------------------------------------
Funciones **puras**: no llaman a FFmpeg, no tocan la red, no escriben un byte de
video y no leen el sistema de archivos (las rutas de imagen entran como datos y
salen como datos, sin que nadie las abra). Reciben las escenas ya divididas, las
imágenes ya emparejadas por número y los tiempos de la voz ya sintetizada, y
devuelven el plan exacto: una :class:`PlanDeToma` por escena con sus cuadros, y
una :class:`PlanDeSubtitulo` por grupo corto de palabras.

Quien ejecuta ese plan es el change siguiente, ``core-ejecutor-ffmpeg``. El corte
entre planear y ejecutar es lo que hace que el riesgo #1 del plan —la desincronía
voz↔imagen— sea testeable sin renderizar nada: un test que compara cuadros
esperados corre en milisegundos y no necesita FFmpeg instalado.

El redondeo acumulado, que es el bug que este módulo tiene que *no* tener
--------------------------------------------------------------------------------
Cada toma necesita dos enteros para FFmpeg: el cuadro donde arranca (``f0``) y
cuántos cuadros dura (``cuadros``). La forma ingenua de calcularlos es
``cuadros = round(duracion * fps)`` y después el ``f0`` del siguiente como
``f0_anterior + cuadros_anterior``. Eso **acumula el error de redondeo**: con
duraciones que no caen en un múltiplo exacto de ``1/fps`` (o sea, siempre: las
duraciones vienen de un archivo de audio real), cada escena se corre hasta medio
cuadro, y con 200 escenas el final del video puede quedar varios cuadros
—décimas de segundo— desfasado de la voz.

Acá el acumulador es el **tiempo real en segundos** y nunca los cuadros ya
redondeados::

    inicio_de_esta_toma = suma exacta de (duracion + pausa) de las anteriores
    f0      = round(inicio * fps)
    cuadros = round(fin * fps) - f0

Así el error de cada toma se queda dentro de esa toma (±medio cuadro) en vez de
sumarse con el de las anteriores, y la suma de todos los ``cuadros`` da
exactamente ``round(duracion_total * fps)``. Eso es lo que verifica el test más
importante del change.

Única excepción documentada: una toma nunca puede tener 0 cuadros (FFmpeg no
renderiza un segmento vacío), así que hay un piso de 1 cuadro. Si una escena
durara menos de ``1/fps`` —audio degenerado, no algo que produzca una narración
real— ese piso rompe la identidad de la suma y se avisa con un ``warning``.
Preferimos un cuadro de más y un aviso antes que un comando de FFmpeg que falla.

Escenas sin imagen: ``imagen=None``, nunca la imagen de la escena anterior
--------------------------------------------------------------------------------
Una escena puede no tener imagen: es el escenario **normal** del usuario (baja
200 imágenes a mano de Flow y alguna no se generó), y :mod:`kota.core.imagenes`
ya decidió que eso es una advertencia y no un error.

Había dos opciones: repetir la imagen de la escena anterior, o dejar la toma con
``imagen=None`` y que la capa de ejecución decida. Acá se elige ``None``, por el
mismo argumento con el que :mod:`kota.core.imagenes` se niega a usar el reparto
proporcional del boceto como fallback: un arreglo automático que "parece
prolijo" esconde el problema. Si la escena 47 se renderizara con la imagen 46, el
usuario vería dos escenas seguidas con la misma imagen y leería eso como "el
video quedó desincronizado" —el síntoma apunta al lugar equivocado— en vez de ver
un hueco obvio que le dice "falta la imagen 47". Y la decisión de qué poner en el
hueco (un fondo liso, el color del preset, una placa) es una decisión de
**estilo**, que pertenece al preset (``estilos-como-presets``) y no a la
aritmética de cuadros.

El aviso igual se loguea acá, además del que ya emite el emparejamiento: el plan
se puede construir sin haber pasado por
:func:`~kota.core.imagenes.emparejar_por_numero` (por ejemplo con un dict armado
a mano), y un hueco silencioso no es aceptable.

Transiciones horneadas: el campo está, el efecto no (decisión B del plan)
--------------------------------------------------------------------------------
Unir las tomas con ``concat -c copy`` es lo que hace que el render sea rápido,
pero no permite que dos tomas se superpongan, que es justo lo que una transición
necesita. La salida acordada es **hornear la transición en la toma entrante**:
esa toma recibe también la imagen de la toma anterior y dibuja la transición en
sus primeros cuadros, con lo cual el concat sigue sin recomprimir.

Este change deja **solo el dato**: :attr:`PlanDeToma.imagen_anterior`. El efecto
—cuántos cuadros dura, qué barrido, con qué curva— lo implementa
``core-ejecutor-ffmpeg`` (y lo elige el preset en ``doodle-transiciones``).

El campo es ``Path | None`` y **no** un ``PlanDeToma | None``, aunque la toma
anterior exista entera: una referencia recursiva hace que la toma 200 arrastre
las 199 anteriores anidadas (imposible de loguear, de comparar en un test o de
serializar a JSON), y lo único que la transición necesita es la imagen de la que
sale. Si algún día necesitara más (el movimiento de la toma anterior, por
ejemplo), se agrega ese dato y no el objeto completo.

Semilla: determinismo antes de que exista la aleatoriedad
--------------------------------------------------------------------------------
Los presets de estilo van a tener variación aleatoria (``doodle-movimiento``:
pop con rebote, sacudida, cadencia a dos). Para que el mismo proyecto dé siempre
el mismo video —condición para poder debuggear, y para que una vista previa
corresponda al render final— esa variación tiene que salir de un
``random.Random(semilla)`` explícito y nunca del ``random`` global del módulo.

Hasta ``estilos-como-presets`` no había ninguna aleatoriedad todavía, así que
:func:`construir_plan_de_render` recibía la semilla y la guardaba en
:attr:`PlanDeRender.semilla` sin usarla en ningún cálculo. Desde
``doodle-movimiento`` sí se usa: :mod:`kota.core.render` arma
``random.Random(plan.semilla + toma.numero_de_escena)`` para la sacudida de
énfasis (un ``Random`` por toma, no uno global reusado, para que agregar o
sacar una toma no corra la secuencia de las demás).

``es_de_enfasis`` (change ``doodle-movimiento``): ¿por qué se calcula acá?
--------------------------------------------------------------------------------
La sacudida en énfasis necesita saber qué tomas vienen de una frase con ``!``
o una cifra. Esa detección se calcula **acá**, en :func:`construir_plan_de_tomas`
(una función de :func:`_es_de_enfasis` sobre ``escena.texto``), y no en
:mod:`kota.core.render` en el momento de renderizar, por el mismo argumento
que separa "planear" de "ejecutar" en todo este módulo: qué cuenta como
énfasis es una decisión sobre el **contenido** del guion (¿debería una palabra
marcada como clave contar también? ¿y una cifra con coma decimal?), no una
decisión sobre FFmpeg. Dejar a ``render.py`` sin ese conocimiento significa
que evolucionar la heurística de énfasis nunca toca el ejecutor.

Por qué este módulo no conoce a los proveedores de voz
--------------------------------------------------------------------------------
Todo el núcleo tiene prohibido importar la capa de proveedores (la flecha va
siempre en la otra dirección, y hay un test que lo verifica archivo por archivo).
Así que el plan **no** recibe resultados de síntesis: recibe las duraciones ya
extraídas y, por escena, sus palabras con tiempos. Las palabras se describen con
el ``Protocol`` :class:`PalabraHablada` —cualquier objeto con ``texto``,
``inicio`` y ``fin``—, que es exactamente la forma que tienen las palabras que
devuelve un proveedor de voz, sin que este módulo tenga que importarlas.

Consecuencia concreta: cuando un proveedor **no** da tiempos por palabra, el
reparto aproximado por sílabas vive en la capa de proveedores, así que lo
resuelve el llamador y le pasa acá el resultado. Una escena sin palabras (lista
vacía) simplemente no genera subtítulos: no es un error.

Por qué ``dataclass`` y no Pydantic
--------------------------------------------------------------------------------
Mismo criterio que separa :class:`~kota.core.esquema.Escena` de
:class:`~kota.core.escenas.CambioDeDivision`: Pydantic se usa para lo que
**cruza un borde** (el JSON del disco, la respuesta de un servicio externo), y el
plan de render es 100% derivado de datos ya validados —las escenas por el modelo
``Proyecto``, las duraciones y los tiempos por palabra por los modelos del
contrato de voz—. Validar de nuevo acá sería pagar dos veces por la misma
garantía. Lo que sí se valida son los parámetros de render que *nadie más* mira
(``fps``, ``pausa``, cantidades alineadas), y eso se hace con errores tipados.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

from kota.core.errores import ErrorDeSistema
from kota.core.esquema import Escena
from kota.core.registro import obtener_logger

logger = obtener_logger(__name__)

FPS_POR_DEFECTO = 30
"""Cuadros por segundo del video. Fijo por ahora: el boceto rinde a 30 y no hay
evidencia de que haga falta otro valor. Es parámetro de las funciones (y no una
constante leída desde adentro) para que un preset pueda cambiarlo sin tocar este
módulo."""

PAUSA_ENTRE_ESCENAS_POR_DEFECTO = 0.2
"""Silencio (segundos) que se agrega después del audio de cada escena, salvo la
última. Sin él, la narración suena pegada: la frase siguiente arranca en el mismo
cuadro en que terminó la anterior. Subirlo alarga el video y da más aire."""

MAXIMO_PALABRAS_POR_SUBTITULO = 3
"""Palabras por grupo de subtítulo. Tres es lo que entra cómodo en una línea
grande y centrada, el estilo de los videos de referencia. Se refina en
``estilos-como-presets``, donde pasa a ser un parámetro del preset."""

SALTO_QUE_CORTA_SUBTITULO = 0.35
"""Silencio (segundos) entre dos palabras que cierra el grupo antes de llegar al
máximo de palabras.

Por qué 0,35 s: una narración deja entre palabras de la misma frase unas pocas
centésimas, y después de un punto o una coma fuerte deja del orden de medio
segundo. Un umbral en el medio parte el subtítulo donde la voz ya hizo silencio,
que es donde el ojo espera el corte; más bajo parte dentro de la frase y más alto
deja un grupo colgado sobre el silencio.

Los límites de escena **no** dependen de este umbral:
:func:`construir_plan_de_render` agrupa escena por escena, así que un grupo nunca
puede cruzar de una imagen a la siguiente por más chica que sea la pausa
configurada."""

SEMILLA_POR_DEFECTO = 0
"""Semilla determinística por defecto (ver el docstring del módulo)."""

_PATRON_DE_ENFASIS = re.compile(r"[!¡]|\d")
"""Heurística de énfasis (change ``doodle-movimiento``, ver el docstring del
módulo): ``!``/``¡`` (una exclamación) o una cifra. Deliberadamente simple —
sin mirar palabras marcadas como clave todavía, que ``PLAN.md`` deja como
"si lo dejaste preparado" y no como requisito de este change."""


def _es_de_enfasis(texto: str) -> bool:
    """``True`` si ``texto`` tiene una exclamación o una cifra (ver :data:`_PATRON_DE_ENFASIS`)."""
    return _PATRON_DE_ENFASIS.search(texto) is not None


def _indice_de_palabra_clave(palabras: Sequence[PalabraHablada]) -> int | None:
    """Índice, dentro del grupo, de la palabra "clave" (change ``doodle-textura-y-subtitulos``).

    Criterio elegido — **decisión mía, a revisar**: la palabra con mayor
    duración hablada (``fin - inicio``), con empate a favor de la que
    aparece primero (``max`` con ``key`` en Python ya se queda con la
    primera cuando hay un empate, no hace falta desempatar a mano). Es
    simple, no depende del idioma ni de mayúsculas/longitud en caracteres, y
    tiene una correlación real con "la palabra que importa": en una
    narración hablada, la palabra que el locutor enfatiza —la que suele ser
    la clave de la frase— casi siempre se sostiene más tiempo que las
    palabras de función alrededor.

    Deliberadamente **no** se porta la heurística del boceto (mayúsculas,
    longitud en letras, etc.): ``PLAN.md`` deja explícito que tenía huecos
    (fallaba con texto que no venía en mayúsculas, por ejemplo) y no pide
    reproducirla, solo "un criterio simple, documentado acá".

    Devuelve ``None`` con una lista vacía (no debería pasar: quien llama
    siempre tiene al menos una palabra en el grupo al cerrarlo) en vez de
    levantar, para que un grupo degenerado no tire abajo todo el plan por un
    dato que es puramente cosmético.
    """
    if not palabras:
        return None
    duraciones = [palabra.fin - palabra.inicio for palabra in palabras]
    return max(range(len(palabras)), key=lambda indice: duraciones[indice])


class PalabraHablada(Protocol):
    """Una palabra con su ventana de tiempo: ``texto``, ``inicio`` y ``fin``.

    Es un ``Protocol`` (tipado estructural) y no una clase concreta para que el
    núcleo no tenga que importar la capa de proveedores de voz: las palabras que
    devuelve un proveedor ya tienen esta forma y encajan solas.

    Los tiempos que entran a :func:`construir_plan_de_subtitulos` son **relativos
    al bloque de audio** de su escena, tal como los da el proveedor;
    :func:`construir_plan_de_render` es quien los corre al tiempo del video.
    """

    @property
    def texto(self) -> str: ...

    @property
    def inicio(self) -> float: ...

    @property
    def fin(self) -> float: ...


@dataclass(frozen=True)
class PlanDeToma:
    """Una toma: el segmento de video de una escena, en cuadros exactos.

    Hay exactamente una toma por escena (el boceto podía tener varias imágenes
    por escena; Kota empareja 1:1 por número, así que la toma *es* la escena).

    Atributos:
        numero_de_escena: El número de la escena, que es su identidad en todo
            Kota (el del pedido de prompts y el del nombre del archivo de
            imagen). Se guarda en vez de confiar en la posición en la lista.
        imagen: La imagen a mostrar, o ``None`` si esta escena no tiene imagen
            emparejada. Nunca es la imagen de otra escena (ver el docstring del
            módulo).
        imagen_anterior: La imagen de la toma previa, o ``None`` en la primera
            toma (y cuando la previa no tenía imagen). Es el insumo de la
            transición horneada que va a renderizar ``core-ejecutor-ffmpeg``;
            este change no dibuja ninguna transición.
        cuadro_inicial: ``f0``: el cuadro global donde arranca la toma.
        cuadros: Cuántos cuadros dura. Siempre ``>= 1``.
        inicio: Segundo exacto (sin redondear a cuadro) donde arranca.
        fin: Segundo exacto donde termina, pausa incluida. El ``fin`` de una toma
            es el ``inicio`` de la siguiente: las tomas son contiguas y cubren
            todo el video, sin huecos.
        es_de_enfasis: ``True`` si el texto de la escena tiene una exclamación
            o una cifra (:func:`_es_de_enfasis`, change ``doodle-movimiento``).
            El preset decide si esto dispara la sacudida; acá solo se guarda el
            dato, calculado a partir del guion.
    """

    numero_de_escena: int
    imagen: Path | None
    cuadro_inicial: int
    cuadros: int
    inicio: float
    fin: float
    imagen_anterior: Path | None = None
    es_de_enfasis: bool = False


@dataclass(frozen=True)
class PlanDeSubtitulo:
    """Un grupo corto de palabras con la ventana en la que se muestra.

    Los tiempos son absolutos (segundos desde el inicio del video) y no relativos
    al bloque de audio de su escena: lo que consume esto es un archivo ASS o un
    ``.srt``, y los dos hablan en tiempo de video.

    Atributos:
        indice_palabra_clave: Posición (contando desde 0, partiendo ``texto``
            por espacios) de la palabra "clave" del grupo — la que un preset
            con subtítulos manuscritos resalta en rojo (change
            ``doodle-textura-y-subtitulos``). ``None`` en un grupo vacío (no
            debería pasar, pero es más seguro que asumir índice 0). Es un
            dato calculado acá (ver :func:`_indice_de_palabra_clave`) y no en
            :mod:`kota.core.subtitulos_ass`, mismo criterio que
            :attr:`PlanDeToma.es_de_enfasis`: qué palabra cuenta como "clave"
            es una decisión sobre el **contenido** de lo que dijo la voz, no
            sobre cómo se dibuja. Resaltarla o no (y de qué color) es
            decisión del preset/estilo, no de este módulo.
    """

    texto: str
    inicio: float
    fin: float
    indice_palabra_clave: int | None = None


@dataclass(frozen=True)
class PlanDeRender:
    """El plan completo: qué renderizar, cuánto dura y con qué semilla.

    ``duracion_total`` es el ``fin`` de la última toma, o sea la suma exacta de
    las duraciones de audio más las pausas. Se guarda aparte porque es el número
    con el que el ejecutor recorta la mezcla de audio, y recalcularlo en cada
    llamador invita a que alguien lo calcule distinto.
    """

    tomas: list[PlanDeToma] = field(default_factory=list)
    subtitulos: list[PlanDeSubtitulo] = field(default_factory=list)
    fps: int = FPS_POR_DEFECTO
    pausa: float = PAUSA_ENTRE_ESCENAS_POR_DEFECTO
    duracion_total: float = 0.0
    semilla: int = SEMILLA_POR_DEFECTO

    @property
    def cuadros_totales(self) -> int:
        """Suma de los cuadros de todas las tomas: el largo real del video."""
        return sum(toma.cuadros for toma in self.tomas)


def _exigir_una_por_escena(cantidad_de_escenas: int, cantidad: int, que: str) -> None:
    """Exige un dato por escena (una duración, una lista de palabras).

    Es :class:`~kota.core.errores.ErrorDeSistema` y no ``ErrorDeUsuario``: que
    falten duraciones no es algo que el usuario pueda corregir, es que la capa
    que sintetizó la voz perdió un bloque. Si esto pasara en silencio, las
    escenas de la cola del video quedarían sin toma y el video terminaría antes
    que la narración.
    """
    if cantidad_de_escenas != cantidad:
        raise ErrorDeSistema(
            f"Hay {que} por escena y los números no coinciden: "
            f"{cantidad_de_escenas} escena(s) y {cantidad} {que}.",
            codigo="plan_de_render_inconsistente",
        )


def construir_plan_de_tomas(
    escenas: Sequence[Escena],
    duraciones_de_audio: Sequence[float],
    *,
    imagenes: Mapping[int, Path] | None = None,
    pausa: float = PAUSA_ENTRE_ESCENAS_POR_DEFECTO,
    fps: int = FPS_POR_DEFECTO,
) -> list[PlanDeToma]:
    """Calcula una toma por escena, con cuadros exactos y sin desfase acumulado.

    Args:
        escenas: Las escenas del proyecto, en orden. Se usa ``numero``.
        duraciones_de_audio: La duración (segundos) del audio de cada escena, en
            el mismo orden. Una por escena.
        imagenes: Correspondencia ``numero de escena -> imagen``, típicamente
            :attr:`kota.core.imagenes.Emparejamiento.por_escena`. Las escenas que
            no estén en el mapa quedan con ``imagen=None``.
        pausa: Silencio agregado después de cada escena **menos la última**. La
            última no lleva pausa: sería silencio colgando al final del video.
            Tampoco se agrega entre dos escenas consecutivas que comparten
            ``grupo_de_sintesis`` (change ``narracion-fluida-por-parrafo``):
            esas escenas ya vienen de un único audio continuo, así que no hay
            silencio real que insertar entre ellas.
        fps: Cuadros por segundo.

    Returns:
        Las tomas en orden, contiguas (el ``fin`` de una es el ``inicio`` de la
        siguiente) y cubriendo el video entero. Lista vacía si no hay escenas.

    Levanta:
        ErrorDeSistema: con ``codigo="plan_de_render_inconsistente"`` si no hay
            exactamente una duración por escena; con
            ``codigo="parametro_de_render_invalido"`` si ``fps`` no es positivo,
            si ``pausa`` es negativa o si alguna duración no es positiva.
    """
    _exigir_una_por_escena(len(escenas), len(duraciones_de_audio), "duración(es) de audio")
    if fps <= 0 or pausa < 0:
        raise ErrorDeSistema(
            "El plan de render necesita fps positivo y pausa no negativa.",
            codigo="parametro_de_render_invalido",
        )

    por_numero = imagenes or {}
    ultima = len(escenas) - 1
    tomas: list[PlanDeToma] = []
    inicio = 0.0  # Tiempo real acumulado en segundos: el acumulador NUNCA es en cuadros.
    imagen_anterior: Path | None = None

    for indice, (escena, duracion) in enumerate(zip(escenas, duraciones_de_audio, strict=True)):
        if duracion <= 0:
            raise ErrorDeSistema(
                f"La escena {escena.numero} tiene una duración de audio inválida.",
                codigo="parametro_de_render_invalido",
            )

        mismo_grupo_que_siguiente = (
            indice < ultima
            and escena.grupo_de_sintesis is not None
            and escenas[indice + 1].grupo_de_sintesis == escena.grupo_de_sintesis
        )
        pausa_aplicada = 0.0 if mismo_grupo_que_siguiente else (pausa if indice < ultima else 0.0)
        fin = inicio + duracion + pausa_aplicada
        cuadro_inicial = round(inicio * fps)
        cuadros = round(fin * fps) - cuadro_inicial
        if cuadros < 1:
            logger.warning(
                "La escena %s dura menos de un cuadro (%.4f s a %s fps): se le asigna 1 cuadro, "
                "así que el total queda un cuadro más largo que la narración.",
                escena.numero,
                fin - inicio,
                fps,
            )
            cuadros = 1

        imagen = por_numero.get(escena.numero)
        if imagen is None:
            logger.warning(
                "La escena %s no tiene imagen emparejada: su toma queda sin imagen.",
                escena.numero,
            )

        tomas.append(
            PlanDeToma(
                numero_de_escena=escena.numero,
                imagen=imagen,
                cuadro_inicial=cuadro_inicial,
                cuadros=cuadros,
                inicio=inicio,
                fin=fin,
                imagen_anterior=imagen_anterior,
                es_de_enfasis=_es_de_enfasis(escena.texto),
            )
        )
        imagen_anterior = imagen
        inicio = fin

    return tomas


def construir_plan_de_subtitulos(
    palabras: Sequence[PalabraHablada],
    *,
    max_palabras: int = MAXIMO_PALABRAS_POR_SUBTITULO,
    salto_que_corta: float = SALTO_QUE_CORTA_SUBTITULO,
    desplazamiento: float = 0.0,
) -> list[PlanDeSubtitulo]:
    """Agrupa palabras consecutivas en grupos cortos para quemar como subtítulos.

    Dos reglas, en este orden: se cierra el grupo al llegar a ``max_palabras``, o
    antes si el silencio entre la palabra anterior y la siguiente alcanza
    ``salto_que_corta`` (ver :data:`SALTO_QUE_CORTA_SUBTITULO`). No intenta nada
    más sofisticado —ni medir el ancho del texto, ni mirar los signos— a
    propósito: esa heurística depende del tipo de letra y del formato, que son
    cosas del preset (``estilos-como-presets``) y no de esta capa.

    Args:
        palabras: Palabras con sus tiempos, en orden. Lista vacía devuelve ``[]``.
        max_palabras: Máximo de palabras por grupo.
        salto_que_corta: Silencio, en segundos, que fuerza el corte.
        desplazamiento: Segundos a sumar a cada tiempo. Es el ``inicio`` de la
            toma cuando las palabras vienen relativas a su bloque de audio.

    Returns:
        Los grupos en orden. El texto es el de las palabras unidas por un
        espacio, tal cual vinieron (con su puntuación): pasarlo a mayúsculas o
        resaltar una palabra clave es decisión del estilo.

    Levanta:
        ErrorDeSistema: con ``codigo="parametro_de_render_invalido"`` si
            ``max_palabras`` es menor que 1 (un máximo de 0 no produciría
            subtítulos, solo un resultado vacío imposible de explicar).
    """
    if max_palabras < 1:
        raise ErrorDeSistema(
            "Un subtítulo tiene que poder llevar al menos una palabra.",
            codigo="parametro_de_render_invalido",
        )

    grupos: list[PlanDeSubtitulo] = []
    actual: list[PalabraHablada] = []

    def cerrar() -> None:
        grupos.append(
            PlanDeSubtitulo(
                texto=" ".join(palabra.texto for palabra in actual),
                inicio=actual[0].inicio + desplazamiento,
                fin=actual[-1].fin + desplazamiento,
                indice_palabra_clave=_indice_de_palabra_clave(actual),
            )
        )

    for palabra in palabras:
        if actual and (
            len(actual) >= max_palabras or palabra.inicio - actual[-1].fin >= salto_que_corta
        ):
            cerrar()
            actual = []
        actual.append(palabra)

    if actual:
        cerrar()
    return grupos


def construir_plan_de_render(
    escenas: Sequence[Escena],
    duraciones_de_audio: Sequence[float],
    palabras_por_escena: Sequence[Sequence[PalabraHablada]],
    *,
    imagenes: Mapping[int, Path] | None = None,
    pausa: float = PAUSA_ENTRE_ESCENAS_POR_DEFECTO,
    fps: int = FPS_POR_DEFECTO,
    max_palabras_por_subtitulo: int = MAXIMO_PALABRAS_POR_SUBTITULO,
    semilla: int = SEMILLA_POR_DEFECTO,
) -> PlanDeRender:
    """Arma el plan completo: tomas + subtítulos + la semilla del render.

    Los subtítulos se agrupan **escena por escena** y después se concatenan, no
    sobre la lista de palabras del video entero. Es lo que garantiza que un grupo
    de subtítulo no pueda cruzar de una imagen a la siguiente (leer una frase
    mientras la imagen cambia debajo se ve como un error de sincronía), sin que
    eso dependa de que la pausa entre escenas sea más grande que el umbral de
    corte por silencio.

    Args:
        escenas: Las escenas del proyecto, en orden.
        duraciones_de_audio: La duración del audio de cada escena, en el mismo
            orden (la que declara el resultado de síntesis de ese bloque).
        palabras_por_escena: Por escena, sus palabras con tiempos **relativos al
            inicio de su propio bloque de audio** —acá se corren al tiempo del
            video—. Una escena sin tiempos va como lista vacía y no produce
            subtítulos; resolver el reparto aproximado por sílabas cuando el
            proveedor no da tiempos es tarea del llamador (ver el docstring del
            módulo).
        imagenes: ``numero de escena -> imagen`` (ver :func:`construir_plan_de_tomas`).
        pausa: Silencio después de cada escena menos la última.
        fps: Cuadros por segundo.
        max_palabras_por_subtitulo: Palabras por grupo de subtítulo.
        semilla: Semilla del render. **Hoy no se usa en ningún cálculo**: se
            guarda en el plan para que los efectos con variación aleatoria
            (``doodle-movimiento``) salgan de ``random.Random(plan.semilla)`` y
            el mismo proyecto dé siempre el mismo video. Está en la firma desde
            ahora para no tener que cambiarla —ni a sus llamadores— después.

    Returns:
        El :class:`PlanDeRender`. Con ``escenas`` vacío devuelve un plan vacío
        que conserva ``fps``, ``pausa`` y ``semilla``: un proyecto sin guion
        todavía no es un error.

    Levanta:
        ErrorDeSistema: lo que levanten :func:`construir_plan_de_tomas` y
            :func:`construir_plan_de_subtitulos`, más
            ``codigo="plan_de_render_inconsistente"`` si no hay una lista de
            palabras por escena.
    """
    _exigir_una_por_escena(len(escenas), len(palabras_por_escena), "lista(s) de palabras")

    tomas = construir_plan_de_tomas(
        escenas,
        duraciones_de_audio,
        imagenes=imagenes,
        pausa=pausa,
        fps=fps,
    )

    subtitulos: list[PlanDeSubtitulo] = []
    for palabras, toma in zip(palabras_por_escena, tomas, strict=True):
        subtitulos += construir_plan_de_subtitulos(
            palabras,
            max_palabras=max_palabras_por_subtitulo,
            desplazamiento=toma.inicio,
        )

    plan = PlanDeRender(
        tomas=tomas,
        subtitulos=subtitulos,
        fps=fps,
        pausa=pausa,
        duracion_total=tomas[-1].fin if tomas else 0.0,
        semilla=semilla,
    )
    logger.info(
        "Plan de render: %s toma(s), %s subtítulo(s), %.2f s (%s cuadros a %s fps), semilla %s.",
        len(plan.tomas),
        len(plan.subtitulos),
        plan.duracion_total,
        plan.cuadros_totales,
        plan.fps,
        plan.semilla,
    )
    return plan
