"""Síntesis de voz por bloque de párrafo, compartida entre `cli.py` y `api/trabajos.py`.

Qué resuelve (change ``narracion-fluida-por-parrafo``)
--------------------------------------------------------------------------------
Hasta acá Kota sintetizaba la voz **una vez por escena**: cada escena era una
llamada de TTS independiente, y pegar esos audios uno detrás de otro se nota
como un corte en cada transición — la narración no suena de un tirón.

`ProveedorDeVoz.sintetizar()` (`kota.providers.base`) siempre fue agnóstico de
si el texto que recibe es una escena, una oración o un párrafo entero — esta
capa es la que decide agrupar escenas consecutivas que comparten
`Escena.grupo_de_sintesis` (un párrafo del guion original,
`kota.core.guion.dividir_guion`) y sintetizarlas **de una sola vez**, como un
bloque continuo. Después usa los tiempos por palabra que ese bloque trae (o el
reparto por sílabas si el proveedor no los da) para reconstruir, por escena, su
propia duración y su propia lista de palabras con tiempos relativos a sí
misma — exactamente lo que el resto del pipeline (`core.plan_de_render`) ya
esperaba recibir, sin que le importe si esos números salieron de una síntesis
por escena o por párrafo.

Por qué este módulo y no `kota.core`
--------------------------------------------------------------------------------
Junta un `Escena` (`kota.core`) con un `ProveedorDeVoz` (`kota.providers`), así
que no puede vivir en `core` (que tiene prohibido conocer a los proveedores).
Vive al mismo nivel que `cli.py` y `api/trabajos.py`, que son los dos lugares
que antes duplicaban este mismo bucle.

Pausas largas entre oraciones (medido con edge-tts real, ~1 s tras un punto)
--------------------------------------------------------------------------------
Sintetizar por párrafo saca el corte artificial de 0,2 s que había ENTRE
escenas — pero expone que el motor de voz, por su cuenta, deja un silencio de
casi un segundo después de cada punto. Un silencio real de esa duración suena
como si la narración se detuviera y volviera a arrancar, que es exactamente lo
opuesto de lo que este change quería lograr. :func:`acortar_pausas_largas`
recorta esos huecos (nunca el audio de una palabra, solo el silencio real
entre dos) a algo parecido a la pausa breve de un narrador humano, y corre
``antes`` de :func:`cortar_bloque_en_escenas` — ajusta los tiempos de palabra
para que todo lo de después siga viendo un bloque continuo y consistente, sin
enterarse de que se le sacó silencio en el medio.
"""

from __future__ import annotations

import shutil
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

from kota.core.esquema import Escena
from kota.core.ffmpeg import ejecutar_ffmpeg
from kota.core.registro import obtener_logger
from kota.providers.base import PalabraConTiempo, ProveedorDeVoz
from kota.providers.cache import sintetizar_con_cache
from kota.providers.tiempos import repartir_palabras_por_silabas

logger = obtener_logger(__name__)

UMBRAL_PAUSA_LARGA = 0.5
"""Silencio (segundos) entre el fin de una palabra y el inicio de la
siguiente a partir del cual se considera una pausa de fin de oración, no el
espacio natural entre palabras seguidas (que en la práctica ronda 0,01-0,15 s
con edge-tts). Con este umbral nunca se toca el espaciado normal dentro de
una oración, solo las pausas después de un punto."""

PAUSA_OBJETIVO_TRAS_RECORTE = 0.35
"""A qué se recorta una pausa larga detectada. Ni "pegado" (0) ni el silencio
real de ~1 s que deja el motor de voz — el punto medio de una pausa breve
entre oraciones, a oído (mismo criterio que las constantes de
``kota.core.guion``: valor elegido escuchando el resultado, ajustable acá sin
arqueología)."""

_NOMBRE_CARPETA_DE_AUDIO = "audio"
_NOMBRE_CARPETA_DE_PAUSAS_RECORTADAS = "pausas_recortadas"


