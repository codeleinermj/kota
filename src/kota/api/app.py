"""Capa HTTP: expone ``kota.core`` sobre Flask, sobre la raíz de datos global.

Decisión de diseño (change ``api-http-y-validacion``)
--------------------------------------------------------------------------------
Esta API usa el sistema de proyectos **global** de :mod:`kota.core.proyecto`
(``crear``/``cargar``/``guardar``/``listar`` sobre ``KOTA_DATOS``) y **no** el
modo "carpeta local" de :mod:`kota.cli` (``<carpeta>/.kota/proyecto.json``).
El asistente web necesita poder listar y reanudar proyectos como hacía
VideoFácil ("Mis videos"), y eso es exactamente lo que da
:func:`kota.core.proyecto.listar`; el modo carpeta-local del CLI está pensado
para el flujo "arrastrá una carpeta" de la terminal, un caso de uso distinto
que este change no toca.

:func:`crear_app` es una factory sin estado global propio (más allá de la
``Flask.config`` de la instancia): cada test puede crear su propia app con su
propio límite de subida, sin pisarse con otros tests.

Qué arregla respecto del boceto (``videofacil/app.py``)
--------------------------------------------------------------------------------
- Nada de ``request.get_json(force=True)``: los cuerpos JSON se validan con
  los modelos de :mod:`kota.api.esquemas_http` después de chequear el
  ``Content-Type`` normalmente.
- ``MAX_CONTENT_LENGTH`` configurado (el boceto no tenía límite de subida).
- Las imágenes subidas se validan por **contenido real** con Pillow, no solo
  por extensión.
- Los errores se manejan en un solo lugar (:func:`_registrar_manejadores_de_error`):
  un :class:`~kota.core.errores.ErrorDeSistema` nunca filtra su mensaje ni
  rutas internas al cliente (``app.py:45,386`` en el boceto sí lo hacía); el
  detalle completo se loguea en el servidor.

Decisión de diseño (change ``endurecer-bind-local``): Origin, no token
--------------------------------------------------------------------------------
El servidor solo escucha en ``127.0.0.1`` (ver :mod:`kota.api.__main__`), pero
eso NO alcanza: cualquier página abierta en el mismo navegador puede mandar un
``fetch``/``form POST`` a ``http://127.0.0.1:5000/...`` (CSRF contra
localhost — variante sin necesidad siquiera de *DNS rebinding*, que sería el
caso aún más elaborado de un dominio que resuelve a 127.0.0.1). El boceto
original planteaba un token de sesión para esto; acá se optó por verificar el
header ``Origin``/``Referer`` en su lugar (:func:`_registrar_seguridad`):
- Un token exige que el HTML de ``index.html`` lo inyecte y que el JS del
  asistente lo mande en cada mutación — más superficie para el mismo
  resultado.
- El navegador pone ``Origin`` en todo ``fetch``/XHR/form POST *cross-origin*
  y no se puede falsificar desde JS: si una página de ``evil.com`` dispara un
  POST contra ``127.0.0.1``, el ``Origin`` que manda el navegador sigue
  siendo ``http://evil.com``, sin importar a qué IP resuelva ese dominio.
  Eso ya cierra el vector real.
- Si el header falta (``curl``, clientes que no lo mandan) se permite: el
  objetivo es bloquear el caso concreto de "otro origen dispara la
  mutación", no exigir el header siempre.
"""

from __future__ import annotations

import importlib.util
import io
import shutil
import tempfile
import threading
import uuid
from pathlib import Path
from urllib.parse import urlsplit

from flask import Flask, Response, jsonify, render_template, request, send_from_directory
from PIL import Image
from pydantic import BaseModel, ValidationError
from werkzeug.exceptions import RequestEntityTooLarge
from werkzeug.utils import secure_filename

from kota.api.esquemas_http import (
    CrearProyectoRequest,
    CrearRenderRequest,
    EstablecerPresetRequest,
    EstablecerVozRequest,
    GuardarGuionRequest,
    ReordenarImagenesRequest,
)
from kota.api.trabajos import (
    LIMITE_DE_TRABAJOS_CONCURRENTES_POR_DEFECTO,
    RegistroDeTrabajos,
    ejecutar_render_en_hilo,
    eventos_de_progreso,
)
from kota.cli import VOCES_DISPONIBLES, VOZ_EDGE, construir_proveedor
from kota.core.errores import ErrorDeSistema, ErrorDeUsuario
from kota.core.escenas import aplicar_division
from kota.core.ffmpeg import ejecutar_ffmpeg, encontrar_ffmpeg
from kota.core.imagenes import (
    EXTENSIONES_DE_VIDEO,
    emparejar_por_numero,
    listar_imagenes,
    numero_de_escena_en_nombre,
)
from kota.core.pedido import ESTILO_POR_DEFECTO, FORMATO_POR_DEFECTO, texto_del_pedido
from kota.core.plan_de_render import FPS_POR_DEFECTO
from kota.core.proyecto import cargar, carpeta_de_proyecto, crear, guardar, listar
from kota.core.registro import obtener_logger
from kota.core.subtitulos_ass import ALTO_16_9, ANCHO_16_9
from kota.estilos.catalogo import listar_presets, obtener_preset
from kota.providers.catalogo_voces import obtener_catalogo as obtener_catalogo_de_voces

