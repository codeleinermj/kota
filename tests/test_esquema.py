"""Tests de `kota.core.esquema`: modelos `Proyecto`/`Escena`, id y migración."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import pytest

from kota.core import esquema
from kota.core.errores import ErrorDeSistema, ErrorDeUsuario
from kota.core.esquema import (
    SCHEMA_VERSION,
    SEGUNDOS_POR_IMAGEN_POR_DEFECTO,
    Escena,
    Proyecto,
    migrar,
    validar_id,
)


def _proyecto(**extra: Any) -> Proyecto:
    """Construye un `Proyecto` válido, con los campos que el test no le importan fijos."""
    return Proyecto(
        schema_version=SCHEMA_VERSION,
        id="a1b2c3d4",
        nombre="Mi video",
        creado=datetime.now(UTC),
        **extra,
    )


def test_proyecto_valido_se_construye() -> None:
    proyecto = Proyecto(
        schema_version=SCHEMA_VERSION,
        id="a1b2c3d4",
        nombre="Mi video",
        creado=datetime.now(UTC),
    )

    assert proyecto.id == "a1b2c3d4"
    assert proyecto.schema_version == SCHEMA_VERSION
    assert proyecto.nombre == "Mi video"


def test_proyecto_rechaza_campo_desconocido() -> None:
    with pytest.raises(Exception, match="campo_extra|extra"):
        Proyecto(
            schema_version=SCHEMA_VERSION,
            id="a1b2c3d4",
            nombre="Mi video",
            creado=datetime.now(UTC),
            campo_extra="no debería existir",
        )


@pytest.mark.parametrize(
    "id_invalido",
    [
        "../etc",
        "../../etc/passwd",
        "a1b2c3d",  # 7 caracteres
        "a1b2c3d45",  # 9 caracteres
        "ZZZZZZZZ",  # mayúsculas
        "a1b2c3dg",  # 'g' no es hex
        "",
        None,
    ],
)
def test_validar_id_rechaza_ids_invalidos(id_invalido: object) -> None:
    with pytest.raises(ErrorDeUsuario) as excepcion:
        validar_id(id_invalido)

    assert excepcion.value.codigo == "id_de_proyecto_invalido"


def test_validar_id_acepta_hex_de_8_caracteres() -> None:
    assert validar_id("a1b2c3d4") == "a1b2c3d4"


@pytest.mark.parametrize(
    "id_invalido",
    ["../etc", "a1b2c3d", "a1b2c3d45", "ZZZZZZZZ", "a1b2c3dg", "", None],
)
def test_proyecto_con_id_invalido_levanta_error_de_usuario_sin_construir_ruta(
    id_invalido: object,
) -> None:
    with pytest.raises(ErrorDeUsuario) as excepcion:
        Proyecto(
            schema_version=SCHEMA_VERSION,
            id=id_invalido,
            nombre="Mi video",
            creado=datetime.now(UTC),
        )

    assert excepcion.value.codigo == "id_de_proyecto_invalido"


def test_proyecto_con_nombre_vacio_levanta_error_de_usuario() -> None:
    with pytest.raises(ErrorDeUsuario) as excepcion:
        Proyecto(
            schema_version=SCHEMA_VERSION,
            id="a1b2c3d4",
            nombre="   ",
            creado=datetime.now(UTC),
        )

    assert excepcion.value.codigo == "nombre_de_proyecto_invalido"


def test_registrar_migracion_registra_en_el_registro_global() -> None:
    respaldo = dict(esquema._MIGRACIONES)
    try:

        @esquema.registrar_migracion(desde=5)
        def _migracion_de_prueba(datos: dict) -> dict:
            return {**datos, "schema_version": 6}

        assert esquema._MIGRACIONES[5] is _migracion_de_prueba
    finally:
        esquema._MIGRACIONES.clear()
        esquema._MIGRACIONES.update(respaldo)


def test_migrar_v0_a_v1_ficticia_con_registro_inyectado() -> None:
    """Ejercita el mecanismo real de `migrar()` con un esquema v0 inventado.

    No es un esquema real de Kota (nunca existió una v0): solo prueba que
    el registro inyectado se usa en vez del global, y que la cadena de
    migración funciona.
    """

    def _v0_a_v1(datos: dict) -> dict:
        migrado = dict(datos)
        migrado["schema_version"] = 1
        migrado["nombre"] = migrado.pop("titulo")
        return migrado

    registro = {0: _v0_a_v1}
    datos_v0 = {"schema_version": 0, "id": "a1b2c3d4", "titulo": "Video viejo"}

    migrado = migrar(datos_v0, migraciones=registro, version_objetivo=1)

    assert migrado == {
        "schema_version": 1,
        "id": "a1b2c3d4",
        "nombre": "Video viejo",
    }
    # No muta el dict original.
    assert datos_v0 == {"schema_version": 0, "id": "a1b2c3d4", "titulo": "Video viejo"}


def test_migrar_no_muta_el_registro_global() -> None:
    respaldo = dict(esquema._MIGRACIONES)
    registro_local = {0: lambda datos: {**datos, "schema_version": 1}}

    migrar({"schema_version": 0}, migraciones=registro_local, version_objetivo=1)

    assert respaldo == esquema._MIGRACIONES


def test_migrar_version_igual_a_la_actual_no_hace_nada() -> None:
    datos = {"schema_version": 1, "id": "a1b2c3d4"}

    migrado = migrar(datos, migraciones={}, version_objetivo=1)

    assert migrado == datos


def test_migrar_version_futura_levanta_error_de_usuario() -> None:
    datos = {"schema_version": 99, "id": "a1b2c3d4"}

    with pytest.raises(ErrorDeUsuario) as excepcion:
        migrar(datos, migraciones={}, version_objetivo=SCHEMA_VERSION)

    assert excepcion.value.codigo == "proyecto_de_version_futura"


def test_migrar_version_vieja_sin_migracion_registrada_levanta_error_de_sistema() -> None:
    datos = {"schema_version": 0, "id": "a1b2c3d4"}

    with pytest.raises(ErrorDeSistema) as excepcion:
        migrar(datos, migraciones={}, version_objetivo=1)

    assert excepcion.value.codigo == "migracion_faltante"


def test_migrar_migracion_que_no_avanza_version_levanta_error_de_sistema() -> None:
    def _migracion_rota(datos: dict) -> dict:
        return dict(datos)  # no cambia schema_version -> bucle evitado por el guard

    registro = {0: _migracion_rota}
    datos = {"schema_version": 0, "id": "a1b2c3d4"}

    with pytest.raises(ErrorDeSistema) as excepcion:
        migrar(datos, migraciones=registro, version_objetivo=1)

    assert excepcion.value.codigo == "migracion_sin_avance"


# --- v2: modelo `Escena` -----------------------------------------------------


def test_escena_valida_se_construye() -> None:
    escena = Escena(numero=1, texto="Hoy vamos a ver tres trucos.")

    assert escena.numero == 1
    assert escena.texto == "Hoy vamos a ver tres trucos."
    assert escena.capitulo is None


def test_escena_conserva_el_capitulo_cuando_se_pasa() -> None:
    escena = Escena(numero=1, texto="Arranca el video.", capitulo="Introducción")

    assert escena.capitulo == "Introducción"


@pytest.mark.parametrize("numero_invalido", [0, -1, -10, None, "1", 1.5, True])
def test_escena_con_numero_invalido_levanta_error_de_usuario(numero_invalido: object) -> None:
    with pytest.raises(ErrorDeUsuario) as excepcion:
        Escena(numero=numero_invalido, texto="Texto válido.")

    assert excepcion.value.codigo == "numero_de_escena_invalido"


@pytest.mark.parametrize("texto_invalido", ["", "   ", "\n\t ", None, 7])
def test_escena_con_texto_invalido_levanta_error_de_usuario(texto_invalido: object) -> None:
    with pytest.raises(ErrorDeUsuario) as excepcion:
        Escena(numero=1, texto=texto_invalido)

    assert excepcion.value.codigo == "texto_de_escena_invalido"


def test_escena_rechaza_campo_desconocido() -> None:
    with pytest.raises(Exception, match="duracion|extra"):
        Escena(numero=1, texto="Texto válido.", duracion=3.0)


# --- v2: campos nuevos de `Proyecto` -----------------------------------------


def test_proyecto_v2_con_escenas_validas_se_construye() -> None:
    proyecto = _proyecto(
        guion="# Introducción\nHoy vamos a ver tres trucos.",
        segundos_por_imagen=4.0,
        escenas=[
            Escena(numero=1, texto="Hoy vamos a ver tres trucos.", capitulo="Introducción"),
            Escena(numero=2, texto="El primero es el más simple."),
        ],
    )

    assert [escena.numero for escena in proyecto.escenas] == [1, 2]
    assert proyecto.escenas[0].capitulo == "Introducción"
    assert proyecto.segundos_por_imagen == 4.0
    assert proyecto.pedido_generado_en is None


@pytest.mark.parametrize("numeros", [[1, 3], [2], [1, 1], [2, 1], [1, 2, 4]])
def test_proyecto_con_escenas_mal_numeradas_levanta_error_de_usuario(numeros: list[int]) -> None:
    """Hueco, arranque en 2, repetidas y desordenadas: todas rechazadas en el borde."""
    escenas = [{"numero": numero, "texto": f"Escena {numero}."} for numero in numeros]

    with pytest.raises(ErrorDeUsuario) as excepcion:
        _proyecto(escenas=escenas)

    assert excepcion.value.codigo == "escenas_mal_numeradas"


@pytest.mark.parametrize("valor_invalido", [0, -1, -0.5, 61, 1000, None, "3.0"])
def test_proyecto_con_segundos_por_imagen_invalido_levanta_error_de_usuario(
    valor_invalido: object,
) -> None:
    with pytest.raises(ErrorDeUsuario) as excepcion:
        _proyecto(segundos_por_imagen=valor_invalido)

    assert excepcion.value.codigo == "segundos_por_imagen_invalido"


@pytest.mark.parametrize("valor_valido", [0.5, 3.0, 3, 60, 60.0])
def test_proyecto_acepta_segundos_por_imagen_en_rango(valor_valido: float) -> None:
    proyecto = _proyecto(segundos_por_imagen=valor_valido)

    assert proyecto.segundos_por_imagen == float(valor_valido)


def test_proyecto_solo_con_campos_de_v1_obtiene_los_defaults_de_v2() -> None:
    """Es exactamente lo que hace `proyecto.crear()`, que no se toca en este change."""
    proyecto = _proyecto()

    assert proyecto.guion == ""
    assert proyecto.escenas == []
    assert proyecto.segundos_por_imagen == SEGUNDOS_POR_IMAGEN_POR_DEFECTO
    assert proyecto.pedido_generado_en is None


# --- v2: migración 1 -> 2 ----------------------------------------------------


def test_schema_version_es_5() -> None:
    assert SCHEMA_VERSION == 5


def test_migracion_1_a_2_esta_registrada_en_el_registro_global() -> None:
    assert 1 in esquema._MIGRACIONES


def test_migrar_fixture_v1_da_v5_con_todos_los_defaults(proyecto_v1_datos: dict) -> None:
    """`migrar()` sin `version_objetivo` encadena 1->2->3->4->5: el fixture v1 termina en v5."""
    migrado = migrar(proyecto_v1_datos)

    assert migrado["schema_version"] == SCHEMA_VERSION
    assert migrado["guion"] == ""
    assert migrado["escenas"] == []
    assert migrado["segundos_por_imagen"] == SEGUNDOS_POR_IMAGEN_POR_DEFECTO
    assert migrado["pedido_generado_en"] is None
    assert migrado["preset_id"] is None
    assert migrado["voz_id"] is None


def test_migrar_fixture_v1_no_toca_los_campos_de_v1(proyecto_v1_datos: dict) -> None:
    original = dict(proyecto_v1_datos)

    migrado = migrar(proyecto_v1_datos)

    for campo in ("id", "nombre", "creado"):
        assert migrado[campo] == original[campo]
    assert proyecto_v1_datos == original  # no muta la entrada


def test_proyecto_construido_desde_el_fixture_migrado_es_valido(proyecto_v1_datos: dict) -> None:
    proyecto = Proyecto(**migrar(proyecto_v1_datos))

    assert proyecto.schema_version == SCHEMA_VERSION
    assert proyecto.id == "a1b2c3d4"
    assert proyecto.escenas == []
    assert proyecto.preset_id is None
    assert proyecto.voz_id is None


# --- v3: migración 2 -> 3 (change `conectar-presets`) ------------------------


def test_migracion_2_a_3_esta_registrada_en_el_registro_global() -> None:
    assert 2 in esquema._MIGRACIONES


def test_migrar_v2_a_v3_agrega_preset_id_none() -> None:
    """Un proyecto v2 (sin `preset_id`, del schema anterior a este change) migra
    con `preset_id=None`: sin preset elegido, exactamente el comportamiento de
    antes de `conectar-presets`."""
    datos_v2 = {
        "schema_version": 2,
        "id": "a1b2c3d4",
        "nombre": "Proyecto viejo de la v2",
        "creado": "2026-03-01T14:22:05.123000Z",
        "guion": "",
        "segundos_por_imagen": SEGUNDOS_POR_IMAGEN_POR_DEFECTO,
        "escenas": [],
        "pedido_generado_en": None,
    }

    migrado = migrar(datos_v2, version_objetivo=3)

    assert migrado["schema_version"] == 3
    assert migrado["preset_id"] is None
    proyecto = Proyecto(**migrado)
    assert proyecto.preset_id is None


def test_proyecto_con_preset_id_valido_se_construye() -> None:
    proyecto = _proyecto(preset_id="doodle")

    assert proyecto.preset_id == "doodle"


# --- v4: migración 3 -> 4 (change `proyecto-voz-id-v4`) -----------------------


def test_migracion_3_a_4_esta_registrada_en_el_registro_global() -> None:
    assert 3 in esquema._MIGRACIONES


def test_migrar_v3_a_v4_agrega_voz_id_none() -> None:
    """Un proyecto v3 (sin `voz_id`, del schema anterior a este change) migra
    con `voz_id=None`: sin voz elegida, exactamente el comportamiento de
    antes de `proyecto-voz-id-v4` (cada proveedor usa su propia voz por
    defecto)."""
    datos_v3 = {
        "schema_version": 3,
        "id": "a1b2c3d4",
        "nombre": "Proyecto viejo de la v3",
        "creado": "2026-03-01T14:22:05.123000Z",
        "guion": "",
        "segundos_por_imagen": SEGUNDOS_POR_IMAGEN_POR_DEFECTO,
        "escenas": [],
        "pedido_generado_en": None,
        "preset_id": None,
    }

    migrado = migrar(datos_v3, version_objetivo=4)

    assert migrado["schema_version"] == 4
    assert migrado["voz_id"] is None
    proyecto = Proyecto(**migrado)
    assert proyecto.voz_id is None


def test_proyecto_con_voz_id_valido_se_construye() -> None:
    proyecto = _proyecto(voz_id="es-MX-DaliaNeural")

    assert proyecto.voz_id == "es-MX-DaliaNeural"


# --- v5: migración 4 -> 5 (change `narracion-fluida-por-parrafo`) ------------


def test_migracion_4_a_5_esta_registrada_en_el_registro_global() -> None:
    assert 4 in esquema._MIGRACIONES


def test_migrar_v4_a_v5_agrega_grupo_de_sintesis_none_a_las_escenas() -> None:
    """Un proyecto v4 (sin `grupo_de_sintesis` en sus escenas) migra con
    `grupo_de_sintesis=None` en cada una: sin agrupar, exactamente el
    comportamiento de antes de `narracion-fluida-por-parrafo` (una síntesis
    de voz por escena)."""
    datos_v4 = {
        "schema_version": 4,
        "id": "a1b2c3d4",
        "nombre": "Proyecto viejo de la v4",
        "creado": "2026-03-01T14:22:05.123000Z",
        "guion": "Una escena sola.",
        "segundos_por_imagen": SEGUNDOS_POR_IMAGEN_POR_DEFECTO,
        "escenas": [{"numero": 1, "texto": "Una escena sola.", "capitulo": None}],
        "pedido_generado_en": None,
        "preset_id": None,
        "voz_id": None,
    }

    migrado = migrar(datos_v4)

    assert migrado["schema_version"] == 5
    assert migrado["escenas"] == [
        {"numero": 1, "texto": "Una escena sola.", "capitulo": None, "grupo_de_sintesis": None}
    ]
    proyecto = Proyecto(**migrado)
    assert proyecto.escenas[0].grupo_de_sintesis is None


def test_proyecto_con_escena_con_grupo_de_sintesis_valido_se_construye() -> None:
    proyecto = _proyecto(
        escenas=[Escena(numero=1, texto="Una escena.", grupo_de_sintesis=0)],
    )

    assert proyecto.escenas[0].grupo_de_sintesis == 0
