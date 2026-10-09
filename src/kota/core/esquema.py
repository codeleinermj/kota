"""Esquema versionado de proyecto (v2) y mecanismo de migración registrada.

Decisión de diseño (change ``core-proyecto-y-esquema``, D3-D6 en la propuesta)
--------------------------------------------------------------------------------
``Proyecto`` es un ``pydantic.BaseModel`` con ``extra="forbid"``: un campo
desconocido es un error, no algo a ignorar en silencio. Es seguro porque
existe el guard de versión futura (:func:`migrar`): un JSON de una Kota más
nueva se rechaza por ``schema_version`` antes de que Pydantic se queje de un
campo que no conoce.

Validación del id (``[0-9a-f]{8}``, D6): es la barrera contra path traversal
heredada del boceto. :func:`validar_id` levanta ``ErrorDeUsuario`` — no
``ValueError`` ni ``AssertionError`` — a propósito: Pydantic v2 solo atrapa
``ValueError``/``TypeError``/``AssertionError`` dentro de un validador y los
envuelve en un ``ValidationError`` genérico; cualquier otra excepción se
propaga tal cual. Usar ``ErrorDeUsuario`` (que no es ninguna de esas tres)
hace que construir ``Proyecto(id=<inválido>, ...)`` levante *directamente*
``ErrorDeUsuario(codigo="id_de_proyecto_invalido")``, en vez de un
``ValidationError`` de Pydantic que un caller tendría que desempacar. El
validador corre en modo ``before`` para interceptar el valor crudo (incluido
``None`` o un tipo que no sea ``str``) antes de que Pydantic intente
coercionarlo.

Migración (D5): :func:`migrar` lee ``datos["schema_version"]`` y aplica en
cadena las funciones registradas con :func:`registrar_migracion` (una por
versión de *origen*) hasta ``version_objetivo`` (por defecto,
``SCHEMA_VERSION``). Cada migración recibe y devuelve un ``dict`` crudo,
nunca un modelo — el modelo siempre representa la versión *actual*, así que
expresar una migración en términos de él se rompería en cuanto el modelo
volviera a cambiar. ``migrar()`` acepta un registro y una versión objetivo
inyectables para que los tests ejerciten el mecanismo real sin mutar el
registro global del proceso.

Qué agrega v2 (change ``core-guion-y-escenas``, D10 en la propuesta)
--------------------------------------------------------------------------------
Cuatro campos de dominio, **todos con default**, más el modelo :class:`Escena`:

- ``guion: str = ""`` — el texto original, crudo, con títulos, negritas e
  indicaciones. Es la fuente de verdad: las escenas son derivadas y se
  pueden recalcular, pero el guion no se puede reconstruir desde las
  escenas (la limpieza es destructiva).
- ``segundos_por_imagen: float = 3.0`` — ``0 < x <= 60``. Se persiste porque
  es lo que hace comparables dos divisiones: re-dividir con otro valor da
  otra cantidad de escenas.
- ``escenas: list[Escena] = []`` — numeradas ``1..n``, consecutivas y sin
  huecos (invariante de modelo, ``escenas_mal_numeradas``). Un hueco o un
  desorden rompería en silencio el emparejamiento por número con las
  imágenes, así que se rechaza en el borde del modelo y no más adentro.
- ``pedido_generado_en: datetime | None = None`` — marca de "división
  congelada": con el pedido de prompts ya generado, re-dividir distinto
  desalinea las imágenes que el usuario ya bajó.

Que todos los campos tengan default es lo que permite que
:mod:`kota.core.proyecto` no cambie ni una línea: ``crear()`` sigue
construyendo un ``Proyecto`` válido sin mencionarlos y ``cargar()`` ya
migra con backup.

Gotcha: :data:`SEGUNDOS_POR_IMAGEN_POR_DEFECTO` vive **acá** y no en
:mod:`kota.core.guion`, que es donde está el resto de las constantes de la
heurística de división. El motivo es un ciclo de imports: ``guion.py``
necesita :class:`Escena` de este módulo, así que si el default del campo
viviera en ``guion.py``, ``esquema.py`` tendría que importarlo de vuelta.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from kota.core.errores import ErrorDeSistema, ErrorDeUsuario

SCHEMA_VERSION = 5

SEGUNDOS_POR_IMAGEN_POR_DEFECTO = 3.0
"""Segundos de narración que cubre cada imagen (y por lo tanto cada escena).

