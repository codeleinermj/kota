"""Interfaz de terminal de Kota: ``kota pedido`` y ``kota render``.

Qué es esta capa (change ``cli-kota``)
--------------------------------------------------------------------------------
Es la primera capa que hace el recorrido completo de Kota —guion + imágenes ->
MP4— y la única que habla con una persona: acá sí se usa ``print()`` (es una
interfaz de terminal), a diferencia de :mod:`kota.core`, donde todo diagnóstico
pasa por un logger. No implementa nada de dominio: **orquesta** los módulos que
ya existen (división de escenas, emparejamiento de imágenes, síntesis de voz con
caché, plan de render y ejecución con FFmpeg) y traduce los
:class:`~kota.core.errores.KotaError` a mensajes y códigos de salida.

Convención de carpeta de ``kota render``
--------------------------------------------------------------------------------
::

    <carpeta>/guion.txt          (entrada, UTF-8)
    <carpeta>/imagenes/          (entrada: 001.png, 002.png, ... por número de escena)
    <carpeta>/salida/video.mp4   (salida)
    <carpeta>/.kota/             (estado y archivos derivados de Kota)

El estado del proyecto vive **dentro de la carpeta** (``<carpeta>/.kota/proyecto.json``)
y no en la raíz de datos global de :mod:`kota.core.proyecto`
(``%LOCALAPPDATA%\\Kota``). El flujo que este change habilita es "arrastrá una
carpeta y mirá el video": que el estado, la caché de voz y el video queden al
lado del guion hace que copiar, mover o borrar el trabajo sea copiar, mover o
borrar **una** carpeta, sin un rastro invisible en otra parte del disco. El
modelo :class:`~kota.core.esquema.Proyecto` se reusa tal cual (misma validación,
misma migración), pero el JSON se lee y escribe con
:mod:`kota.core.archivos` en esa ruta local en vez de pasar por
:mod:`kota.core.proyecto`, que está diseñado explícitamente para la raíz global:
agregarle un modo paralelo le metería una rama condicional a un módulo que hoy
es simple. Si ya existe ese ``proyecto.json``, se reutiliza, así que volver a
correr ``kota render`` sobre la misma carpeta no pierde el estado (ni la caché
de voz, que cuelga de la misma carpeta y evita re-sintetizar lo que no cambió).

Códigos de salida: ``0`` todo bien, ``2`` un :class:`ErrorDeUsuario` (hay algo
que la persona puede corregir), ``3`` un :class:`ErrorDeSistema`. Se distinguen
porque son dos acciones distintas del otro lado: corregir la carpeta o reportar
el problema.
"""

from __future__ import annotations

import argparse
import logging
import shutil
import sys
import uuid
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from pathlib import Path

from kota.core.archivos import escribir_json_atomico, leer_json
from kota.core.errores import ErrorDeSistema, ErrorDeUsuario
from kota.core.escenas import aplicar_division
from kota.core.esquema import SCHEMA_VERSION, SEGUNDOS_POR_IMAGEN_POR_DEFECTO, Proyecto, migrar
from kota.core.ffmpeg import ejecutar_ffmpeg
from kota.core.guion import dividir_guion
from kota.core.imagenes import Emparejamiento, emparejar_por_numero, listar_imagenes
from kota.core.pedido import ESTILO_POR_DEFECTO, FORMATO_POR_DEFECTO, texto_del_pedido
from kota.core.plan_de_render import FPS_POR_DEFECTO, PlanDeRender, construir_plan_de_render
from kota.core.recursos import max_workers_recomendados
from kota.core.registro import obtener_logger
from kota.core.render import renderizar
from kota.core.subtitulos_ass import ALTO_16_9, ANCHO_16_9
from kota.narracion import sintetizar_narracion
from kota.providers.base import ProveedorDeVoz

logger = obtener_logger(__name__)

NOMBRE_DEL_GUION = "guion.txt"
NOMBRE_CARPETA_DE_IMAGENES = "imagenes"
NOMBRE_CARPETA_DE_SALIDA = "salida"
NOMBRE_DEL_VIDEO = "video.mp4"
"""Convención de carpeta (ver el docstring del módulo). Son constantes con
nombre porque las lee tanto el flujo de render como el texto de ayuda."""

