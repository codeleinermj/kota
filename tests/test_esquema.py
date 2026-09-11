"""Tests de `kota.core.esquema`: modelo `Proyecto`, validación de id y migración."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from kota.core import esquema
from kota.core.errores import ErrorDeSistema, ErrorDeUsuario
from kota.core.esquema import SCHEMA_VERSION, Proyecto, migrar, validar_id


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