Vive en este módulo, y no junto al resto de las constantes de la heurística
en :mod:`kota.core.guion`, para no crear un ciclo de imports (ver el
docstring de módulo).
"""

_MAXIMO_SEGUNDOS_POR_IMAGEN = 60.0

_PATRON_ID = re.compile(r"[0-9a-f]{8}")

Migracion = Callable[[dict], dict]
RegistroDeMigraciones = dict[int, Migracion]

_MIGRACIONES: RegistroDeMigraciones = {}


def registrar_migracion(*, desde: int) -> Callable[[Migracion], Migracion]:
    """Registra, en el registro global del proceso, una migración ``dict -> dict``.

    ``desde`` es la versión de origen que la función sabe migrar (a la
    siguiente versión en la cadena). Para tests, usar el parámetro
    ``migraciones=`` de :func:`migrar` en vez de mutar este registro global.
    """

    def decorador(funcion: Migracion) -> Migracion:
        _MIGRACIONES[desde] = funcion
        return funcion

    return decorador


def validar_id(id_proyecto: object) -> str:
    """Valida que ``id_proyecto`` matchee exactamente ``[0-9a-f]{8}``.

    Acepta cualquier tipo (no solo ``str``): un id que no sea ``str`` (por
    ejemplo ``None``) también es inválido. Nunca construye ninguna ruta.

    Levanta:
        ErrorDeUsuario: con ``codigo="id_de_proyecto_invalido"`` si no
            matchea (incluye ``None``, vacío, longitud incorrecta,
            mayúsculas, caracteres no hexadecimales o intentos de path
            traversal como ``"../etc"``).
    """
    if not isinstance(id_proyecto, str) or not _PATRON_ID.fullmatch(id_proyecto):
        raise ErrorDeUsuario(
            "El identificador del proyecto no es válido.",
            codigo="id_de_proyecto_invalido",
        )
    return id_proyecto


def _validar_nombre(nombre: object) -> str:
    """Valida que ``nombre`` sea un texto no vacío después de ``strip()``."""
    if not isinstance(nombre, str) or not nombre.strip():
        raise ErrorDeUsuario(
            "El nombre del proyecto no puede estar vacío.",
            codigo="nombre_de_proyecto_invalido",
        )
    return nombre


def _validar_numero_de_escena(valor: object) -> int:
    """Valida que ``valor`` sea un entero mayor o igual a 1."""
    if isinstance(valor, bool) or not isinstance(valor, int) or valor < 1:
        raise ErrorDeUsuario(
            "El número de escena tiene que ser 1 o mayor.",
            codigo="numero_de_escena_invalido",
        )
    return valor


def _validar_texto_de_escena(valor: object) -> str:
    """Valida que ``valor`` sea un texto no vacío después de ``strip()``."""
    if not isinstance(valor, str) or not valor.strip():
        raise ErrorDeUsuario(
            "El texto de una escena no puede estar vacío.",
            codigo="texto_de_escena_invalido",
        )
    return valor


def _validar_segundos_por_imagen(valor: object) -> float:
    """Valida que ``valor`` sea un número en ``(0, 60]``."""
    if isinstance(valor, bool) or not isinstance(valor, int | float):
        raise ErrorDeUsuario(
            "Los segundos por imagen tienen que ser un número mayor que 0 y hasta 60.",
            codigo="segundos_por_imagen_invalido",
        )
    numero = float(valor)
    if not 0 < numero <= _MAXIMO_SEGUNDOS_POR_IMAGEN:
        raise ErrorDeUsuario(
            "Los segundos por imagen tienen que ser un número mayor que 0 y hasta 60.",
            codigo="segundos_por_imagen_invalido",
        )
    return numero


class Escena(BaseModel):
    """Una escena: un trozo de narración con su número y su capítulo opcional.

    El ``numero`` es la identidad de la escena y el contrato con todo lo que
    viene después: es el número que el pedido de prompts usa para numerar
    las líneas, el que el usuario deja en el nombre del archivo de imagen, y
    el que amarra imagen y narración sin depender de la posición en la lista.

    ``capitulo`` solo está seteado en la **primera** escena de cada capítulo
    (el texto de un título ``#`` del guion); en las demás es ``None``. Tener
    el título en la escena donde arranca el capítulo, y no en una lista
    aparte, deja una sola fuente de verdad que no se puede desincronizar al
    re-dividir el guion.
    """

    model_config = ConfigDict(extra="forbid")

    numero: int
    texto: str
    capitulo: str | None = None
    grupo_de_sintesis: int | None = None
    """Id del bloque de párrafo que agrupa esta escena con sus vecinas
    (change ``narracion-fluida-por-parrafo``). Escenas consecutivas con el
    mismo id se narran de un tirón, en una sola pasada, en vez de una por
    una. ``None`` es "sin agrupar": cada escena se narra por separado, el
    comportamiento de siempre — es el valor de cualquier escena migrada
    desde una versión anterior de Kota, o construida a mano sin pasar por
    la división del guion."""

    @field_validator("numero", mode="before")
    @classmethod
    def _validar_campo_numero(cls, valor: object) -> int:
        return _validar_numero_de_escena(valor)

    @field_validator("texto", mode="before")
    @classmethod
    def _validar_campo_texto(cls, valor: object) -> str:
        return _validar_texto_de_escena(valor)


class Proyecto(BaseModel):
    """Esquema v5 del proyecto: el esqueleto de v1 más guion/escenas (v2),
    preset de edición (v3), voz de la narración (v4) y agrupación de
    escenas para narración continua (v5).

    Cada versión no asume que es la forma final — asume que hay migración.
    Los campos de v1 (``schema_version``, ``id``, ``nombre``, ``creado``) no
    cambian; todos los campos agregados después tienen default, así que un
    proyecto recién creado es válido sin mencionarlos.
    """

    model_config = ConfigDict(extra="forbid")

    schema_version: int
    id: str
    nombre: str
    creado: datetime
    guion: str = ""
    segundos_por_imagen: float = SEGUNDOS_POR_IMAGEN_POR_DEFECTO
    escenas: list[Escena] = Field(default_factory=list)
    pedido_generado_en: datetime | None = None
    preset_id: str | None = None
    """Id del preset elegido (change ``conectar-presets``), o ``None`` (sin
    preset: el render usa "zoom suave" sin ajustes, el comportamiento de
    siempre). No se valida acá que ``preset_id`` exista en
    :mod:`kota.estilos.catalogo`: ``esquema`` no puede importar ``estilos``
    sin invertir la dirección de dependencia que ``core`` respeta (ver
    ``tests/test_import_smoke.py::DEPENDENCIAS_PERMITIDAS``), así que esa
    validación vive en la capa que sí conoce ambos —
    ``POST /api/proyectos/<id>/preset`` en :mod:`kota.api.app`— justo antes
    de llamar a :func:`kota.core.proyecto.guardar`."""
    voz_id: str | None = None
    """Id de la voz elegida (change ``proyecto-voz-id-v4``, plan de
    pulido), o ``None`` (sin elegir: cada proveedor usa su propia voz por
    defecto — el comportamiento de siempre). Mismo criterio que
    ``preset_id``: no se valida acá contra el catálogo de voces (este módulo
    no conoce la capa de proveedores — respeta la misma frontera que ya
    protege ``preset_id`` frente al catálogo de estilos) — y a propósito
    **tampoco** se bloquea el guardado si el catálogo nunca se pudo poblar
    (sin red, sin caché): es texto libre para quien sintetiza la voz, así
    que una voz "inválida" recién se nota al renderizar, con un error claro
    — no al guardar la elección. Deliberadamente **no** vive en ``Preset``:
    la voz es narración, no estilo de edición (movimiento, subtítulos,
    textura, sonidos) — la misma separación que ya se mantiene en toda la
    Fase 3."""

    @field_validator("id", mode="before")
    @classmethod
    def _validar_campo_id(cls, valor: object) -> str:
        return validar_id(valor)

    @field_validator("nombre", mode="before")
    @classmethod
    def _validar_campo_nombre(cls, valor: object) -> str:
        return _validar_nombre(valor)

    @field_validator("segundos_por_imagen", mode="before")
    @classmethod
    def _validar_campo_segundos_por_imagen(cls, valor: object) -> float:
        return _validar_segundos_por_imagen(valor)

    @model_validator(mode="after")
    def _validar_numeracion_de_escenas(self) -> Proyecto:
        """Exige que los números de escena sean exactamente ``[1, 2, …, n]``.

        Un hueco o un desorden rompe en silencio el emparejamiento por
        número con las imágenes, así que se rechaza en el borde del modelo
        (acá) y no a mitad de un render.
        """
        numeros = [escena.numero for escena in self.escenas]
        if numeros != list(range(1, len(numeros) + 1)):
            raise ErrorDeUsuario(
                "Las escenas tienen que estar numeradas de 1 en adelante, sin huecos ni repetidas.",
                codigo="escenas_mal_numeradas",
            )
        return self


def migrar(
    datos: dict,
    *,
    migraciones: RegistroDeMigraciones | None = None,
    version_objetivo: int | None = None,
) -> dict:
    """Migra ``datos`` (dict crudo) hasta ``version_objetivo``.

    No muta ``datos``: trabaja siempre sobre una copia. Aplica en cadena las
    migraciones de ``migraciones`` (o, si no se pasa, el registro global
    poblado por :func:`registrar_migracion`) hasta alcanzar
    ``version_objetivo`` (o, si no se pasa, :data:`SCHEMA_VERSION`).

    Levanta:
        ErrorDeUsuario: con ``codigo="proyecto_de_version_futura"`` si
            ``datos["schema_version"]`` es mayor que el objetivo — es
            accionable ("actualizá Kota").
        ErrorDeSistema: con ``codigo="migracion_faltante"`` si una versión
            vieja no tiene migración registrada, o con
            ``codigo="migracion_sin_avance"`` si una migración registrada no
            sube la versión (evita un bucle infinito). Ambos son huecos del
            código, no algo que el usuario pueda resolver.
    """
    registro = migraciones if migraciones is not None else _MIGRACIONES
    objetivo = version_objetivo if version_objetivo is not None else SCHEMA_VERSION

    resultado = dict(datos)
    version_actual = resultado.get("schema_version")

    if not isinstance(version_actual, int):
        raise ErrorDeSistema(
            "El proyecto no tiene una versión de esquema reconocible.",
            codigo="migracion_faltante",
        )

    if version_actual > objetivo:
        raise ErrorDeUsuario(
            "Este proyecto fue creado con una versión más nueva de Kota. Actualizá Kota.",
            codigo="proyecto_de_version_futura",
        )

    while version_actual < objetivo:
        migracion = registro.get(version_actual)
        if migracion is None:
            raise ErrorDeSistema(
                f"Falta la migración de proyectos desde la versión {version_actual}.",
                codigo="migracion_faltante",
            )

        resultado = migracion(resultado)
        nueva_version = resultado.get("schema_version")
        if not isinstance(nueva_version, int) or nueva_version <= version_actual:
            raise ErrorDeSistema(
                f"La migración desde la versión {version_actual} no avanzó la versión del esquema.",
                codigo="migracion_sin_avance",
            )
        version_actual = nueva_version

    return resultado


@registrar_migracion(desde=1)
def _migrar_v1_a_v2(datos: dict) -> dict:
    """Migra un proyecto v1 a v2: los cuatro campos nuevos en su default.

    Un proyecto v1 no tiene guion todavía (v1 era solo el esqueleto), así
    que no hay nada que transformar: se agregan los campos de v2 vacíos y se
    sube la versión. Es la migración más aburrida posible, y eso es
    exactamente lo que se quería probar del mecanismo.
    """
    migrado = dict(datos)
    migrado["schema_version"] = 2
    migrado["guion"] = ""
    migrado["segundos_por_imagen"] = SEGUNDOS_POR_IMAGEN_POR_DEFECTO
    migrado["escenas"] = []
    migrado["pedido_generado_en"] = None
    return migrado


@registrar_migracion(desde=2)
def _migrar_v2_a_v3(datos: dict) -> dict:
    """Migra un proyecto v2 a v3: agrega ``preset_id=None`` (change ``conectar-presets``).

    ``None`` es "sin preset elegido": el mismo comportamiento de render que
    tenía cualquier proyecto v2 (zoom suave, sin ``ajustes_de_movimiento``),
    así que migrar no cambia nada observable hasta que alguien elija un
    preset explícitamente por la API.
    """
    migrado = dict(datos)
    migrado["schema_version"] = 3
    migrado["preset_id"] = None
    return migrado


@registrar_migracion(desde=3)
def _migrar_v3_a_v4(datos: dict) -> dict:
    """Migra un proyecto v3 a v4: agrega ``voz_id=None`` (change ``proyecto-voz-id-v4``).

    Misma "migración más aburrida posible" que ``_migrar_v2_a_v3``: ``None``
    es exactamente el comportamiento de render que ya tenía cualquier
    proyecto v3 (la voz por defecto de cada proveedor), así que migrar no
    cambia nada observable hasta que alguien elija una voz explícitamente.
    """
    migrado = dict(datos)
    migrado["schema_version"] = 4
    migrado["voz_id"] = None
    return migrado


@registrar_migracion(desde=4)
def _migrar_v4_a_v5(datos: dict) -> dict:
    """Migra un proyecto v4 a v5: agrega ``grupo_de_sintesis=None`` a cada escena
    (change ``narracion-fluida-por-parrafo``).

    ``None`` reproduce exactamente el render que ya tenía cualquier proyecto
    v4 (una narración por escena): la agrupación por párrafo solo existe
    para guiones divididos con la versión nueva de la división, y esa
    información no se puede reconstruir retroactivamente de un guion que ya
    estaba dividido.
    """
    migrado = dict(datos)
    migrado["schema_version"] = 5
    migrado["escenas"] = [
        {**escena, "grupo_de_sintesis": None} for escena in migrado.get("escenas", [])
    ]
    return migrado