def cortar_bloque_en_escenas(
    escenas: Sequence[Escena],
    palabras_del_bloque: Sequence[PalabraConTiempo],
    duracion_del_bloque: float,
) -> tuple[list[float], list[list[PalabraConTiempo]]]:
    """Reparte un bloque continuo de audio entre las escenas que lo componen.

    Corta por cantidad de palabras (`len(escena.texto.split())`, en el mismo
    orden que las escenas) y re-basa los tiempos de cada escena a "desde el
    inicio de ESA escena". El límite entre dos escenas consecutivas es el
    ``inicio`` de la primera palabra de la siguiente —no el ``fin`` de la
    última palabra de la anterior—, así cualquier silencio o respiración entre
    oraciones queda a cargo de la escena que termina, y el cambio de imagen
    cae justo cuando arranca a decirse la palabra nueva.

    Los dos extremos del bloque son la excepción simétrica: la **primera**
    escena arranca en ``0.0`` (no en el ``inicio`` de su primera palabra), y
    la **última** llega hasta ``duracion_del_bloque`` completo (no solo hasta
    su última palabra) — así el silencio de arranque y el silencio final del
    audio real quedan contados en alguna escena, y ``sum(duraciones)`` da
    siempre exactamente ``duracion_del_bloque``. Es más que prolijidad: si
    ``sum(duraciones)`` diera menos que el audio real (por ejemplo, contando
    desde la primera palabra en vez de desde el arranque del bloque),
    ``kota.cli.armar_narracion`` recortaría esa diferencia del **final** del
    bloque con ``atrim`` —comiéndose el final de la última palabra en vez del
    silencio de arranque— y la narración se notaría cada vez más desfasada a
    medida que se acumulan bloques.

    Levanta:
        ValueError: si la suma de palabras de ``escenas`` no coincide con
            ``len(palabras_del_bloque)`` — el llamador decide el fallback
            (ver :func:`sintetizar_narracion`).
    """
    conteos = [len(escena.texto.split()) for escena in escenas]
    if sum(conteos) != len(palabras_del_bloque):
        raise ValueError(
            f"El bloque tiene {len(palabras_del_bloque)} palabra(s) pero las escenas "
            f"suman {sum(conteos)}."
        )

    chunks: list[Sequence[PalabraConTiempo]] = []
    cursor = 0
    for conteo in conteos:
        chunks.append(palabras_del_bloque[cursor : cursor + conteo])
        cursor += conteo

    # `fronteras[0] = 0.0`, no el `inicio` de la primera palabra: el audio real
    # del bloque casi siempre trae un pequeño silencio de arranque antes de la
    # primera palabra (edge-tts, medido: ~0,2 s), y ese silencio tiene que
    # quedar contado en la duración de la primera escena — igual que el
    # silencio final ya queda contado en la última, con `duracion_del_bloque`.
    # Si no, `sum(duraciones)` sale más corto que el audio real, y
    # `armar_narracion` recorta ese faltante del FINAL del bloque con `atrim`
    # —le come el final de la última palabra en vez del silencio de arranque—,
    # un bug real: la narración se notaba cada vez más desfasada a medida que
    # se acumulaban bloques.
    fronteras = [0.0, *(chunk[0].inicio for chunk in chunks[1:]), duracion_del_bloque]
    duraciones = [fronteras[i + 1] - fronteras[i] for i in range(len(escenas))]

    palabras_por_escena = [
        [
            PalabraConTiempo(
                texto=palabra.texto,
                inicio=round(palabra.inicio - fronteras[i], 3),
                fin=round(palabra.fin - fronteras[i], 3),
            )
            for palabra in chunk
        ]
        for i, chunk in enumerate(chunks)
    ]
    return duraciones, palabras_por_escena


def _huecos_largos(
    palabras: Sequence[PalabraConTiempo], umbral: float
) -> list[tuple[int, float]]:
    """Índice de la palabra ANTES de cada hueco mayor que ``umbral``, con su duración."""
    return [
        (indice, palabras[indice + 1].inicio - palabras[indice].fin)
        for indice in range(len(palabras) - 1)
        if palabras[indice + 1].inicio - palabras[indice].fin > umbral
    ]


