"""Tests de `kota.core.proyecto`: ciclo de vida crear/cargar/guardar/listar."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from kota.core import esquema, proyecto
from kota.core.errores import ErrorDeUsuario
from kota.core.esquema import SCHEMA_VERSION, SEGUNDOS_POR_IMAGEN_POR_DEFECTO
from kota.core.rutas import carpeta_de_proyectos


def test_crear_y_cargar_devuelve_lo_mismo(kota_datos_tmp: Path) -> None:
    creado = proyecto.crear("Mi primer video")

    cargado = proyecto.cargar(creado.id)

    assert cargado == creado


def test_crear_genera_carpeta_con_subcarpetas_y_json_inicial(kota_datos_tmp: Path) -> None:
    creado = proyecto.crear("Video de prueba")

    carpeta = proyecto.carpeta_de_proyecto(creado.id)
    assert carpeta.is_dir()
    assert (carpeta / "proyecto.json").exists()

    datos = json.loads((carpeta / "proyecto.json").read_text(encoding="utf-8"))
    assert datos["schema_version"] == SCHEMA_VERSION
    assert datos["id"] == creado.id
    assert datos["nombre"] == "Video de prueba"


def test_cargar_id_inexistente_levanta_error_de_usuario(kota_datos_tmp: Path) -> None:
    with pytest.raises(ErrorDeUsuario) as excepcion:
        proyecto.cargar("00000000")

    assert excepcion.value.codigo == "proyecto_inexistente"


def test_guardar_persiste_cambios(kota_datos_tmp: Path) -> None:
    creado = proyecto.crear("Nombre original")
    actualizado = creado.model_copy(update={"nombre": "Nombre actualizado"})

    proyecto.guardar(actualizado)

    assert proyecto.cargar(creado.id).nombre == "Nombre actualizado"


def test_listar_con_raiz_inexistente_devuelve_lista_vacia(kota_datos_tmp: Path) -> None:
    assert proyecto.listar() == []


def test_listar_devuelve_proyectos_ordenados_por_creado_descendente(
    kota_datos_tmp: Path,
) -> None:
    primero = proyecto.crear("Primero")
    segundo = proyecto.crear("Segundo")

    listado = proyecto.listar()

    assert [p.id for p in listado] == [segundo.id, primero.id]


def test_listar_omite_carpeta_con_json_corrupto(
    kota_datos_tmp: Path, caplog: pytest.LogCaptureFixture
) -> None:
    valido = proyecto.crear("Válido")

    carpeta_corrupta = carpeta_de_proyectos() / "deadbeef"
    carpeta_corrupta.mkdir(parents=True)
    (carpeta_corrupta / "proyecto.json").write_text("{esto no es json", encoding="utf-8")

    with caplog.at_level("WARNING"):
        listado = proyecto.listar()

    assert [p.id for p in listado] == [valido.id]
    assert any("deadbeef" in registro.message for registro in caplog.records)


def test_listar_omite_carpeta_con_id_invalido(
    kota_datos_tmp: Path, caplog: pytest.LogCaptureFixture
) -> None:
    valido = proyecto.crear("Válido")

    carpeta_de_proyectos().joinpath("NO-es-un-id-valido").mkdir(parents=True)

    with caplog.at_level("WARNING"):
        listado = proyecto.listar()

    assert [p.id for p in listado] == [valido.id]


def test_cargar_proyecto_con_version_vieja_crea_backup_antes_de_migrar(
    kota_datos_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def _v0_a_v1(datos: dict) -> dict:
        migrado = dict(datos)
        migrado["schema_version"] = 1
        return migrado

    monkeypatch.setitem(esquema._MIGRACIONES, 0, _v0_a_v1)

    carpeta = carpeta_de_proyectos() / "a1b2c3d4"
    carpeta.mkdir(parents=True)
    contenido_original = json.dumps(
        {
            "schema_version": 0,
            "id": "a1b2c3d4",
            "nombre": "Viejo",
            "creado": "2020-01-01T00:00:00Z",
        }
    )
    (carpeta / "proyecto.json").write_text(contenido_original, encoding="utf-8")

    cargado = proyecto.cargar("a1b2c3d4")

    assert cargado.schema_version == SCHEMA_VERSION
    backup = carpeta / "proyecto.v0.bak"
    assert backup.exists()
    assert backup.read_text(encoding="utf-8") == contenido_original

    datos_en_disco = json.loads((carpeta / "proyecto.json").read_text(encoding="utf-8"))
    assert datos_en_disco["schema_version"] == SCHEMA_VERSION


def test_cargar_no_sobreescribe_un_backup_ya_existente(
    kota_datos_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def _v0_a_v1(datos: dict) -> dict:
        migrado = dict(datos)
        migrado["schema_version"] = 1
        return migrado

    monkeypatch.setitem(esquema._MIGRACIONES, 0, _v0_a_v1)

    carpeta = carpeta_de_proyectos() / "a1b2c3d4"
    carpeta.mkdir(parents=True)
    contenido_v0 = json.dumps(
        {
            "schema_version": 0,
            "id": "a1b2c3d4",
            "nombre": "Viejo",
            "creado": "2020-01-01T00:00:00Z",
        }
    )
    (carpeta / "proyecto.json").write_text(contenido_v0, encoding="utf-8")

    proyecto.cargar("a1b2c3d4")  # primera migración: crea el backup

    backup = carpeta / "proyecto.v0.bak"
    backup.write_text("contenido-original-preservado", encoding="utf-8")

    # Se vuelve a poner el proyecto en v0 para forzar una segunda migración.
    (carpeta / "proyecto.json").write_text(contenido_v0, encoding="utf-8")
    proyecto.cargar("a1b2c3d4")

    assert backup.read_text(encoding="utf-8") == "contenido-original-preservado"


def test_cargar_proyecto_v1_real_migra_a_v2_con_backup_y_reescribe_el_json(
    kota_datos_tmp: Path, proyecto_v1_json: str
) -> None:
    """Requisito 8: un `proyecto.json` v1 real en disco se carga como v2.

    La migración `1 -> 2` es la primera migración real del mecanismo que
    construyó `core-proyecto-y-esquema`, y no necesitó ni una línea en
    `kota.core.proyecto`: todos los campos de v2 tienen default.
    """
    carpeta = carpeta_de_proyectos() / "a1b2c3d4"
    carpeta.mkdir(parents=True)
    (carpeta / "proyecto.json").write_text(proyecto_v1_json, encoding="utf-8")

    cargado = proyecto.cargar("a1b2c3d4")

    assert cargado.schema_version == SCHEMA_VERSION
    assert cargado.guion == ""
    assert cargado.escenas == []
    assert cargado.segundos_por_imagen == SEGUNDOS_POR_IMAGEN_POR_DEFECTO
    assert cargado.pedido_generado_en is None
    assert cargado.preset_id is None
    assert cargado.nombre == "Proyecto viejo de la v1"

    backup = carpeta / "proyecto.v1.bak"
    assert backup.read_text(encoding="utf-8") == proyecto_v1_json

    datos_en_disco = json.loads((carpeta / "proyecto.json").read_text(encoding="utf-8"))
    assert datos_en_disco["schema_version"] == SCHEMA_VERSION
    assert datos_en_disco["escenas"] == []