NOMBRE_CARPETA_DE_ESTADO = ".kota"
NOMBRE_ARCHIVO_DE_PROYECTO = "proyecto.json"
_NOMBRE_CARPETA_DE_AUDIO = "audio"
_NOMBRE_CARPETA_DE_TRAMOS = "tramos"
_NOMBRE_NARRACION = "narracion.wav"
_NOMBRE_CARPETA_DE_TRABAJO = "trabajo"

SUFIJO_DEL_PEDIDO = ".pedido.txt"
"""Sufijo del archivo que escribe ``kota pedido --guardar`` al lado del guion
(``guion.txt`` -> ``guion.pedido.txt``)."""

TASA_DE_NARRACION = 22050
"""Hz de la narración armada. Mono y 16 bits: alcanza para voz, lo acepta
cualquier build de FFmpeg y es la misma tasa que escribe
:class:`~kota.providers.falso.ProveedorDeVozFalso`."""

VOZ_EDGE = "edge"
VOZ_AZURE = "azure"
VOZ_FALSA = "falso"
VOCES_DISPONIBLES = (VOZ_EDGE, VOZ_AZURE, VOZ_FALSA)

CODIGO_EXITO = 0
CODIGO_ERROR_DE_USUARIO = 2
CODIGO_ERROR_DE_SISTEMA = 3

_PISTAS_POR_CODIGO = {
    "guion_inexistente": (
        f"Poné el texto del video en «{NOMBRE_DEL_GUION}», dentro de la carpeta que le pasás "
        "a kota render."
    ),
    "imagenes_inexistentes": (
        f"Creá una carpeta «{NOMBRE_CARPETA_DE_IMAGENES}» dentro de la carpeta del video y "
        "guardá ahí cada imagen con el número de su escena en el nombre (1.png, 2.png, ...)."
    ),
    "sin_imagenes": (
        "Primero pedí los prompts con «kota pedido», generá las imágenes y guardalas "
        f"en «{NOMBRE_CARPETA_DE_IMAGENES}» con el número de su escena en el nombre."
    ),
}
"""Pista accionable extra para algunos ``codigo`` de error. El mensaje del
``KotaError`` ya explica *qué* pasó; la pista explica *qué hacer*, que es texto
de interfaz y por eso no vive en el dominio (ver :mod:`kota.core.errores`)."""


# --- Estado del proyecto dentro de la carpeta ---------------------------------


def ruta_del_proyecto_local(carpeta: Path) -> Path:
    """Ruta del ``proyecto.json`` autocontenido de ``carpeta``."""
    return Path(carpeta) / NOMBRE_CARPETA_DE_ESTADO / NOMBRE_ARCHIVO_DE_PROYECTO


def cargar_o_crear_proyecto_local(carpeta: Path) -> Proyecto:
    """Lee el proyecto de ``<carpeta>/.kota/proyecto.json``, o crea uno nuevo.

    Si el archivo existe se migra con :func:`kota.core.esquema.migrar` y se
    valida con el modelo, igual que en la raíz global. Lo que **no** se hace es
    el backup del JSON viejo que hace :func:`kota.core.proyecto.cargar`: acá
    todo lo que el archivo guarda es derivado del ``guion.txt`` y las imágenes
    que el usuario tiene al lado, así que el archivo rescatable ya está en la
    carpeta y un ``.bak`` solo sería ruido en el directorio del usuario.

    Levanta:
        ErrorDeUsuario: con ``codigo="proyecto_local_invalido"`` si el JSON no
            es un objeto; lo que levanten :func:`~kota.core.archivos.leer_json`,
            :func:`~kota.core.esquema.migrar` o el modelo.
    """
    ruta = ruta_del_proyecto_local(carpeta)
    if ruta.is_file():
        datos = leer_json(ruta)
        if not isinstance(datos, dict):
            raise ErrorDeUsuario(
                "El estado que Kota guardó en esta carpeta no se entiende. "
                "Borrá la subcarpeta «.kota» y volvé a intentar.",
                codigo="proyecto_local_invalido",
            )
        return Proyecto(**migrar(datos))

    carpeta = Path(carpeta)
    return Proyecto(
        schema_version=SCHEMA_VERSION,
        id=uuid.uuid4().hex[:8],
        nombre=carpeta.resolve().name or "Video de Kota",
        creado=datetime.now(UTC),
    )


