"""Estado de trabajos de render en curso: snapshot inmutable, registro, cancelación.

Qué arregla esto respecto del boceto (changes ``trabajos-y-progreso`` +
``cancelacion-real``)
--------------------------------------------------------------------------------
El boceto anterior guardaba el progreso en un ``dict`` global (``trabajos =
{}``) mutado directamente desde el hilo de render mientras ``/api/progreso``
lo serializaba a JSON iterando ese mismo dict sin copiarlo. Eso es
``RuntimeError: dictionary changed size during iteration`` esperando a pasar:
alcanza con que el hilo de render escriba una clave nueva (o borre una vieja)
mientras el hilo de la request está en medio de un ``for``/``json.dumps``
sobre el mismo objeto. Y "Cancelar" solo dejaba de actualizar un contador: no
había ninguna referencia al proceso de FFmpeg ni forma de pedirle que pare.

La solución de los dos problemas es el mismo diseño:

1. **Snapshot inmutable bajo lock** (:class:`SnapshotDeTrabajo`): toda lectura
   del estado de un trabajo —para JSON, para SSE— pasa por
   :meth:`EstadoDeTrabajo.snapshot`, que copia los campos a un
   ``@dataclass(frozen=True)`` **con el lock sostenido** y nunca expone el
   objeto mutable de adentro. No hay iteración posible sobre algo que otro
   hilo está escribiendo: la sección crítica es solo la copia, unas pocas
   asignaciones, y termina antes de que el lock se suelte.
2. **Cancelación cooperativa real** (:attr:`EstadoDeTrabajo.cancelar`, un
   ``threading.Event``): se lo pasa tal cual a
   :func:`kota.core.render.renderizar`, que lo chequea entre tomas (ver su
   docstring para la decisión de "entre tomas" vs. "mata el proceso en
   curso"). ``POST /cancelar`` en la API solo hace ``.set()``; quien de
   verdad deja de trabajar es el hilo de render, que lo ve en su próximo
   chequeo.

Este módulo es HTTP-adjacent pero no depende de Flask: registra trabajos y
orquesta el render de un proyecto contra ``kota.core`` y ``kota.providers``.
:mod:`kota.api.app` solo arma las rutas alrededor de esto.
"""

from __future__ import annotations

import json
import threading
import time
from collections.abc import Iterator
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

from kota.cli import armar_narracion
from kota.core.errores import ErrorDeUsuario, KotaError
from kota.core.esquema import Proyecto
from kota.core.imagenes import emparejar_por_numero, listar_imagenes
from kota.core.plan_de_render import FPS_POR_DEFECTO, construir_plan_de_render
from kota.core.proyecto import cargar, carpeta_de_proyecto
from kota.core.registro import obtener_logger
from kota.core.render import (
    AjustesDeMovimiento,
    AjustesDeSonido,
    AjustesDeSubtitulos,
    AjustesDeTextura,
    renderizar,
)
from kota.core.rutas import carpeta_de_sonidos_generados
from kota.core.subtitulos_ass import ALTO_16_9, ANCHO_16_9
from kota.estilos.catalogo import obtener_preset
from kota.estilos.interprete import aplicar_preset_a_ajustes_de_render
from kota.providers.base import PalabraConTiempo, ProveedorDeVoz
from kota.providers.cache import sintetizar_con_cache
from kota.providers.tiempos import repartir_palabras_por_silabas

logger = obtener_logger(__name__)

LIMITE_DE_TRABAJOS_CONCURRENTES_POR_DEFECTO = 2
"""Cuántos renders pueden correr **en simultáneo**, sin importar el proyecto.
El boceto no tenía ningún límite: nada impedía lanzar N renders a la vez y
saturar la máquina. El límite es global (no por proyecto) porque el recurso
que se agota —CPU/FFmpeg— también lo es."""

TTL_TRABAJO_TERMINADO_SEGUNDOS = 60.0 * 60.0
"""Cuánto se conserva un trabajo terminado (completado, cancelado o con
error) en el registro antes de poder purgarse. Una hora alcanza para que el
cliente HTTP termine de leer el resultado final; sin este TTL el registro
crece sin límite mientras el proceso siga corriendo (otro hueco real del
boceto)."""

_NOMBRE_CARPETA_DE_IMAGENES = "imagenes"
_NOMBRE_CARPETA_DE_SALIDA = "salida"
_NOMBRE_ARCHIVO_DE_VIDEO = "video.mp4"
_NOMBRE_CARPETA_DE_TRABAJO = "trabajo"


class FaseDeTrabajo(StrEnum):
    """Fase de un trabajo de render. ``str`` para que serialice a JSON tal cual."""

    EN_CURSO = "en_curso"
    COMPLETADO = "completado"
    CANCELADO = "cancelado"
    ERROR = "error"