logger = obtener_logger(__name__)

NOMBRE_CARPETA_DE_IMAGENES = "imagenes"
"""Subcarpeta de imágenes dentro de la carpeta de un proyecto. Mismo literal
que ``_SUBCARPETAS`` en :mod:`kota.core.proyecto` (que ya la crea); duplicarlo
acá evita tocar ese módulo, gotcha aceptado igual que en
:mod:`kota.core.rutas` con la carpeta ``audio``."""

MAX_SUBIDA_BYTES_POR_DEFECTO = 25 * 1024 * 1024
"""Límite por defecto de subida (25 MB): el hueco real que tenía el boceto,
que no limitaba ``MAX_CONTENT_LENGTH`` en absoluto."""

_CARPETA_WEB = Path(__file__).resolve().parent.parent / "web"
"""``src/kota/web``: plantillas (``templates/``) y estáticos (``static/``)
del asistente (change ``ui-asistente``). Vive fuera de :mod:`kota.api` a
propósito — es la capa de presentación, no la de HTTP — pero esta app Flask
es quien la sirve, así que necesita la ruta."""

_METODOS_QUE_MUTAN = frozenset({"POST", "PUT", "PATCH", "DELETE"})
"""Métodos a los que aplica la verificación de ``Origin`` (change
``endurecer-bind-local``). Los ``GET`` (incluido ``/api/estado``) no mutan
nada del lado del servidor, así que quedan afuera a propósito."""

_HOSTS_LOCALES = frozenset({"127.0.0.1", "localhost"})
"""Hostnames aceptados en ``Origin``/``Referer``. Cualquier otro (o un
``Origin`` de un hostname local pero puerto distinto) se rechaza."""

_CODIGOS_A_STATUS: dict[str, int] = {
    "proyecto_inexistente": 404,
    "trabajo_inexistente": 404,
    "preset_no_encontrado": 404,
    "imagen_inexistente": 404,
    "nombre_de_imagen_invalido": 400,
}
"""Códigos de :class:`ErrorDeUsuario` que no son un 400 genérico. Todo lo que
no está acá cae en 400: es el status correcto para casi todo error de
usuario, y esta tabla es el único lugar que hace falta tocar para las
excepciones (hoy, solo "no existe" pasa a ser 404)."""


def crear_app(
    *,
    max_subida_bytes: int = MAX_SUBIDA_BYTES_POR_DEFECTO,
    limite_de_trabajos_concurrentes: int = LIMITE_DE_TRABAJOS_CONCURRENTES_POR_DEFECTO,
) -> Flask:
    """Arma la app Flask. Sin estado global fuera de esta instancia.

    ``limite_de_trabajos_concurrentes`` crea un :class:`~kota.api.trabajos.RegistroDeTrabajos`
    propio de esta app (mismo criterio que ``max_subida_bytes``): cada test
    puede armar su propia app con su propio límite, sin pisarse con otros
    tests ni con un registro de trabajos global compartido entre requests de
    apps distintas.
    """
    app = Flask(
        __name__,
        template_folder=str(_CARPETA_WEB / "templates"),
        static_folder=str(_CARPETA_WEB / "static"),
    )
    app.config["MAX_CONTENT_LENGTH"] = max_subida_bytes

    registro_de_trabajos = RegistroDeTrabajos(limite_concurrentes=limite_de_trabajos_concurrentes)
    app.extensions["registro_de_trabajos"] = registro_de_trabajos

    _registrar_seguridad(app)
    _registrar_manejadores_de_error(app)
    _registrar_rutas(app, registro_de_trabajos)
    return app


# --- Seguridad --------------------------------------------------------------


