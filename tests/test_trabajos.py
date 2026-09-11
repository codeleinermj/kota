"""Tests de `kota.api.trabajos`: snapshot inmutable, registro y SSE de progreso.

No tocan HTTP ni `KOTA_DATOS`: son tests directos sobre `EstadoDeTrabajo`,
`RegistroDeTrabajos` y `eventos_de_progreso`, que es justamente lo que permite
que corran en milisegundos (ver el docstring de `kota.api.trabajos`).
"""

from __future__ import annotations

import dataclasses
import threading
import time
from pathlib import Path

import pytest

from kota.api.trabajos import (
    EstadoDeTrabajo,
    FaseDeTrabajo,
    RegistroDeTrabajos,
    eventos_de_progreso,
)
from kota.core.errores import ErrorDeUsuario

# --- Snapshot inmutable (el bug real del boceto) -------------------------------


def test_snapshot_es_un_dataclass_congelado() -> None:
    """Confirma que `SnapshotDeTrabajo` no se puede mutar después de copiarse."""
    snapshot = EstadoDeTrabajo("p1").snapshot()

    with pytest.raises(dataclasses.FrozenInstanceError):
        snapshot.porcentaje = 99.0  # type: ignore[misc]


def test_snapshot_bajo_estres_no_explota() -> None:
    """Un hilo escribe y otro lee `snapshot()` en loop: nunca debe romperse.

    Es la regresión directa del boceto (`RuntimeError: dictionary changed
    size during iteration`): acá no hay ningún `dict`/objeto mutable que se
    itere directamente, así que unos cientos de iteraciones concurrentes ya
    dan confianza de que no hay una lectura a medio escribir.
    """
    trabajo = EstadoDeTrabajo("p1")
    errores: list[Exception] = []
    parar = threading.Event()

    def _escribir() -> None:
        for i in range(300):
            trabajo.actualizar(porcentaje=float(i % 100), mensaje=f"paso {i}")
        parar.set()

    def _leer() -> None:
        try:
            while not parar.is_set():
                snapshot = trabajo.snapshot()
                assert 0.0 <= snapshot.porcentaje <= 100.0
                assert isinstance(snapshot.mensaje, str)
        except Exception as error:  # noqa: BLE001 - se reporta afuera del hilo
            errores.append(error)

    hilo_lector = threading.Thread(target=_leer)
    hilo_escritor = threading.Thread(target=_escribir)
    hilo_lector.start()
    hilo_escritor.start()
    hilo_escritor.join(timeout=5)
    hilo_lector.join(timeout=5)

    assert not errores


# --- EstadoDeTrabajo: transiciones de fase -------------------------------------


def test_marcar_error_deja_la_fase_y_el_mensaje_de_error() -> None:
    trabajo = EstadoDeTrabajo("p1")

    trabajo.marcar_error("FFmpeg no encontrado.")

    snapshot = trabajo.snapshot()
    assert snapshot.fase == FaseDeTrabajo.ERROR
    assert snapshot.error == "FFmpeg no encontrado."
    assert trabajo.terminado()


# --- RegistroDeTrabajos: purga y límite de concurrencia ------------------------


def test_registro_purga_trabajos_terminados_vencidos() -> None:
    registro = RegistroDeTrabajos(limite_concurrentes=5)
    viejo = registro.crear("viejo")
    viejo.marcar_completado(Path("video.mp4"))
    nuevo = registro.crear("nuevo")
    nuevo.marcar_completado(Path("otro.mp4"))

    # "viejo" terminó hace más que el ttl; "nuevo" recién terminó.
    purgados = registro.purgar_vencidos(ttl=10.0, ahora=time.monotonic() + 3600.0)

    assert purgados == 2  # los dos están "vencidos" respecto del `ahora` forzado
    assert registro.obtener("viejo") is None
    assert registro.obtener("nuevo") is None


def test_registro_no_purga_un_trabajo_en_curso() -> None:
    registro = RegistroDeTrabajos(limite_concurrentes=5)
    registro.crear("en-curso")  # nunca se marca terminado

    registro.purgar_vencidos(ttl=0.0, ahora=time.monotonic() + 3600.0)

    assert registro.obtener("en-curso") is not None


def test_registro_rechaza_mas_trabajos_que_el_limite_concurrente() -> None:
    registro = RegistroDeTrabajos(limite_concurrentes=1)
    registro.crear("uno")

    with pytest.raises(ErrorDeUsuario) as excepcion:
        registro.crear("dos")

    assert excepcion.value.codigo == "limite_de_trabajos_alcanzado"


def test_registro_rechaza_un_segundo_trabajo_para_el_mismo_proyecto() -> None:
    registro = RegistroDeTrabajos(limite_concurrentes=5)
    registro.crear("p1")

    with pytest.raises(ErrorDeUsuario) as excepcion:
        registro.crear("p1")

    assert excepcion.value.codigo == "render_en_curso"


def test_registro_permite_relanzar_un_proyecto_cuyo_trabajo_ya_termino() -> None:
    registro = RegistroDeTrabajos(limite_concurrentes=5)
    primero = registro.crear("p1")
    primero.marcar_completado(Path("video.mp4"))

    segundo = registro.crear("p1")  # no debe levantar: el anterior ya terminó

    assert segundo is not primero


# --- eventos_de_progreso (SSE) --------------------------------------------------


def test_eventos_de_progreso_manda_al_menos_un_evento_y_termina() -> None:
    trabajo = EstadoDeTrabajo("p1")
    trabajo.marcar_completado(Path("salida.mp4"))  # ya terminado antes de iterar

    eventos = list(eventos_de_progreso(trabajo, intervalo=0.01))

    assert len(eventos) >= 1
    assert eventos[-1].startswith("data: ")
    assert '"fase": "completado"' in eventos[-1]


def test_eventos_de_progreso_refleja_cambios_hasta_el_final() -> None:
    trabajo = EstadoDeTrabajo("p1")

    def _avanzar() -> None:
        time.sleep(0.02)
        trabajo.actualizar(porcentaje=50.0, mensaje="a mitad de camino")
        time.sleep(0.02)
        trabajo.marcar_completado(Path("salida.mp4"))

    threading.Thread(target=_avanzar).start()
    eventos = list(eventos_de_progreso(trabajo, intervalo=0.01))

    assert any("a mitad de camino" in evento for evento in eventos)
    assert '"fase": "completado"' in eventos[-1]