def acortar_pausas_largas(
    ruta_de_audio: Path,
    palabras: Sequence[PalabraConTiempo],
    duracion: float,
    destino: Path,
    *,
    umbral: float = UMBRAL_PAUSA_LARGA,
    objetivo: float = PAUSA_OBJETIVO_TRAS_RECORTE,
) -> tuple[Path, list[PalabraConTiempo], float]:
    """Recorta a ``objetivo`` los silencios reales de más de ``umbral`` segundos.

    Solo tiene sentido con tiempos **reales** del proveedor (nunca con el
    reparto por sílabas: ahí un "hueco" es solo el peso que le tocó a la
    puntuación, no silencio real en el audio — recortarlo se comería el
    final o el arranque de una palabra que sí se dice). El llamador decide
    cuándo corresponde (ver :func:`sintetizar_narracion`).

    Nunca toca el audio de una palabra: cada hueco se recorta dejando
    ``objetivo / 2`` de silencio real pegado a cada lado (antes de la
    siguiente palabra y después de la anterior), así que lo que se saca es
    siempre silencio que ya estaba ahí, nunca el borde de una palabra.

    Sin huecos que recortar, devuelve ``(ruta_de_audio, palabras, duracion)``
    tal cual —no ejecuta FFmpeg de más—, así el caso común (una oración con
    la siguiente enseguida, dentro del umbral) no paga ningún costo.

    Returns:
        La ruta del audio recortado, las palabras con sus tiempos re-ajustados
        a esa nueva línea de tiempo, y la nueva duración total.
    """
    huecos = _huecos_largos(palabras, umbral)
    if not huecos:
        return ruta_de_audio, list(palabras), duracion

    segmentos: list[tuple[float, float]] = []
    cursor = 0.0
    for indice, _duracion_del_hueco in huecos:
        segmentos.append((cursor, palabras[indice].fin + objetivo / 2))
        cursor = palabras[indice + 1].inicio - objetivo / 2
    segmentos.append((cursor, duracion))

    destino.parent.mkdir(parents=True, exist_ok=True)
    _recortar_segmentos_de_audio(ruta_de_audio, segmentos, destino)

    duraciones_de_segmento = [fin - inicio for inicio, fin in segmentos]
    offsets: list[float] = [0.0]
    for duracion_del_segmento in duraciones_de_segmento:
        offsets.append(offsets[-1] + duracion_del_segmento)

    def _tiempo_ajustado(t: float) -> float:
        for indice, (inicio_del_segmento, fin_del_segmento) in enumerate(segmentos):
            if inicio_del_segmento <= t <= fin_del_segmento:
                return offsets[indice] + (t - inicio_del_segmento)
        # No debería pasar (todo tiempo de palabra cae dentro de algún
        # segmento por construcción) — última red de seguridad, no un caso
        # esperado: se ancla al segmento final en vez de reventar el render.
        ultimo = len(segmentos) - 1
        return offsets[ultimo] + (t - segmentos[ultimo][0])

    palabras_ajustadas = [
        PalabraConTiempo(
            texto=palabra.texto,
            inicio=round(_tiempo_ajustado(palabra.inicio), 3),
            fin=round(_tiempo_ajustado(palabra.fin), 3),
        )
        for palabra in palabras
    ]
    return destino, palabras_ajustadas, offsets[-1]


def _recortar_segmentos_de_audio(
    origen: Path, segmentos: Sequence[tuple[float, float]], destino: Path
) -> None:
    """Concatena, en orden, los tramos ``[inicio, fin]`` de ``origen`` en ``destino``.

    Un solo comando de FFmpeg (``filter_complex`` con un ``atrim`` por tramo y
    un ``concat`` final) en vez de escribir un archivo temporal por tramo:
    no hay nada que limpiar después si algo falla a mitad de camino.
    """
    partes_del_filtro: list[str] = []
    etiquetas: list[str] = []
    for indice, (inicio, fin) in enumerate(segmentos):
        etiqueta = f"t{indice}"
        partes_del_filtro.append(
            f"[0:a]atrim={inicio:.6f}:{fin:.6f},asetpts=PTS-STARTPTS[{etiqueta}]"
        )
        etiquetas.append(f"[{etiqueta}]")
    filtro = (
        ";".join(partes_del_filtro)
        + ";"
        + "".join(etiquetas)
        + f"concat=n={len(segmentos)}:v=0:a=1[out]"
    )
    ejecutar_ffmpeg(
        [
            "-i",
            str(origen),
            "-filter_complex",
            filtro,
            "-map",
            "[out]",
            "-c:a",
            "pcm_s16le",
            str(destino),
        ]
    )


@dataclass(frozen=True)
class ResultadoDeNarracion:
    """Lo que necesita el resto del pipeline para armar el plan y la narración final.

    ``duraciones`` y ``palabras_por_escena`` van 1:1 con las escenas de entrada
    (mismo contrato que ya esperaba `core.plan_de_render.construir_plan_de_render`).
    ``audios_por_grupo``/``tamanos_de_grupo`` describen, en cambio, los bloques
    de síntesis reales (un audio por grupo, y cuántas escenas le tocan a cada
    uno) — es lo que necesita `armar_narracion` para pegar los audios sin
    volver a cortarlos por escena.
    """

    duraciones: list[float]
    palabras_por_escena: list[list[PalabraConTiempo]]
    audios_por_grupo: list[Path]
    tamanos_de_grupo: list[int]


def _grupos_de_escenas(escenas: Sequence[Escena]) -> list[list[Escena]]:
    """Agrupa escenas consecutivas que comparten `grupo_de_sintesis`.

    Una escena con `grupo_de_sintesis is None` es siempre su propio grupo de
    una sola escena — el comportamiento de siempre.
    """
    grupos: list[list[Escena]] = []
    for escena in escenas:
        mismo_grupo = (
            grupos
            and escena.grupo_de_sintesis is not None
            and grupos[-1][-1].grupo_de_sintesis == escena.grupo_de_sintesis
        )
        if mismo_grupo:
            grupos[-1].append(escena)
        else:
            grupos.append([escena])
    return grupos