def _registrar_seguridad(app: Flask) -> None:
    @app.before_request
    def _verificar_origen() -> tuple[Response, int] | None:
        """Rechaza con 403 una mutación cuyo ``Origin``/``Referer`` no sea local.

        Ver la nota de diseño en el docstring del módulo. Resumen: si el
        request no muta nada (no está en :data:`_METODOS_QUE_MUTAN`), o si no
        trae ``Origin`` ni ``Referer``, se deja pasar — solo se bloquea el
        caso en que el navegador SÍ mandó el header y apunta a otro origen.
        """
        if request.method not in _METODOS_QUE_MUTAN:
            return None
        origen = request.headers.get("Origin") or request.headers.get("Referer")
        if not origen:
            return None
        partes = urlsplit(origen)
        puerto_esperado = urlsplit(request.host_url).port
        if partes.hostname not in _HOSTS_LOCALES or partes.port != puerto_esperado:
            logger.warning(
                "Mutación rechazada por origen no local: %s %s (Origin/Referer=%s)",
                request.method,
                request.path,
                origen,
            )
            return jsonify({"error": "Origen no permitido.", "codigo": "origen_no_permitido"}), 403
        return None


# --- Errores ------------------------------------------------------------------


def _registrar_manejadores_de_error(app: Flask) -> None:
    @app.errorhandler(ErrorDeUsuario)
    def _manejar_error_de_usuario(error: ErrorDeUsuario) -> tuple[Response, int]:
        status = _CODIGOS_A_STATUS.get(error.codigo or "", 400)
        return jsonify({"error": error.mensaje, "codigo": error.codigo}), status

    @app.errorhandler(ErrorDeSistema)
    def _manejar_error_de_sistema(error: ErrorDeSistema) -> tuple[Response, int]:
        # El detalle completo (incluida la causa encadenada) va al log del
        # servidor; el cliente recibe un mensaje genérico, nunca el texto
        # crudo de la excepción ni rutas internas del sistema de archivos.
        logger.error("Error de sistema en la API: %s", error, exc_info=True)
        return jsonify(
            {
                "error": "Ocurrió un error interno. Intentá de nuevo más tarde.",
                "codigo": error.codigo,
            }
        ), 500

    @app.errorhandler(RequestEntityTooLarge)
    def _manejar_archivo_demasiado_grande(
        error: RequestEntityTooLarge,
    ) -> tuple[Response, int]:
        del error
        return jsonify(
            {
                "error": "El archivo supera el tamaño máximo permitido.",
                "codigo": "archivo_demasiado_grande",
            }
        ), 413


def _cuerpo_json[T: BaseModel](modelo: type[T]) -> T:
    """Valida el cuerpo de la request contra ``modelo``, sin tocar ``core``.

    Chequea el ``Content-Type`` normalmente (nada de ``force=True``) y traduce
    cualquier ``ValidationError`` de Pydantic a un :class:`ErrorDeUsuario`, que
    el manejador central convierte en un 400.
    """
    if not request.is_json:
        raise ErrorDeUsuario(
            "El cuerpo tiene que ser JSON (Content-Type: application/json).",
            codigo="tipo_de_contenido_invalido",
        )
    datos = request.get_json(silent=True)
    if not isinstance(datos, dict):
        raise ErrorDeUsuario("El cuerpo no es un JSON válido.", codigo="json_invalido")
    try:
        return modelo.model_validate(datos)
    except ValidationError as error:
        raise ErrorDeUsuario(_resumen_de_validacion(error), codigo="datos_invalidos") from error


def _cuerpo_json_opcional[T: BaseModel](modelo: type[T]) -> T:
    """Como :func:`_cuerpo_json`, pero para rutas donde el body es opcional.

    ``POST /crear`` tiene sentido sin ningún body ("renderizá con lo que ya
    tiene el proyecto"): a diferencia de :func:`_cuerpo_json`, acá la
    ausencia de body **no** es un error, solo hace que ``modelo`` se
    construya con sus defaults. Un body presente pero inválido sigue
    rechazándose igual que en :func:`_cuerpo_json`.
    """
    if not request.data:
        return modelo()
    return _cuerpo_json(modelo)


def _resumen_de_validacion(error: ValidationError) -> str:
    """Mensaje legible a partir de un ``ValidationError`` de Pydantic."""
    detalles = "; ".join(
        f"{'.'.join(str(parte) for parte in fallo['loc'])}: {fallo['msg']}"
        for fallo in error.errors()
    )
    return f"Los datos enviados no son válidos: {detalles}"


# --- Rutas ----------------------------------------------------------------