_FASES_TERMINALES = frozenset(
    {FaseDeTrabajo.COMPLETADO, FaseDeTrabajo.CANCELADO, FaseDeTrabajo.ERROR}
)


@dataclass(frozen=True)
class SnapshotDeTrabajo:
    """Copia inmutable y consistente del estado de un trabajo en un instante.

    Es lo único que sale de :class:`EstadoDeTrabajo`: nadie de afuera lee ni
    itera el estado mutable directamente (ver el docstring del módulo).
    """

    id_proyecto: str
    fase: FaseDeTrabajo
    porcentaje: float
    mensaje: str
    error: str | None
    resultado: str | None
    actualizado: float

    def a_json(self) -> dict[str, object]:
        """Forma que ven los clientes HTTP (``/crear``, ``/progreso``, SSE)."""
        return {
            "id_proyecto": self.id_proyecto,
            "fase": self.fase.value,
            "porcentaje": self.porcentaje,
            "mensaje": self.mensaje,
            "error": self.error,
            "resultado": self.resultado,
        }


class EstadoDeTrabajo:
    """Estado mutable de un render en curso, con su propio lock y su propio evento de cancelación.

    Todo acceso a los campos internos pasa por un método que toma
    ``self._lock``; no hay atributo público mutable que un lector pueda leer
    sin él. :meth:`snapshot` es la única forma de leer el estado desde afuera.
    """

    def __init__(self, id_proyecto: str) -> None:
        self._lock = threading.Lock()
        self.id_proyecto = id_proyecto
        self.cancelar = threading.Event()
        self._fase = FaseDeTrabajo.EN_CURSO
        self._porcentaje = 0.0
        self._mensaje = "Arrancando..."
        self._error: str | None = None
        self._resultado: str | None = None
        self._actualizado = time.monotonic()

    def actualizar(self, *, porcentaje: float | None = None, mensaje: str | None = None) -> None:
        """Actualiza el progreso mientras el trabajo sigue en curso (desde el hilo de render)."""
        with self._lock:
            if porcentaje is not None:
                self._porcentaje = porcentaje
            if mensaje is not None:
                self._mensaje = mensaje
            self._actualizado = time.monotonic()

    def marcar_completado(self, resultado: Path) -> None:
        with self._lock:
            self._fase = FaseDeTrabajo.COMPLETADO
            self._porcentaje = 100.0
            self._mensaje = "Listo."
            self._resultado = str(resultado)
            self._actualizado = time.monotonic()

    def marcar_cancelado(self) -> None:
        with self._lock:
            self._fase = FaseDeTrabajo.CANCELADO
            self._mensaje = "Cancelado."
            self._actualizado = time.monotonic()

    def marcar_error(self, mensaje: str) -> None:
        with self._lock:
            self._fase = FaseDeTrabajo.ERROR
            self._error = mensaje
            self._mensaje = "Error."
            self._actualizado = time.monotonic()

    def snapshot(self) -> SnapshotDeTrabajo:
        """Copia consistente del estado, tomada con el lock sostenido.

        Esta es la línea que arregla el bug real del boceto: todos los campos
        se leen y se empaquetan en un objeto nuevo e inmutable **dentro** de
        la sección crítica, así que no existe un instante en el que un lector
        vea una mezcla de un ``actualizar()``/``marcar_*`` a medio aplicar.
        """
        with self._lock:
            return SnapshotDeTrabajo(
                id_proyecto=self.id_proyecto,
                fase=self._fase,
                porcentaje=self._porcentaje,
                mensaje=self._mensaje,
                error=self._error,
                resultado=self._resultado,
                actualizado=self._actualizado,
            )

    def terminado(self) -> bool:
        with self._lock:
            return self._fase in _FASES_TERMINALES