def guardar_proyecto_local(carpeta: Path, proyecto: Proyecto) -> Path:
    """Escribe ``proyecto`` en ``<carpeta>/.kota/proyecto.json``, de forma atómica."""
    ruta = ruta_del_proyecto_local(carpeta)
    ruta.parent.mkdir(parents=True, exist_ok=True)
    escribir_json_atomico(ruta, proyecto.model_dump(mode="json"))
    return ruta


# --- Entradas de la carpeta ---------------------------------------------------


def leer_guion(ruta: Path) -> str:
    """Lee el guion de ``ruta`` (UTF-8) y verifica que tenga algo de texto.

    Levanta:
        ErrorDeUsuario: con ``codigo="guion_inexistente"`` si el archivo no
            está, ``codigo="guion_no_utf8"`` si no se puede decodificar como
            UTF-8 y ``codigo="guion_vacio"`` si está en blanco.
        ErrorDeSistema: con ``codigo="lectura_fallida"`` ante cualquier otro
            problema de lectura (permisos, disco).
    """
    ruta = Path(ruta)
    if not ruta.is_file():
        raise ErrorDeUsuario(
            f"No encontré el guion: falta el archivo «{ruta.name}».",
            codigo="guion_inexistente",
        )

    try:
        texto = ruta.read_text(encoding="utf-8")
    except UnicodeDecodeError as excepcion_original:
        raise ErrorDeUsuario(
            f"El guion «{ruta.name}» no está guardado en UTF-8. "
            "Volvé a guardarlo con codificación UTF-8.",
            codigo="guion_no_utf8",
        ) from excepcion_original
    except OSError as excepcion_original:
        raise ErrorDeSistema(
            "No se pudo leer el guion.",
            codigo="lectura_fallida",
        ) from excepcion_original

    if not texto.strip():
        raise ErrorDeUsuario(
            f"El guion «{ruta.name}» está vacío: escribí el texto del video.",
            codigo="guion_vacio",
        )
    return texto


# --- Narración completa -------------------------------------------------------