def _registrar_rutas(app: Flask, registro_de_trabajos: RegistroDeTrabajos) -> None:
    @app.get("/")
    def index() -> str:
        """Sirve el asistente web (change ``ui-asistente``): una sola página,
        sin build, que consume el resto de esta API desde el navegador."""
        return render_template("index.html")

    @app.get("/api/estado")
    def estado() -> Response:
        return jsonify(
            {
                "ffmpeg_disponible": _ffmpeg_disponible(),
                "proveedores_de_voz": _proveedores_de_voz_disponibles(),
            }
        )

    @app.get("/api/estilos")
    def listar_estilos() -> Response:
        """Presets del catálogo (change ``conectar-presets``), para que el
        frontend pueda mostrarlos como opciones."""
        return jsonify([preset.model_dump(mode="json") for preset in listar_presets()])

    @app.get("/api/voces")
    def listar_voces() -> Response:
        """Catálogo de voces disponibles (change ``catalogo-de-voces-edge``).

        Nunca falla por sí sola: :func:`obtener_catalogo` ya resuelve la
        caché/resiliencia (caché vieja si el refresco falla, lista vacía si
        nunca hubo caché) — ver su docstring.
        """
        return jsonify(
            [
                {"id": voz.id, "locale": voz.locale, "nombre": voz.nombre, "genero": voz.genero}
                for voz in obtener_catalogo_de_voces()
            ]
        )

    @app.get("/api/proyectos")
    def listar_proyectos() -> Response:
        return jsonify([proyecto.model_dump(mode="json") for proyecto in listar()])

    @app.post("/api/proyectos")
    def crear_proyecto() -> tuple[Response, int]:
        datos = _cuerpo_json(CrearProyectoRequest)
        proyecto = crear(datos.nombre)
        return jsonify(proyecto.model_dump(mode="json")), 201

    @app.get("/api/proyectos/<id_proyecto>")
    def obtener_proyecto(id_proyecto: str) -> Response:
        proyecto = cargar(id_proyecto)
        return jsonify(proyecto.model_dump(mode="json"))

    @app.post("/api/proyectos/<id_proyecto>/guion")
    def guardar_guion(id_proyecto: str) -> Response:
        # El body se valida ANTES de cargar el proyecto: un body inválido no
        # debe tocar `core` en absoluto, ni siquiera para leer el proyecto.
        datos = _cuerpo_json(GuardarGuionRequest)
        proyecto = cargar(id_proyecto)
        actualizado = aplicar_division(
            proyecto, datos.texto, segundos_por_imagen=datos.segundos_por_imagen
        )
        guardar(actualizado)
        return jsonify(actualizado.model_dump(mode="json"))

    @app.post("/api/proyectos/<id_proyecto>/preset")
    def establecer_preset(id_proyecto: str) -> Response:
        """Elige el preset de estilo del proyecto (change ``conectar-presets``).

        Valida que ``preset_id`` exista en el catálogo ANTES de tocar el
        proyecto (mismo criterio que ``voz`` en ``POST /crear``):
        :func:`obtener_preset` levanta ``ErrorDeUsuario`` con
        ``codigo="preset_no_encontrado"`` (404, ver ``_CODIGOS_A_STATUS``) si
        no existe, así que un preset inválido nunca llega a guardarse.
        """
        datos = _cuerpo_json(EstablecerPresetRequest)
        obtener_preset(datos.preset_id)
        proyecto = cargar(id_proyecto)
        actualizado = proyecto.model_copy(update={"preset_id": datos.preset_id})
        guardar(actualizado)
        return jsonify(actualizado.model_dump(mode="json"))

    @app.post("/api/proyectos/<id_proyecto>/voz")
    def establecer_voz(id_proyecto: str) -> Response:
        """Elige la voz de la narración del proyecto (change ``proyecto-voz-id-v4``).

        A diferencia de :func:`establecer_preset`, NO valida ``voz_id``
        contra el catálogo de voces antes de guardar — ver el docstring de
        :attr:`~kota.core.esquema.Proyecto.voz_id` y de
        :class:`~kota.api.esquemas_http.EstablecerVozRequest` para el
        porqué: una voz "inválida" se nota al renderizar, no al elegirla.
        """
        datos = _cuerpo_json(EstablecerVozRequest)
        proyecto = cargar(id_proyecto)
        actualizado = proyecto.model_copy(update={"voz_id": datos.voz_id})
        guardar(actualizado)
        return jsonify(actualizado.model_dump(mode="json"))

    @app.get("/api/proyectos/<id_proyecto>/pedido")
    def obtener_pedido(id_proyecto: str) -> Response:
        proyecto = cargar(id_proyecto)
        try:
            cantidad_de_video = int(request.args.get("cantidad_de_video", 0))
        except ValueError:
            cantidad_de_video = 0
        texto = texto_del_pedido(
            proyecto.escenas,
            estilo=ESTILO_POR_DEFECTO,
            formato=FORMATO_POR_DEFECTO,
            nombre=proyecto.nombre,
            cantidad_de_video=cantidad_de_video,
            segundos_por_video=proyecto.segundos_por_imagen,
        )
        if request.args.get("descargar") == "1":
            return Response(
                texto,
                mimetype="text/plain",
                headers={"Content-Disposition": f'attachment; filename="pedido-{id_proyecto}.txt"'},
            )
        return jsonify({"pedido": texto})

    @app.post("/api/proyectos/<id_proyecto>/imagenes")
    def subir_imagenes(id_proyecto: str) -> Response:
        """Guarda las imágenes subidas, numeradas por **orden de subida**.

        No confía en el nombre original del archivo para decidir a qué
        escena corresponde (bug real reportado por el usuario: no hay
        evidencia de cómo nombra Google Flow sus descargas —ver el docstring
        de `kota.core.imagenes`— y en la práctica esos nombres no traen un
        número de escena utilizable, así que `emparejar_por_numero` los
        matcheaba con lo que encontraba por casualidad en el nombre, o los
        dejaba sin escena: el resultado se veía como "sube las imágenes en
        orden y las desordena"). Acá se renombra cada archivo a `NNN.ext`
        según la posición en la que llegó dentro de esta subida, continuando
        después del número más alto que ya exista en la carpeta —así el
        orden en que el usuario las selecciona (que es, en la práctica, el
        único orden que puede controlar) es el que manda.

        Para corregir una escena puntual después de subir todo: borrar esa
        imagen y volver a subir el reemplazo (queda al final) y arrastrarla a
        su posición con el reordenamiento manual — no hay forma de "insertar"
        en una posición específica solo con el nombre del archivo.
        """
        proyecto = cargar(id_proyecto)
        archivos = request.files.getlist("imagenes")
        if not archivos:
            raise ErrorDeUsuario("No se envió ninguna imagen.", codigo="sin_imagenes_en_la_subida")

        carpeta_de_imagenes = carpeta_de_proyecto(id_proyecto) / NOMBRE_CARPETA_DE_IMAGENES
        carpeta_de_imagenes.mkdir(parents=True, exist_ok=True)

        numeros_existentes = [
            numero
            for numero in (
                numero_de_escena_en_nombre(archivo.name)
                for archivo in listar_imagenes(carpeta_de_imagenes)
            )
            if numero is not None
        ]
        siguiente_numero = max(numeros_existentes, default=0) + 1

        guardadas: list[str] = []
        rechazadas: list[str] = []
        for archivo in archivos:
            nombre_original = archivo.filename or "(sin nombre)"
            datos = archivo.read()
            extension = Path(secure_filename(nombre_original)).suffix.lower()
            if extension in EXTENSIONES_DE_VIDEO:
                valido = _es_video_valido(datos)
            else:
                valido = _es_imagen_valida(datos)
                extension = extension or ".png"
            if not valido:
                rechazadas.append(nombre_original)
                continue
            nombre = f"{siguiente_numero:03d}{extension}"
            (carpeta_de_imagenes / nombre).write_bytes(datos)
            guardadas.append(nombre)
            siguiente_numero += 1

        emparejamiento = emparejar_por_numero(
            proyecto.escenas, listar_imagenes(carpeta_de_imagenes)
        )
        return jsonify(
            {
                "guardadas": guardadas,
                "rechazadas": rechazadas,
                "escenas_sin_imagen": emparejamiento.escenas_sin_imagen,
            }
        )

    @app.get("/api/proyectos/<id_proyecto>/imagenes")
    def listar_imagenes_del_proyecto(id_proyecto: str) -> Response:
        """Lo ya subido de ``id_proyecto`` (change ``listar-imagenes-de-proyecto``).

        Resuelve el gotcha ya documentado en ``app.js``: hoy el frontend solo
        conoce las miniaturas subidas en la sesión actual del navegador —
        retomar un proyecto con imágenes ya guardadas no mostraba nada. Es
        también el prerequisito de ``borrar-imagenes``/``reordenar-imagenes``:
        no se puede gestionar lo que no se puede ver.
        """
        carpeta_de_imagenes = carpeta_de_proyecto(id_proyecto) / NOMBRE_CARPETA_DE_IMAGENES
        return jsonify(
            {
                "imagenes": [
                    {
                        "nombre": archivo.name,
                        "numero_de_escena": numero_de_escena_en_nombre(archivo.name),
                        "url": f"/p/{id_proyecto}/{NOMBRE_CARPETA_DE_IMAGENES}/{archivo.name}",
                    }
                    for archivo in listar_imagenes(carpeta_de_imagenes)
                ]
            }
        )

    @app.delete("/api/proyectos/<id_proyecto>/imagenes/<nombre>")
    def borrar_una_imagen(id_proyecto: str, nombre: str) -> Response:
        """Borra una imagen puntual (change ``borrar-imagenes``)."""
        ruta = _ruta_de_imagen_segura(id_proyecto, nombre)
        if not ruta.is_file():
            raise ErrorDeUsuario(
                f"La imagen «{nombre}» no existe en este proyecto.",
                codigo="imagen_inexistente",
            )
        ruta.unlink()
        return jsonify({"borrada": nombre})

    @app.delete("/api/proyectos/<id_proyecto>/imagenes")
    def borrar_todas_las_imagenes(id_proyecto: str) -> Response:
        """Vacía la carpeta de imágenes del proyecto (change ``borrar-imagenes``).

        Destructivo y sin backup — la confirmación es responsabilidad del
        frontend antes de llamar a esta ruta.
        """
        carpeta_de_imagenes = carpeta_de_proyecto(id_proyecto) / NOMBRE_CARPETA_DE_IMAGENES
        archivos = listar_imagenes(carpeta_de_imagenes)
        for archivo in archivos:
            archivo.unlink()
        return jsonify({"borradas": [archivo.name for archivo in archivos]})

    @app.post("/api/proyectos/<id_proyecto>/imagenes/orden")
    def reordenar_imagenes(id_proyecto: str) -> Response:
        """Reordena las imágenes de ``id_proyecto`` (change ``reordenar-imagenes-drag-and-drop``).

        No agrega un mapeo separado en ``Proyecto``: renombra los archivos
        para que el número que cada uno declara en su nombre refleje el
        orden final pedido (posición 0 de ``orden`` → escena 1, ...) — reusa
        :func:`~kota.core.imagenes.emparejar_por_numero` tal cual está, sin
        crear una segunda fuente de verdad (nombre de archivo + mapeo) que se
        podría desincronizar. Ver :func:`_renombrar_por_orden` para el
        renombrado en sí (dos fases, para que un fallo a mitad de camino no
        pierda ningún archivo).
        """
        datos = _cuerpo_json(ReordenarImagenesRequest)
        carpeta_de_imagenes = carpeta_de_proyecto(id_proyecto) / NOMBRE_CARPETA_DE_IMAGENES

        rutas_en_orden = [_ruta_de_imagen_segura(id_proyecto, nombre) for nombre in datos.orden]
        for ruta, nombre in zip(rutas_en_orden, datos.orden, strict=True):
            if not ruta.is_file():
                raise ErrorDeUsuario(
                    f"La imagen «{nombre}» no existe en este proyecto.",
                    codigo="imagen_inexistente",
                )

        nombres_finales = _renombrar_por_orden(carpeta_de_imagenes, rutas_en_orden)
        return jsonify({"orden": nombres_finales})

    @app.post("/api/proyectos/<id_proyecto>/crear")
    def crear_render(id_proyecto: str) -> tuple[Response, int]:
        """Lanza un render en un hilo de background y devuelve el id del trabajo.

        El id del trabajo es el propio ``id_proyecto``: un proyecto solo puede
        tener un render en curso a la vez (:meth:`RegistroDeTrabajos.crear`
        rechaza un segundo intento con ``codigo="render_en_curso"``), así que
        no hace falta un identificador separado.
        """
        datos = _cuerpo_json_opcional(CrearRenderRequest)
        if datos.voz is not None and datos.voz not in VOCES_DISPONIBLES:
            raise ErrorDeUsuario(
                f"«{datos.voz}» no es una voz válida. Opciones: {', '.join(VOCES_DISPONIBLES)}.",
                codigo="voz_invalida",
            )

        proyecto = cargar(id_proyecto)
        if not proyecto.escenas:
            raise ErrorDeUsuario(
                "El proyecto no tiene escenas: guardá el guion primero.",
                codigo="proyecto_sin_escenas",
            )

        proveedor = construir_proveedor(datos.voz or VOZ_EDGE, voz_id=proyecto.voz_id)
        trabajo = registro_de_trabajos.crear(id_proyecto)

        hilo = threading.Thread(
            target=ejecutar_render_en_hilo,
            args=(id_proyecto, trabajo, proveedor),
            kwargs={
                "fps": datos.fps or FPS_POR_DEFECTO,
                "ancho": datos.ancho or ANCHO_16_9,
                "alto": datos.alto or ALTO_16_9,
            },
            daemon=True,
        )
        hilo.start()

        return jsonify({"id_trabajo": id_proyecto, **trabajo.snapshot().a_json()}), 202

    @app.get("/api/proyectos/<id_proyecto>/progreso")
    def progreso(id_proyecto: str) -> Response:
        """Progreso del render en curso, como *Server-Sent Events*.

        Reemplaza el polling del boceto: el generador
        (:func:`~kota.api.trabajos.eventos_de_progreso`) manda un evento por
        cambio de estado y cierra el stream solo cuando el trabajo termina.
        """
        trabajo = registro_de_trabajos.obtener(id_proyecto)
        if trabajo is None:
            raise ErrorDeUsuario(
                f"No hay ningún render en curso ni reciente para el proyecto «{id_proyecto}».",
                codigo="trabajo_inexistente",
            )
        return Response(eventos_de_progreso(trabajo), mimetype="text/event-stream")

    @app.post("/api/proyectos/<id_proyecto>/cancelar")
    def cancelar_render(id_proyecto: str) -> Response:
        """Pide cancelar el render en curso de ``id_proyecto`` (cooperativo, ver `trabajos.py`)."""
        trabajo = registro_de_trabajos.obtener(id_proyecto)
        if trabajo is None:
            raise ErrorDeUsuario(
                f"No hay ningún render en curso para el proyecto «{id_proyecto}».",
                codigo="trabajo_inexistente",
            )
        trabajo.cancelar.set()
        return jsonify({"cancelando": True, **trabajo.snapshot().a_json()})

    @app.get("/p/<id_proyecto>/<path:ruta>")
    def servir_archivo_de_proyecto(id_proyecto: str, ruta: str) -> Response:
        # `carpeta_de_proyecto` valida el id con regex (cierra path traversal
        # por ese lado); `send_from_directory` usa `safe_join` internamente y
        # devuelve 404 si `ruta` intenta salirse de la carpeta.
        carpeta = carpeta_de_proyecto(id_proyecto)
        return send_from_directory(carpeta, ruta)