class RegistroDeTrabajos:
    """Registro de trabajos en curso, protegido por su propio lock.

    No es un singleton de módulo: :func:`kota.api.app.crear_app` crea uno por
    instancia de app (mismo criterio que el resto de ``app.py`` — ver su
    docstring —, para que los tests no se pisen entre sí).
    """

    def __init__(
        self, *, limite_concurrentes: int = LIMITE_DE_TRABAJOS_CONCURRENTES_POR_DEFECTO
    ) -> None:
        self._lock = threading.Lock()
        self._trabajos: dict[str, EstadoDeTrabajo] = {}
        self.limite_concurrentes = limite_concurrentes

    def crear(self, id_proyecto: str) -> EstadoDeTrabajo:
        """Registra un trabajo nuevo para ``id_proyecto``, o rechaza si no corresponde.

        Purga los trabajos vencidos primero, para que no cuenten contra el
        límite de concurrencia.

        Levanta:
            ErrorDeUsuario: con ``codigo="render_en_curso"`` si ``id_proyecto``
                ya tiene un trabajo sin terminar; con
                ``codigo="limite_de_trabajos_alcanzado"`` si ya hay
                :attr:`limite_concurrentes` trabajos en curso (de cualquier
                proyecto).
        """
        with self._lock:
            self._purgar_vencidos_sin_lock()

            existente = self._trabajos.get(id_proyecto)
            if existente is not None and not existente.terminado():
                raise ErrorDeUsuario(
                    "Este proyecto ya tiene un render en curso (o terminando de "
                    "cancelarse). Esperá a que termine para crear uno nuevo — "
                    "suele tardar solo unos segundos más.",
                    codigo="render_en_curso",
                )

            en_curso = sum(1 for trabajo in self._trabajos.values() if not trabajo.terminado())
            if en_curso >= self.limite_concurrentes:
                raise ErrorDeUsuario(
                    "Hay demasiados renders en curso; esperá a que termine alguno "
                    "e intentá de nuevo.",
                    codigo="limite_de_trabajos_alcanzado",
                )

            trabajo = EstadoDeTrabajo(id_proyecto)
            self._trabajos[id_proyecto] = trabajo
            return trabajo

    def obtener(self, id_proyecto: str) -> EstadoDeTrabajo | None:
        with self._lock:
            return self._trabajos.get(id_proyecto)

    def purgar_vencidos(
        self, *, ttl: float = TTL_TRABAJO_TERMINADO_SEGUNDOS, ahora: float | None = None
    ) -> int:
        """Quita del registro los trabajos terminados hace más de ``ttl`` segundos.

        Devuelve cuántos se purgaron. ``ahora`` es un test seam (``None`` usa
        ``time.monotonic()``).
        """
        with self._lock:
            return self._purgar_vencidos_sin_lock(ttl=ttl, ahora=ahora)

    def _purgar_vencidos_sin_lock(
        self, *, ttl: float = TTL_TRABAJO_TERMINADO_SEGUNDOS, ahora: float | None = None
    ) -> int:
        ahora = time.monotonic() if ahora is None else ahora
        vencidos = [
            id_proyecto
            for id_proyecto, trabajo in self._trabajos.items()
            if trabajo.terminado() and (ahora - trabajo.snapshot().actualizado) > ttl
        ]
        for id_proyecto in vencidos:
            del self._trabajos[id_proyecto]
        return len(vencidos)


def eventos_de_progreso(trabajo: EstadoDeTrabajo, *, intervalo: float = 1.0) -> Iterator[str]:
    """Generador de eventos SSE (``text/event-stream``) del progreso de ``trabajo``.

    Manda un evento cada vez que el snapshot cambia (o, como mucho, cada
    ``intervalo`` segundos mientras no cambie) y cierra el stream apenas el
    trabajo llega a una fase terminal — reemplaza el polling del boceto.
    Es un generador puro sobre :class:`EstadoDeTrabajo`, sin nada de Flask:
    un test puede iterarlo directamente (``list(eventos_de_progreso(...))``)
    sin un cliente SSE real.
    """
    anterior: str | None = None
    while True:
        snapshot = trabajo.snapshot()
        payload = snapshot.a_json()
        serializado = _serializar(payload)
        if serializado != anterior:
            yield f"data: {serializado}\n\n"
            anterior = serializado
        if snapshot.fase in _FASES_TERMINALES:
            return
        time.sleep(intervalo)


def _serializar(payload: dict[str, object]) -> str:
    return json.dumps(payload, ensure_ascii=False, sort_keys=True)