def armar_narracion(
    plan: PlanDeRender,
    audios_por_grupo: Sequence[Path],
    tamanos_de_grupo: Sequence[int],
    carpeta_de_estado: Path,
) -> Path:
    """Une el audio de cada grupo de síntesis en una sola narración con la duración del plan.

    :func:`kota.core.render.renderizar` pide la narración **completa** porque el
    plan de render es puro y no guarda rutas de audio. Armarla es de esta capa,
    que es la que sabe qué bloque de voz corresponde a qué escenas.

    Un tramo **por grupo de síntesis** (``kota.narracion.sintetizar_narracion``),
    no por escena: dentro de un grupo el audio ya salió de una sola síntesis
    continua, así que cortarlo en tramos por escena y volver a concatenar
    reintroduciría exactamente el corte que ese cambio quiso evitar. Cada tramo
    se fuerza a durar **exactamente** lo que ocupan sus tomas en el plan
    (``tomas_del_grupo[-1].fin - tomas_del_grupo[0].inicio``): se recorta con
    ``atrim`` si el archivo real salió más largo que la duración declarada y se
    rellena con silencio (``apad``) si salió más corto. Es el mismo argumento
    que el del acumulador en segundos de :mod:`kota.core.plan_de_render`: sin
    ese anclaje, la diferencia entre la duración que declara el proveedor y la
    del archivo se iría sumando grupo a grupo hasta desincronizar la voz de las
    imágenes al final del video.

    La unión usa el demuxer ``concat`` con los tramos nombrados de forma
    relativa y ``cwd`` en su carpeta, así que no hay que escapar rutas de
    Windows en el archivo de lista (ver :mod:`kota.core.render`).

    Returns:
        La ruta de la narración (``<carpeta>/.kota/audio/narracion.wav``).
    """
    carpeta_de_audio = Path(carpeta_de_estado) / _NOMBRE_CARPETA_DE_AUDIO
    carpeta_de_tramos = carpeta_de_audio / _NOMBRE_CARPETA_DE_TRAMOS
    destino = carpeta_de_audio / _NOMBRE_NARRACION
    carpeta_de_tramos.mkdir(parents=True, exist_ok=True)

    try:
        nombres: list[str] = []
        cursor = 0
        for indice, (audio, tamano) in enumerate(
            zip(audios_por_grupo, tamanos_de_grupo, strict=True)
        ):
            tomas_del_grupo = plan.tomas[cursor : cursor + tamano]
            cursor += tamano
            ocupa = tomas_del_grupo[-1].fin - tomas_del_grupo[0].inicio
            nombre = f"tramo_{indice:04d}.wav"
            ejecutar_ffmpeg(
                [
                    "-i",
                    str(audio),
                    "-af",
                    f"aresample={TASA_DE_NARRACION},"
                    "aformat=sample_fmts=s16:channel_layouts=mono,"
                    f"atrim=end={ocupa:.6f},apad=whole_dur={ocupa:.6f}",
                    "-t",
                    f"{ocupa:.6f}",
                    "-c:a",
                    "pcm_s16le",
                    str(carpeta_de_tramos / nombre),
                ]
            )
            nombres.append(nombre)

        lista = carpeta_de_tramos / "lista.txt"
        lista.write_text("\n".join(f"file '{nombre}'" for nombre in nombres), encoding="utf-8")
        ejecutar_ffmpeg(
            ["-f", "concat", "-safe", "0", "-i", lista.name, "-c:a", "pcm_s16le", str(destino)],
            cwd=carpeta_de_tramos,
        )
    finally:
        shutil.rmtree(carpeta_de_tramos, ignore_errors=True)

    logger.info("Narración armada en %s (%.2f s de plan).", destino, plan.duracion_total)
    return destino


# --- Orquestación de `kota render` -------------------------------------------