def _ffmpeg_disponible() -> bool:
    try:
        encontrar_ffmpeg()
    except ErrorDeSistema:
        return False
    return True


def _proveedores_de_voz_disponibles() -> dict[str, bool]:
    """Qué proveedores de voz están instalados en este entorno.

    ``falso`` es siempre ``True`` (es parte de la stdlib de Kota, sin
    dependencias); ``edge``/``azure`` se detectan sin importarlos de verdad
    (``importlib.util.find_spec``), así que chequear el estado no dispara la
    inicialización perezosa de ninguno de los dos.
    """
    return {
        "falso": True,
        "edge": _modulo_instalado("edge_tts"),
        "azure": _modulo_instalado("azure.cognitiveservices.speech"),
    }


def _modulo_instalado(nombre_del_modulo: str) -> bool:
    """``True`` si ``nombre_del_modulo`` se puede importar, sin importarlo.

    ``find_spec`` con un nombre calificado (``azure.cognitiveservices.speech``)
    intenta resolver cada paquete padre y levanta ``ModuleNotFoundError`` (no
    devuelve ``None``) cuando el paquete de más arriba ni siquiera existe —
    gotcha de ``importlib``. Se atrapa acá para que un extra no instalado
    (``voz-edge``/``voz-azure``) nunca tire abajo ``/api/estado``.
    """
    try:
        return importlib.util.find_spec(nombre_del_modulo) is not None
    except ModuleNotFoundError:
        return False


