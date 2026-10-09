"""Tests de `kota.core.recursos`: cuántas tomas en paralelo según CPU y RAM."""

from __future__ import annotations

import pytest

from kota.core import recursos
from kota.core.recursos import VARIABLE_DE_ENTORNO, max_workers_recomendados


@pytest.fixture(autouse=True)
def _sin_override(monkeypatch: pytest.MonkeyPatch) -> None:
    """Ningún test de este archivo depende de una variable de entorno real
    que haya quedado seteada en la máquina que corre los tests."""
    monkeypatch.delenv(VARIABLE_DE_ENTORNO, raising=False)


def _con_cpu_y_ram(
    monkeypatch: pytest.MonkeyPatch, *, cpus: int, ram_disponible_gb: float | None
) -> None:
    monkeypatch.setattr(recursos.os, "cpu_count", lambda: cpus)
    if ram_disponible_gb is None:
        monkeypatch.setattr(recursos, "_ram_disponible_bytes", lambda: None)
    else:
        monkeypatch.setattr(
            recursos, "_ram_disponible_bytes", lambda: int(ram_disponible_gb * 1024**3)
        )


def test_con_cpu_y_ram_de_sobra_se_topa_en_el_default() -> None:
    assert recursos.TOPE_POR_DEFECTO == 4


def test_maquina_modesta_de_un_par_de_nucleos_recomienda_secuencial(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _con_cpu_y_ram(monkeypatch, cpus=2, ram_disponible_gb=32)

    assert max_workers_recomendados() == 1


def test_cuatro_nucleos_recomienda_dos_aunque_la_ram_sobre(monkeypatch: pytest.MonkeyPatch) -> None:
    _con_cpu_y_ram(monkeypatch, cpus=4, ram_disponible_gb=64)

    assert max_workers_recomendados() == 2


def test_muchos_nucleos_y_ram_de_sobra_se_topa_en_cuatro(monkeypatch: pytest.MonkeyPatch) -> None:
    _con_cpu_y_ram(monkeypatch, cpus=16, ram_disponible_gb=64)

    assert max_workers_recomendados() == 4


def test_ram_escasa_limita_por_debajo_de_lo_que_permitiria_la_cpu(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """16 núcleos daría 4, pero con poca RAM libre (~1.5 GB, presupuesto de
    0.8 GB/toma y 70% de margen) el límite real es más bajo."""
    _con_cpu_y_ram(monkeypatch, cpus=16, ram_disponible_gb=1.5)

    assert max_workers_recomendados() == 1


def test_ram_muy_escasa_nunca_devuelve_menos_de_uno(monkeypatch: pytest.MonkeyPatch) -> None:
    _con_cpu_y_ram(monkeypatch, cpus=16, ram_disponible_gb=0.1)

    assert max_workers_recomendados() >= 1


def test_sin_poder_medir_ram_se_decide_solo_por_cpu(monkeypatch: pytest.MonkeyPatch) -> None:
    _con_cpu_y_ram(monkeypatch, cpus=16, ram_disponible_gb=None)

    assert max_workers_recomendados() == recursos.TOPE_POR_DEFECTO


def test_el_fallo_al_importar_psutil_se_trata_como_ram_no_disponible(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import builtins

    original_import = builtins.__import__

    def _import_falso(nombre: str, *args: object, **kwargs: object) -> object:
        if nombre == "psutil":
            raise ImportError("sin psutil instalado")
        return original_import(nombre, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", _import_falso)

    assert recursos._ram_disponible_bytes() is None


def test_la_variable_de_entorno_gana_sobre_la_deteccion_automatica(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _con_cpu_y_ram(monkeypatch, cpus=2, ram_disponible_gb=0.1)  # daría 1 por su cuenta
    monkeypatch.setenv(VARIABLE_DE_ENTORNO, "7")

    assert max_workers_recomendados() == 7


def test_la_variable_de_entorno_nunca_devuelve_menos_de_uno(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(VARIABLE_DE_ENTORNO, "0")

    assert max_workers_recomendados() == 1


def test_la_variable_de_entorno_invalida_se_ignora_y_se_mide_la_maquina(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _con_cpu_y_ram(monkeypatch, cpus=16, ram_disponible_gb=64)
    monkeypatch.setenv(VARIABLE_DE_ENTORNO, "no-es-un-numero")

    assert max_workers_recomendados() == 4