def renderizar_carpeta(
    carpeta: Path,
    *,
    proveedor_de_voz: ProveedorDeVoz | None = None,
    segundos_por_imagen: float | None = None,
    musica: Path | None = None,
    fps: int = FPS_POR_DEFECTO,
    ancho: int = ANCHO_16_9,
    alto: int = ALTO_16_9,
    informar: Callable[[str], None] = print,
) -> Path:
    """Hace el recorrido completo de una carpeta: guion + imágenes -> MP4.

    Es la función que implementa ``kota render`` y está pensada para llamarse
    **directo desde Python** (el test de integración lo hace): el proveedor de
    voz entra por parámetro y la salida de progreso también, así que no hace
    falta un subprocess ni la red para ejercitarla.

    Args:
        carpeta: Carpeta con la convención del módulo (``guion.txt`` +
            ``imagenes/``). La salida queda en
            ``<carpeta>/salida/video.mp4``.
        proveedor_de_voz: Quién sintetiza la voz. ``None`` usa
            :class:`~kota.providers.edge_tts.ProveedorDeVozEdge` con sus
            defaults (la voz gratuita); los tests inyectan
            :class:`~kota.providers.falso.ProveedorDeVozFalso`.
        segundos_por_imagen: Ritmo de división. ``None`` reutiliza el del
            proyecto guardado en la carpeta (y, la primera vez, el default del
            esquema).
        musica: Pista de música de fondo opcional.
        fps, ancho, alto: Parámetros de render. Los defaults son los de Kota
            (1920x1080 a 30 fps); los tests los bajan para que el render real
            tarde poco.
        informar: Dónde va el progreso. ``print`` por defecto.

    Returns:
        La ruta del MP4 generado.

    Levanta:
        ErrorDeUsuario: ``carpeta_inexistente``, ``guion_inexistente``,
            ``guion_vacio``, ``guion_sin_escenas``, ``imagenes_inexistentes``,
            ``sin_imagenes``, más lo que levanten la división de escenas o el
            proveedor de voz.
        ErrorDeSistema: lo que levanten la síntesis, el plan de render o FFmpeg.

    Alcance de presets (change ``conectar-presets``, decisión mía): esta
    función sigue sin aceptar un ``preset_id``/``--preset``, aunque el
    ``Proyecto`` que carga ya tiene el campo (misma migración que el modo
    web). Se difirió a propósito: este modo "carpeta local" no tiene UI para
    listar presets, y el pedido del change prioriza el asistente web
    (``PLAN.md`` no menciona el CLI para Fase 3). Agregar el flag es barato
    después —``obtener_preset`` + ``aplicar_preset_a_ajustes_de_render`` ya
    existen— pero sumarlo acá sin necesidad infla este change.
    """
    carpeta = Path(carpeta)
    if not carpeta.is_dir():
        raise ErrorDeUsuario(
            f"No encontré la carpeta «{carpeta}».",
            codigo="carpeta_inexistente",
        )

    texto = leer_guion(carpeta / NOMBRE_DEL_GUION)
    carpeta_de_imagenes = carpeta / NOMBRE_CARPETA_DE_IMAGENES
    if not carpeta_de_imagenes.is_dir():
        raise ErrorDeUsuario(
            f"Falta la carpeta «{NOMBRE_CARPETA_DE_IMAGENES}» con las imágenes del video.",
            codigo="imagenes_inexistentes",
        )

    proyecto = cargar_o_crear_proyecto_local(carpeta)
    proyecto = aplicar_division(proyecto, texto, segundos_por_imagen=segundos_por_imagen)
    guardar_proyecto_local(carpeta, proyecto)

    escenas = proyecto.escenas
    if not escenas:
        raise ErrorDeUsuario(
            "El guion no tiene nada para narrar: revisá que no sean solo títulos o indicaciones.",
            codigo="guion_sin_escenas",
        )
    informar(f"Dividiendo guion... {len(escenas)} escena(s).")

    archivos = listar_imagenes(carpeta_de_imagenes)
    if not archivos:
        raise ErrorDeUsuario(
            f"La carpeta «{NOMBRE_CARPETA_DE_IMAGENES}» no tiene ninguna imagen.",
            codigo="sin_imagenes",
        )

    emparejamiento = emparejar_por_numero(escenas, archivos)
    _avisar_de_las_imagenes(emparejamiento, informar)

    proveedor = proveedor_de_voz if proveedor_de_voz is not None else _proveedor_por_defecto()
    carpeta_de_estado = carpeta / NOMBRE_CARPETA_DE_ESTADO
    resultado_de_narracion = sintetizar_narracion(
        escenas,
        proveedor,
        carpeta_del_proyecto=carpeta_de_estado,
        informar_progreso=lambda g, total: informar(f"Sintetizando voz... párrafo {g}/{total}"),
    )
    assert resultado_de_narracion is not None  # este flujo no cancela

    plan = construir_plan_de_render(
        escenas,
        resultado_de_narracion.duraciones,
        resultado_de_narracion.palabras_por_escena,
        imagenes=emparejamiento.por_escena,
        fps=fps,
    )
    narracion = armar_narracion(
        plan,
        resultado_de_narracion.audios_por_grupo,
        resultado_de_narracion.tamanos_de_grupo,
        carpeta_de_estado,
    )

    destino = carpeta / NOMBRE_CARPETA_DE_SALIDA / NOMBRE_DEL_VIDEO
    workers = max_workers_recomendados()
    informar(
        f"Renderizando {len(plan.tomas)} escena(s), {plan.duracion_total:.1f} s de video "
        f"({workers} en paralelo)... esto puede tardar unos minutos."
    )
    renderizar(
        plan,
        carpeta_de_estado / _NOMBRE_CARPETA_DE_TRABAJO,
        destino,
        narracion=narracion,
        musica=musica,
        ancho=ancho,
        alto=alto,
        max_workers=workers,
    )
    informar(f"Listo: {destino}")
    return destino