def _ruta_de_imagen_segura(id_proyecto: str, nombre: str) -> Path:
    """Resuelve ``nombre`` dentro de la carpeta de imágenes de ``id_proyecto``, sin escaparse.

    ``carpeta_de_proyecto`` ya valida ``id_proyecto`` con regex (cierra el
    traversal por ese lado). Acá se cierra por el lado de ``nombre``: en vez
    de confiar en que no tenga ``../``, se resuelve la ruta final y se
    verifica que siga siendo descendiente de la carpeta de imágenes —mismo
    espíritu que ``safe_join`` de Werkzeug, que ya usa
    :func:`servir_archivo_de_proyecto`, pero acá hace falta a mano porque el
    borrado no pasa por ``send_from_directory``.
    """
    carpeta_de_imagenes = (carpeta_de_proyecto(id_proyecto) / NOMBRE_CARPETA_DE_IMAGENES).resolve()
    ruta = (carpeta_de_imagenes / nombre).resolve()
    if carpeta_de_imagenes not in ruta.parents:
        raise ErrorDeUsuario(
            f"«{nombre}» no es un nombre de imagen válido.",
            codigo="nombre_de_imagen_invalido",
        )
    return ruta


def _renombrar_por_orden(carpeta_de_imagenes: Path, rutas_en_orden: list[Path]) -> list[str]:
    """Renombra ``rutas_en_orden`` a ``NNN{ext}`` según su posición, en dos fases.

    Fase 1 — **copia** (no mueve) cada archivo a un nombre temporal único
    (``.__reorder_<uuid>.ext``) en la misma carpeta. Si algo falla acá,
    ningún original se tocó: se borran los temporales ya creados y se
    propaga el error tal cual.

    Fase 2 — solo si las copias de la fase 1 terminaron **todas** bien: se
    borran los originales y se renombra cada temporal a su nombre final
    (posición 0 → ``001.ext``, ...). ``os.rename``/``Path.rename`` es
    atómico dentro del mismo volumen, así que el riesgo real acá es mínimo
    (mismo disco, milisegundos) — pero si algo falla a mitad de la fase 2,
    puede quedar un estado parcial; por eso la ruta que llama a esta función
    siempre debería relistar las imágenes después, no confiar en lo que
    tenía en memoria antes de reordenar.

    Asume que ``rutas_en_orden`` es la lista **completa** de imágenes a
    reordenar (lo que manda el frontend tras un `GET /imagenes` fresco): un
    archivo que exista en la carpeta pero no esté en la lista no se toca, y
    si su nombre actual coincide con uno de los nombres finales generados
    acá, puede colisionar — caso no soportado, documentado en vez de
    silenciado.
    """
    temporales: list[tuple[Path, str]] = []
    try:
        for ruta in rutas_en_orden:
            temporal = carpeta_de_imagenes / f".__reorder_{uuid.uuid4().hex}{ruta.suffix}"
            shutil.copy2(ruta, temporal)
            temporales.append((temporal, ruta.suffix))
    except OSError as excepcion_original:
        for temporal, _ in temporales:
            temporal.unlink(missing_ok=True)
        raise ErrorDeSistema(
            "No se pudo reordenar las imágenes (falló al copiar un archivo).",
            codigo="reordenar_imagenes_fallido",
        ) from excepcion_original

    # Dos pasadas, no una: si se borrara el original y se renombrara su
    # temporal en la misma iteración, la posición 1 podría pisar el archivo
    # de la posición 3 mientras esa todavía no se procesó (ej. el original
    # de la posición 3 ya se llama "001.png" antes de reordenar). Borrar
    # TODOS los originales primero, y recién después renombrar TODOS los
    # temporales, evita esa colisión a mitad de camino.
    for ruta_original in rutas_en_orden:
        ruta_original.unlink(missing_ok=True)

    nombres_finales: list[str] = []
    for indice_final, (temporal, extension) in enumerate(temporales, start=1):
        nombre_final = f"{indice_final:03d}{extension}"
        temporal.rename(carpeta_de_imagenes / nombre_final)
        nombres_finales.append(nombre_final)
    return nombres_finales