def ejecutar_render_en_hilo(
    id_proyecto: str,
    trabajo: EstadoDeTrabajo,
    proveedor: ProveedorDeVoz,
    *,
    fps: int = FPS_POR_DEFECTO,
    ancho: int = ANCHO_16_9,
    alto: int = ALTO_16_9,
    musica: Path | None = None,
) -> None:
    """Cuerpo del hilo de background que lanza ``POST /crear``.

    Sintetiza voz, arma el plan y renderiza, actualizando ``trabajo`` a
    medida que avanza. Nunca deja escapar una excepción (correría sin
    supervisión en un ``threading.Thread``): todo error, esperado o no,
    termina en :meth:`EstadoDeTrabajo.marcar_error` o
    :meth:`EstadoDeTrabajo.marcar_cancelado`.
    """
    try:
        proyecto: Proyecto = cargar(id_proyecto)
        carpeta = carpeta_de_proyecto(id_proyecto)

        # Preset elegido (change `conectar-presets`, extendido en
        # `doodle-textura-y-subtitulos` y `doodle-sonidos`): `preset_id is
        # None` es "sin preset" y deja los cuatro ajustes en `None`, que son
        # exactamente los defaults de `render.renderizar` (zoom suave,
        # subtítulos con fuente del sistema sin resaltar, sin textura, sin
        # SFX — sin cambios de comportamiento respecto de antes de estos
        # changes).
        ajustes_de_movimiento: AjustesDeMovimiento | None = None
        ajustes_de_subtitulos: AjustesDeSubtitulos | None = None
        ajustes_de_textura: AjustesDeTextura | None = None
        ajustes_de_sonido: AjustesDeSonido | None = None
        if proyecto.preset_id is not None:
            preset = obtener_preset(proyecto.preset_id)
            ajustes_del_preset = aplicar_preset_a_ajustes_de_render(preset)
            ajustes_de_movimiento = ajustes_del_preset.movimiento
            ajustes_de_subtitulos = ajustes_del_preset.subtitulos
            ajustes_de_textura = ajustes_del_preset.textura
            ajustes_de_sonido = ajustes_del_preset.sonido

        trabajo.actualizar(porcentaje=2.0, mensaje="Emparejando imágenes...")
        emparejamiento = emparejar_por_numero(
            proyecto.escenas, listar_imagenes(carpeta / _NOMBRE_CARPETA_DE_IMAGENES)
        )

        duraciones: list[float] = []
        palabras_por_escena: list[list[PalabraConTiempo]] = []
        audios: list[Path] = []
        total_escenas = len(proyecto.escenas)
        for posicion, escena in enumerate(proyecto.escenas, start=1):
            if trabajo.cancelar.is_set():
                trabajo.marcar_cancelado()
                return
            trabajo.actualizar(
                porcentaje=2.0 + 38.0 * posicion / max(total_escenas, 1),
                mensaje=f"Sintetizando voz... {posicion}/{total_escenas}",
            )
            resultado = sintetizar_con_cache(proveedor, escena.texto, carpeta_del_proyecto=carpeta)
            palabras = resultado.palabras
            if palabras is None:
                palabras = repartir_palabras_por_silabas(escena.texto, 0.0, resultado.duracion)
            duraciones.append(resultado.duracion)
            palabras_por_escena.append(palabras)
            audios.append(resultado.ruta)

        plan = construir_plan_de_render(
            proyecto.escenas,
            duraciones,
            palabras_por_escena,
            imagenes=emparejamiento.por_escena,
            fps=fps,
        )

        if trabajo.cancelar.is_set():
            trabajo.marcar_cancelado()
            return

        trabajo.actualizar(porcentaje=42.0, mensaje="Armando la narración...")
        # `armar_narracion` es de `kota.cli`, pero es la lógica pura de unir el
        # audio por escena (sin nada del modo "carpeta local"): reusarla acá
        # evita reimplementar el mismo `atrim`/`apad`/concat en la API.
        narracion = armar_narracion(plan, audios, carpeta)

        total_tomas = len(plan.tomas)

        def _avisar_progreso(hechas: int, total: int) -> None:
            porcentaje = 45.0 + 50.0 * hechas / max(total, 1)
            trabajo.actualizar(
                porcentaje=porcentaje, mensaje=f"Renderizando... {hechas}/{total} toma(s)"
            )

        trabajo.actualizar(porcentaje=45.0, mensaje=f"Renderizando {total_tomas} toma(s)...")
        destino = carpeta / _NOMBRE_CARPETA_DE_SALIDA / _NOMBRE_ARCHIVO_DE_VIDEO
        renderizar(
            plan,
            carpeta / _NOMBRE_CARPETA_DE_TRABAJO,
            destino,
            narracion=narracion,
            musica=musica,
            ancho=ancho,
            alto=alto,
            avisar_progreso=_avisar_progreso,
            cancelar=trabajo.cancelar,
            ajustes_de_movimiento=ajustes_de_movimiento,
            ajustes_de_subtitulos=ajustes_de_subtitulos,
            ajustes_de_textura=ajustes_de_textura,
            ajustes_de_sonido=ajustes_de_sonido,
            carpeta_de_sonidos=carpeta_de_sonidos_generados(),
        )

        trabajo.marcar_completado(destino)

    except KotaError as error:
        if error.codigo == "render_cancelado":
            trabajo.marcar_cancelado()
        else:
            logger.warning("Render de %s terminó con error: %s", id_proyecto, error)
            trabajo.marcar_error(str(error))
    except Exception:  # noqa: BLE001 - último recorrido: nunca dejar el hilo sin supervisión
        logger.exception("Error inesperado renderizando el proyecto %s.", id_proyecto)
        trabajo.marcar_error("Ocurrió un error interno renderizando el video.")