def _avisar_de_las_imagenes(
    emparejamiento: Emparejamiento, informar: Callable[[str], None]
) -> None:
    """Cuenta por pantalla qué imágenes faltan o sobran, **sin abortar**.

    Que falte alguna imagen es el escenario normal (ver
    :mod:`kota.core.imagenes`): esas escenas se renderizan con un fondo liso y
    el resto del video no se mueve. Lo que no es aceptable es que el hueco sea
    silencioso, y el ``warning`` del log no alcanza en una terminal.
    """
    faltantes = emparejamiento.escenas_sin_imagen
    if faltantes:
        numeros = ", ".join(str(numero) for numero in faltantes)
        informar(
            f"Aviso: falta la imagen de {len(faltantes)} escena(s): {numeros}. "
            "Esas escenas van con fondo liso; el resto del video no cambia."
        )
    sobrantes = emparejamiento.imagenes_sin_escena
    if sobrantes:
        nombres = ", ".join(archivo.name for archivo in sobrantes)
        informar(f"Aviso: estas imágenes no corresponden a ninguna escena: {nombres}.")


def _proveedor_por_defecto(voz_id: str | None = None) -> ProveedorDeVoz:
    """Instancia el proveedor de voz gratuito (``edge-tts``).

    El import es local para que importar :mod:`kota.cli` —por ejemplo desde un
    test que inyecta el proveedor falso— no arrastre el módulo de la voz real.
    """
    from kota.providers.edge_tts import VOZ_POR_DEFECTO, ProveedorDeVozEdge

    return ProveedorDeVozEdge(voz=voz_id or VOZ_POR_DEFECTO)


def construir_proveedor(nombre: str, *, voz_id: str | None = None) -> ProveedorDeVoz:
    """Devuelve el proveedor de voz que pidió ``--voz``.

    ``falso`` está expuesto a propósito: es la forma de probar el recorrido
    completo sin red ni claves (lo usa la verificación manual de este change),
    y produce un video con silencio en vez de narración.

    Args:
        nombre: ``VOZ_EDGE``/``VOZ_AZURE``/``VOZ_FALSA``.
        voz_id: Id de voz elegido (change ``proyecto-voz-id-v4``, ``Proyecto.voz_id``),
            o ``None`` para la voz por defecto de cada proveedor. Se ignora
            para ``VOZ_FALSA`` (el proveedor falso no sintetiza una voz real,
            no tiene sentido pedirle una en particular).
    """
    if nombre == VOZ_FALSA:
        from kota.providers.falso import ProveedorDeVozFalso

        return ProveedorDeVozFalso()
    if nombre == VOZ_AZURE:
        from kota.providers.azure_tts import VOZ_POR_DEFECTO, ProveedorDeVozAzure

        return ProveedorDeVozAzure(voz=voz_id or VOZ_POR_DEFECTO)
    return _proveedor_por_defecto(voz_id)


# --- Orquestación de `kota pedido` -------------------------------------------


def pedido_de_un_guion(
    ruta_del_guion: Path,
    *,
    estilo: str = ESTILO_POR_DEFECTO,
    formato: str = FORMATO_POR_DEFECTO,
    segundos_por_imagen: float = SEGUNDOS_POR_IMAGEN_POR_DEFECTO,
) -> str:
    """Arma el texto del pedido de prompts a partir de un archivo de guion.

    Es **standalone**: no necesita un proyecto. Por eso usa la función pura
    :func:`kota.core.pedido.texto_del_pedido` y no
    :func:`kota.core.escenas.generar_pedido`, que opera sobre un ``Proyecto`` y
    congela su división (``pedido_generado_en``) — congelar algo que no se
    guarda en ningún lado no significaría nada.

    Levanta:
        ErrorDeUsuario: lo que levante :func:`leer_guion`, o
            ``codigo="guion_sin_escenas"`` si el texto no produce ninguna
            escena.
    """
    texto = leer_guion(ruta_del_guion)
    escenas = dividir_guion(texto, segundos_por_imagen=segundos_por_imagen)
    if not escenas:
        raise ErrorDeUsuario(
            "El guion no tiene nada para narrar: revisá que no sean solo títulos o indicaciones.",
            codigo="guion_sin_escenas",
        )
    return texto_del_pedido(escenas, estilo=estilo, formato=formato)