def _es_imagen_valida(datos: bytes) -> bool:
    """``True`` si ``datos`` son el contenido real de una imagen (Pillow).

    No confía en la extensión del nombre de archivo: un ``.txt`` renombrado a
    ``.png`` pasa el filtro de extensión pero no éste. ``Image.verify()``
    consume el objeto (no se puede volver a leer), así que valida sobre los
    bytes crudos, que son los que se escriben a disco si son válidos.
    """
    if not datos:
        return False
    try:
        with Image.open(io.BytesIO(datos)) as imagen:
            imagen.verify()
    except Exception:  # noqa: BLE001 - cualquier fallo de Pillow es "no es imagen"
        return False
    return True


def _es_video_valido(datos: bytes) -> bool:
    """``True`` si ``datos`` son el contenido real de un video que FFmpeg puede leer
    (change ``mezclar-video-e-imagenes``).

    A diferencia de una imagen, no hay forma de validar un video sin
    escribirlo a disco primero: FFmpeg no lee de memoria como Pillow. Se
    decodifica solo el primer segundo (``-t 1``) — alcanza para confirmar que
    el contenedor y el códec son legibles sin pagar el costo de un clip
    largo — y el archivo temporal se borra apenas termina, se haya validado
    o no.
    """
    if not datos:
        return False
    with tempfile.NamedTemporaryFile(suffix=".tmp", delete=False) as temporal:
        temporal.write(datos)
        ruta_temporal = Path(temporal.name)
    try:
        ejecutar_ffmpeg(["-i", str(ruta_temporal), "-t", "1", "-f", "null", "-"], timeout=10)
        return True
    except ErrorDeSistema:
        return False
    finally:
        ruta_temporal.unlink(missing_ok=True)