def sintetizar_narracion(
    escenas: Sequence[Escena],
    proveedor: ProveedorDeVoz,
    *,
    carpeta_del_proyecto: Path,
    informar_progreso: Callable[[int, int], None] | None = None,
    debe_cancelar: Callable[[], bool] | None = None,
) -> ResultadoDeNarracion | None:
    """Sintetiza la voz de ``escenas``, agrupando por `Escena.grupo_de_sintesis`.

    Por cada grupo hace **una sola** llamada a :func:`sintetizar_con_cache`
    con el texto de todas sus escenas unido por un espacio, y corta el
    resultado con :func:`cortar_bloque_en_escenas`. Si el proveedor no dio
    tiempos por palabra, o dio una cantidad que no coincide con las palabras
    del bloque (un desalineamiento del tokenizador del proveedor, no un bug de
    Kota), se cae a :func:`~kota.providers.tiempos.repartir_palabras_por_silabas`
    sobre el texto del bloque **completo** — nunca por escena por separado,
    porque eso reintroduciría fronteras artificiales dentro de un bloque que
    se pensó como una sola síntesis continua.

    Args:
        informar_progreso: Se llama, si no es ``None``, antes de sintetizar
            cada grupo, con ``(posicion, total)`` en base 1. El mensaje exacto
            lo arma el llamador (``cli.py``/``api/trabajos.py`` lo fraseen
            términos distintos).
        debe_cancelar: Se consulta, si no es ``None``, antes de cada grupo
            (no antes de cada escena: la unidad de trabajo cancelable ahora es
            el grupo). Si devuelve ``True``, se corta el bucle sin sintetizar
            ese grupo.

    Returns:
        El :class:`ResultadoDeNarracion`, o ``None`` si ``debe_cancelar`` se
        activó antes de terminar todos los grupos.
    """
    grupos = _grupos_de_escenas(escenas)
    total = len(grupos)
    duraciones: list[float] = []
    palabras_por_escena: list[list[PalabraConTiempo]] = []
    audios_por_grupo: list[Path] = []
    tamanos_de_grupo: list[int] = []

    carpeta_de_pausas = (
        Path(carpeta_del_proyecto) / _NOMBRE_CARPETA_DE_AUDIO / _NOMBRE_CARPETA_DE_PAUSAS_RECORTADAS
    )
    shutil.rmtree(carpeta_de_pausas, ignore_errors=True)

    for posicion, grupo in enumerate(grupos, start=1):
        if debe_cancelar is not None and debe_cancelar():
            return None
        if informar_progreso is not None:
            informar_progreso(posicion, total)

        texto_del_bloque = " ".join(escena.texto for escena in grupo)
        resultado = sintetizar_con_cache(
            proveedor, texto_del_bloque, carpeta_del_proyecto=carpeta_del_proyecto
        )
        ruta_de_audio = resultado.ruta
        duracion_del_bloque = resultado.duracion

        conteo_esperado = sum(len(escena.texto.split()) for escena in grupo)
        palabras_del_bloque = resultado.palabras
        if palabras_del_bloque is None or len(palabras_del_bloque) != conteo_esperado:
            if palabras_del_bloque is not None:
                logger.warning(
                    "El proveedor de voz devolvió %s palabra(s) pero el bloque tiene %s: "
                    "se reparte por sílabas en vez de usar los tiempos reales.",
                    len(palabras_del_bloque),
                    conteo_esperado,
                )
            palabras_del_bloque = repartir_palabras_por_silabas(
                texto_del_bloque, 0.0, resultado.duracion
            )
        else:
            # Solo con tiempos REALES: recién acá sabemos dónde hay silencio
            # de verdad para recortar (ver el docstring de módulo). Con el
            # reparto por sílabas, un "hueco" es solo peso de puntuación, no
            # silencio real en el audio.
            ruta_de_audio, palabras_del_bloque, duracion_del_bloque = acortar_pausas_largas(
                ruta_de_audio,
                palabras_del_bloque,
                duracion_del_bloque,
                carpeta_de_pausas / f"grupo_{posicion:04d}.wav",
            )

        duraciones_del_grupo, palabras_del_grupo = cortar_bloque_en_escenas(
            grupo, palabras_del_bloque, duracion_del_bloque
        )
        duraciones += duraciones_del_grupo
        palabras_por_escena += palabras_del_grupo
        audios_por_grupo.append(ruta_de_audio)
        tamanos_de_grupo.append(len(grupo))

    return ResultadoDeNarracion(duraciones, palabras_por_escena, audios_por_grupo, tamanos_de_grupo)