def ruta_del_pedido(ruta_del_guion: Path) -> Path:
    """Archivo donde ``--guardar`` escribe el pedido (``guion.txt`` -> ``guion.pedido.txt``)."""
    ruta = Path(ruta_del_guion)
    return ruta.with_name(f"{ruta.stem}{SUFIJO_DEL_PEDIDO}")


# --- Línea de comandos --------------------------------------------------------


def construir_analizador() -> argparse.ArgumentParser:
    """Arma el ``ArgumentParser`` de ``kota`` con sus dos subcomandos."""
    analizador = argparse.ArgumentParser(
        prog="kota",
        description="Editor automático de video doodle: guion + imágenes -> MP4.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    subcomandos = analizador.add_subparsers(dest="comando", required=True)

    pedido = subcomandos.add_parser(
        "pedido",
        help="Imprime el pedido de prompts de imagen para pegarlo en un LLM.",
        description=(
            "Divide un guion en escenas e imprime el pedido de prompts numerado, "
            "una línea por escena. No necesita ninguna carpeta armada."
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    pedido.add_argument("guion", type=Path, help="Archivo de texto con el guion (UTF-8).")
    pedido.add_argument(
        "--estilo",
        default=ESTILO_POR_DEFECTO,
        help=(
            "Fragmento de estilo en inglés que cierra cada prompt "
            f"(por defecto: «{ESTILO_POR_DEFECTO}»)."
        ),
    )
    pedido.add_argument(
        "--formato",
        default=FORMATO_POR_DEFECTO,
        help=f"Relación de aspecto a pedir (por defecto: {FORMATO_POR_DEFECTO}).",
    )
    pedido.add_argument(
        "--segundos-por-imagen",
        type=float,
        default=SEGUNDOS_POR_IMAGEN_POR_DEFECTO,
        help=(
            "Segundos de narración que cubre cada imagen, o sea cuánto texto entra "
            f"en cada escena (por defecto: {SEGUNDOS_POR_IMAGEN_POR_DEFECTO})."
        ),
    )
    pedido.add_argument(
        "--guardar",
        action="store_true",
        help=f"Además, escribe el pedido en un archivo «{SUFIJO_DEL_PEDIDO}» al lado del guion.",
    )

    render = subcomandos.add_parser(
        "render",
        help="Genera el video de una carpeta con guion e imágenes.",
        description=(
            "Arma el video de una carpeta con esta forma:\n"
            f"  <carpeta>/{NOMBRE_DEL_GUION}          el texto del video (UTF-8)\n"
            f"  <carpeta>/{NOMBRE_CARPETA_DE_IMAGENES}/          una imagen por escena, "
            "con su número en el nombre (1.png, 2.png, ...)\n"
            f"  <carpeta>/{NOMBRE_CARPETA_DE_SALIDA}/{NOMBRE_DEL_VIDEO}   el video que genera "
            "Kota\n"
            f"  <carpeta>/{NOMBRE_CARPETA_DE_ESTADO}/             el estado y los archivos "
            "derivados de Kota (se puede borrar)"
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    render.add_argument("carpeta", type=Path, help="Carpeta del video.")
    render.add_argument(
        "--voz",
        choices=VOCES_DISPONIBLES,
        default=VOZ_EDGE,
        help=(
            "Proveedor de voz: «edge» (gratis, por defecto), «azure» (con tu clave) "
            "o «falso» (silencio, para probar sin internet)."
        ),
    )
    render.add_argument(
        "--segundos-por-imagen",
        type=float,
        default=None,
        help="Segundos de narración por imagen. Por defecto, el que ya tenga la carpeta.",
    )
    render.add_argument(
        "--musica", type=Path, default=None, help="Archivo de música de fondo (opcional)."
    )
    render.add_argument(
        "--fps", type=int, default=FPS_POR_DEFECTO, help=f"Cuadros por segundo ({FPS_POR_DEFECTO})."
    )
    render.add_argument(
        "--ancho", type=int, default=ANCHO_16_9, help=f"Ancho del video ({ANCHO_16_9})."
    )
    render.add_argument(
        "--alto", type=int, default=ALTO_16_9, help=f"Alto del video ({ALTO_16_9})."
    )

    for subcomando in (pedido, render):
        subcomando.add_argument(
            "--verboso",
            action="store_true",
            help="Muestra también el detalle técnico (log en nivel INFO).",
        )

    return analizador


def main(argv: Sequence[str] | None = None) -> int:
    """Punto de entrada de la CLI. Devuelve el código de salida del proceso.

    Los :class:`~kota.core.errores.KotaError` se atrapan acá y se traducen con
    su ``codigo``: el mensaje de dominio va tal cual (está escrito para
    mostrarse a una persona) más, si hay, una pista de :data:`_PISTAS_POR_CODIGO`.
    Nada de tracebacks en pantalla para un error esperado.
    """
    argumentos = construir_analizador().parse_args(argv)
    _ajustar_nivel_de_log(verboso=argumentos.verboso)
    try:
        if argumentos.comando == "pedido":
            _ejecutar_pedido(argumentos)
        else:
            _ejecutar_render(argumentos)
    except ErrorDeUsuario as error:
        _informar_del_error(error)
        return CODIGO_ERROR_DE_USUARIO
    except ErrorDeSistema as error:
        _informar_del_error(error)
        return CODIGO_ERROR_DE_SISTEMA
    return CODIGO_EXITO


def _ajustar_nivel_de_log(*, verboso: bool) -> None:
    """Deja el log en ``WARNING``, salvo que se pida ``--verboso``.

    El núcleo loguea su progreso en ``INFO`` (ver :mod:`kota.core.registro`), que
    es lo correcto para un archivo de log y es ruido en una terminal donde la
    CLI ya está imprimiendo el progreso en español. Los ``WARNING`` siguen
    saliendo siempre: que falte la imagen de una escena tiene que verse.

    Se toca el nivel del logger raíz en vez de llamar a
    :func:`~kota.core.registro.configurar_logging`, que es idempotente y ya
    corrió —la dispara el propio import de este módulo— así que pasarle otro
    nivel no tendría efecto.
    """
    logging.getLogger().setLevel(logging.INFO if verboso else logging.WARNING)


def _ejecutar_pedido(argumentos: argparse.Namespace) -> None:
    """Imprime (y opcionalmente guarda) el pedido de prompts."""
    pedido = pedido_de_un_guion(
        argumentos.guion,
        estilo=argumentos.estilo,
        formato=argumentos.formato,
        segundos_por_imagen=argumentos.segundos_por_imagen,
    )
    print(pedido)
    if argumentos.guardar:
        destino = ruta_del_pedido(argumentos.guion)
        destino.write_text(pedido, encoding="utf-8")
        print(f"Pedido guardado en: {destino}")


def _ejecutar_render(argumentos: argparse.Namespace) -> None:
    """Renderiza la carpeta con el proveedor de voz que se pidió."""
    renderizar_carpeta(
        argumentos.carpeta,
        proveedor_de_voz=construir_proveedor(argumentos.voz),
        segundos_por_imagen=argumentos.segundos_por_imagen,
        musica=argumentos.musica,
        fps=argumentos.fps,
        ancho=argumentos.ancho,
        alto=argumentos.alto,
    )


def _informar_del_error(error: ErrorDeUsuario | ErrorDeSistema) -> None:
    """Escribe el error en ``stderr``: mensaje, pista (si hay) y código."""
    print(f"Error: {error}", file=sys.stderr)
    pista = _PISTAS_POR_CODIGO.get(error.codigo or "")
    if pista:
        print(pista, file=sys.stderr)
    if error.codigo:
        print(f"(código: {error.codigo})", file=sys.stderr)
