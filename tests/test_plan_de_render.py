"""Tests de `kota.core.plan_de_render`: tomas en cuadros y subtítulos agrupados.

El test central del change es `test_no_hay_desfase_acumulado_...`: con duraciones
que no caen en un múltiplo exacto de 1/fps, la suma de los cuadros de todas las
tomas tiene que ser exactamente `round(duracion_total * fps)`. Es la propiedad
que distingue acumular el tiempo real de acumular cuadros ya redondeados, y es la
que protege del riesgo #1 del plan (desincronía voz↔imagen).
"""

from __future__ import annotations

from pathlib import Path

import pytest

from kota.core.errores import ErrorDeSistema
from kota.core.esquema import Escena
from kota.core.plan_de_render import (
    FPS_POR_DEFECTO,
    PAUSA_ENTRE_ESCENAS_POR_DEFECTO,
    SALTO_QUE_CORTA_SUBTITULO,
    _es_de_enfasis,
    _indice_de_palabra_clave,
    construir_plan_de_render,
    construir_plan_de_subtitulos,
    construir_plan_de_tomas,
)
from kota.providers.base import PalabraConTiempo, ResultadoSintesis
from kota.providers.tiempos import repartir_palabras_por_silabas


def _escenas(cantidad: int) -> list[Escena]:
    return [
        Escena(numero=numero, texto=f"Texto de la escena numero {numero}.")
        for numero in range(1, cantidad + 1)
    ]


def _imagenes(cantidad: int) -> dict[int, Path]:
    return {numero: Path(f"imagenes/{numero:03d}.png") for numero in range(1, cantidad + 1)}


def _voz(duracion: float, palabras: list[PalabraConTiempo] | None = None) -> ResultadoSintesis:
    return ResultadoSintesis(ruta=Path("voz/bloque.wav"), duracion=duracion, palabras=palabras)


# --- Plan de tomas -----------------------------------------------------------


def test_tres_escenas_con_duraciones_exactas_dan_los_cuadros_esperados() -> None:
    tomas = construir_plan_de_tomas(_escenas(3), [1.0, 2.0, 0.5], imagenes=_imagenes(3))

    # Cada toma suma su duración más 0,2 s de pausa, menos la última (3,9 s en total).
    assert [toma.cuadro_inicial for toma in tomas] == [0, 36, 102]
    assert [toma.cuadros for toma in tomas] == [36, 66, 15]
    assert sum(toma.cuadros for toma in tomas) == round(3.9 * FPS_POR_DEFECTO)
    assert tomas[-1].fin == pytest.approx(3.9)
    assert [toma.numero_de_escena for toma in tomas] == [1, 2, 3]
    assert [toma.imagen for toma in tomas] == [Path(f"imagenes/{n:03d}.png") for n in (1, 2, 3)]


def test_las_tomas_son_contiguas_y_la_ultima_no_lleva_pausa() -> None:
    duraciones = [1.7, 0.9, 2.3, 1.1]

    tomas = construir_plan_de_tomas(_escenas(4), duraciones, imagenes=_imagenes(4))

    assert tomas[0].inicio == 0.0
    for anterior, siguiente in zip(tomas, tomas[1:], strict=False):
        assert siguiente.inicio == anterior.fin
        assert siguiente.cuadro_inicial == anterior.cuadro_inicial + anterior.cuadros
    esperada = sum(duraciones) + PAUSA_ENTRE_ESCENAS_POR_DEFECTO * (len(duraciones) - 1)
    assert tomas[-1].fin == pytest.approx(esperada)


def test_escenas_del_mismo_grupo_de_sintesis_no_llevan_pausa_entre_si() -> None:
    """Dos escenas consecutivas que comparten `grupo_de_sintesis` ya vienen de
    un único audio continuo (`kota.narracion.sintetizar_narracion`): no hay
    silencio real que insertar entre ellas. La tercera, de otro grupo, sigue
    llevando la pausa de siempre."""
    escenas = [
        Escena(numero=1, texto="Primera escena del grupo.", grupo_de_sintesis=0),
        Escena(numero=2, texto="Segunda escena del mismo grupo.", grupo_de_sintesis=0),
        Escena(numero=3, texto="Escena de otro grupo.", grupo_de_sintesis=1),
    ]

    tomas = construir_plan_de_tomas(escenas, [1.0, 1.0, 1.0], imagenes=_imagenes(3))

    assert tomas[1].inicio == pytest.approx(1.0)  # sin pausa tras la escena 1
    assert tomas[2].inicio == pytest.approx(2.0 + PAUSA_ENTRE_ESCENAS_POR_DEFECTO)


def test_no_hay_desfase_acumulado_con_duraciones_que_no_caen_en_un_cuadro() -> None:
    """El test más importante del change: 200 escenas, cero cuadros de desfase.

    Cada duración es un tercio de segundo o similar: a 30 fps ninguna cae en un
    múltiplo exacto de 1/30, así que redondear cada toma por separado y sumar los
    cuadros daría un error que crece con la cantidad de escenas.
    """
    cantidad = 200
    duraciones = [1.0 / 3 + indice * 0.017 for indice in range(cantidad)]

    tomas = construir_plan_de_tomas(_escenas(cantidad), duraciones, imagenes=_imagenes(cantidad))

    duracion_total = tomas[-1].fin
    assert duracion_total == pytest.approx(
        sum(duraciones) + PAUSA_ENTRE_ESCENAS_POR_DEFECTO * (cantidad - 1)
    )
    assert sum(toma.cuadros for toma in tomas) == round(duracion_total * FPS_POR_DEFECTO)
    # Y ninguna toma se corre más de medio cuadro de su tiempo real.
    for toma in tomas:
        assert abs(toma.cuadro_inicial - toma.inicio * FPS_POR_DEFECTO) <= 0.5


def test_una_escena_sin_imagen_queda_con_imagen_none_y_avisa(
    caplog: pytest.LogCaptureFixture,
) -> None:
    imagenes = _imagenes(3)
    del imagenes[2]

    with caplog.at_level("WARNING"):
        tomas = construir_plan_de_tomas(_escenas(3), [1.0, 1.0, 1.0], imagenes=imagenes)

    assert tomas[1].imagen is None
    # La escena 3 conserva *su* imagen: el hueco no corre nada (riesgo #1).
    assert tomas[2].imagen == Path("imagenes/003.png")
    assert any("escena 2" in registro.getMessage() for registro in caplog.records)


def test_la_toma_entrante_lleva_la_imagen_de_la_anterior_para_la_transicion() -> None:
    tomas = construir_plan_de_tomas(_escenas(3), [1.0, 1.0, 1.0], imagenes=_imagenes(3))

    assert tomas[0].imagen_anterior is None
    assert tomas[1].imagen_anterior == tomas[0].imagen
    assert tomas[2].imagen_anterior == tomas[1].imagen


def test_una_duracion_de_menos_de_un_cuadro_recibe_un_cuadro_y_avisa(
    caplog: pytest.LogCaptureFixture,
) -> None:
    with caplog.at_level("WARNING"):
        tomas = construir_plan_de_tomas(_escenas(1), [0.01], imagenes=_imagenes(1))

    assert tomas[0].cuadros == 1
    assert any("cuadro" in registro.getMessage() for registro in caplog.records)


def test_faltan_duraciones_levanta_error_de_sistema() -> None:
    with pytest.raises(ErrorDeSistema) as excepcion:
        construir_plan_de_tomas(_escenas(3), [1.0, 1.0])

    assert excepcion.value.codigo == "plan_de_render_inconsistente"


def test_fps_no_positivo_levanta_error_de_sistema() -> None:
    with pytest.raises(ErrorDeSistema) as excepcion:
        construir_plan_de_tomas(_escenas(1), [1.0], fps=0)

    assert excepcion.value.codigo == "parametro_de_render_invalido"


# --- Plan de subtítulos ------------------------------------------------------


def _palabras_seguidas(cantidad: int, *, paso: float = 0.3) -> list[PalabraConTiempo]:
    return [
        PalabraConTiempo(texto=f"p{indice}", inicio=indice * paso, fin=(indice + 1) * paso)
        for indice in range(cantidad)
    ]


def test_los_subtitulos_se_cortan_cada_n_palabras() -> None:
    grupos = construir_plan_de_subtitulos(_palabras_seguidas(7), max_palabras=3)

    assert [grupo.texto for grupo in grupos] == ["p0 p1 p2", "p3 p4 p5", "p6"]
    assert grupos[0].inicio == pytest.approx(0.0)
    assert grupos[0].fin == pytest.approx(0.9)
    assert grupos[1].inicio == pytest.approx(0.9)


def test_un_silencio_grande_corta_el_grupo_antes_del_maximo() -> None:
    palabras = [
        PalabraConTiempo(texto="hola", inicio=0.0, fin=0.3),
        PalabraConTiempo(texto="mundo.", inicio=0.3, fin=0.6),
        # Silencio largo: acá la voz hizo la pausa del punto.
        PalabraConTiempo(texto="después", inicio=0.6 + SALTO_QUE_CORTA_SUBTITULO, fin=1.3),
        PalabraConTiempo(texto="sigue", inicio=1.3, fin=1.6),
    ]

    grupos = construir_plan_de_subtitulos(palabras, max_palabras=10)

    assert [grupo.texto for grupo in grupos] == ["hola mundo.", "después sigue"]


def test_max_palabras_menor_a_uno_levanta_error_de_sistema() -> None:
    with pytest.raises(ErrorDeSistema) as excepcion:
        construir_plan_de_subtitulos(_palabras_seguidas(3), max_palabras=0)

    assert excepcion.value.codigo == "parametro_de_render_invalido"


# --- Palabra clave (change `doodle-textura-y-subtitulos`) --------------------


def test_indice_de_palabra_clave_elige_la_de_mayor_duracion() -> None:
    """Criterio elegido: la palabra que la voz sostiene más tiempo, no la más larga en letras."""
    palabras = [
        PalabraConTiempo(texto="un", inicio=0.0, fin=0.1),
        PalabraConTiempo(texto="incendio", inicio=0.1, fin=0.9),  # 0.8s: la más sostenida.
        PalabraConTiempo(texto="grande", inicio=0.9, fin=1.1),
    ]

    assert _indice_de_palabra_clave(palabras) == 1


def test_indice_de_palabra_clave_con_empate_gana_la_primera() -> None:
    palabras = [
        PalabraConTiempo(texto="rojo", inicio=0.0, fin=0.3),
        PalabraConTiempo(texto="azul", inicio=0.3, fin=0.6),  # misma duración que "rojo".
    ]

    assert _indice_de_palabra_clave(palabras) == 0


def test_construir_plan_de_subtitulos_marca_el_indice_de_palabra_clave_por_grupo() -> None:
    """El índice es relativo a cada grupo, no a la lista completa de palabras."""
    palabras = [
        PalabraConTiempo(texto="hola", inicio=0.0, fin=0.2),
        PalabraConTiempo(texto="mundo", inicio=0.2, fin=1.0),  # clave del primer grupo.
        PalabraConTiempo(
            texto="chau", inicio=0.2 + SALTO_QUE_CORTA_SUBTITULO + 1.0, fin=2.5
        ),  # clave del segundo grupo (único).
    ]

    grupos = construir_plan_de_subtitulos(palabras, max_palabras=2)

    assert [grupo.texto for grupo in grupos] == ["hola mundo", "chau"]
    assert grupos[0].indice_palabra_clave == 1
    assert grupos[1].indice_palabra_clave == 0


# --- Plan completo -----------------------------------------------------------


def test_el_plan_completo_guarda_la_semilla_y_corre_los_tiempos_al_video() -> None:
    escenas = _escenas(2)
    # Los tiempos de cada bloque vienen relativos a su propio audio (empiezan en 0).
    voces = [
        _voz(
            1.0,
            [
                PalabraConTiempo(texto="uno", inicio=0.0, fin=0.5),
                PalabraConTiempo(texto="dos", inicio=0.5, fin=1.0),
            ],
        ),
        _voz(1.0, [PalabraConTiempo(texto="tres", inicio=0.0, fin=1.0)]),
    ]

    plan = construir_plan_de_render(
        escenas,
        [voz.duracion for voz in voces],
        [voz.palabras or [] for voz in voces],
        imagenes=_imagenes(2),
        semilla=1234,
    )

    assert plan.semilla == 1234
    assert plan.fps == FPS_POR_DEFECTO
    assert len(plan.tomas) == 2
    assert plan.duracion_total == pytest.approx(2.2)
    assert plan.cuadros_totales == round(2.2 * FPS_POR_DEFECTO)
    assert [grupo.texto for grupo in plan.subtitulos] == ["uno dos", "tres"]
    # El subtítulo de la segunda escena ya está corrido al tiempo del video.
    assert plan.subtitulos[-1].inicio == pytest.approx(plan.tomas[1].inicio)
    assert plan.subtitulos[-1].fin == pytest.approx(plan.tomas[1].inicio + 1.0)


def test_con_palabras_repartidas_por_silabas_ningun_subtitulo_cruza_de_escena() -> None:
    """El camino del proveedor que no da tiempos: el llamador reparte por sílabas."""
    escenas = _escenas(3)
    duracion = 2.0
    # `palabras is None` se resuelve afuera del núcleo, que no conoce a los proveedores.
    palabras_por_escena = [
        repartir_palabras_por_silabas(escena.texto, 0.0, duracion) for escena in escenas
    ]

    plan = construir_plan_de_render(
        escenas, [duracion] * 3, palabras_por_escena, imagenes=_imagenes(3)
    )

    assert plan.subtitulos
    for toma in plan.tomas:
        fin_del_audio = toma.inicio + duracion
        del_bloque = [
            grupo
            for grupo in plan.subtitulos
            if toma.inicio - 1e-6 <= grupo.inicio < fin_del_audio + 1e-6
        ]
        assert del_bloque
        # Ningún grupo se estira hasta la toma siguiente ni pisa la pausa.
        assert max(grupo.fin for grupo in del_bloque) <= fin_del_audio + 1e-6


def test_un_proyecto_sin_escenas_da_un_plan_vacio_que_conserva_los_parametros() -> None:
    plan = construir_plan_de_render([], [], [], fps=24, pausa=0.5, semilla=7)

    assert plan.tomas == []
    assert plan.subtitulos == []
    assert plan.duracion_total == 0.0
    assert (plan.fps, plan.pausa, plan.semilla) == (24, 0.5, 7)


# --- Detección de énfasis (change `doodle-movimiento`) ------------------------


@pytest.mark.parametrize(
    ("texto", "esperado"),
    [
        ("¡Cuidado!", True),
        ("100 años", True),
        ("un día normal", False),
    ],
)
def test_es_de_enfasis_detecta_exclamacion_o_cifra(texto: str, esperado: bool) -> None:
    assert _es_de_enfasis(texto) is esperado


def test_construir_plan_de_tomas_marca_es_de_enfasis_por_escena() -> None:
    escenas = [
        Escena(numero=1, texto="¡Cuidado!"),
        Escena(numero=2, texto="un día normal"),
    ]

    tomas = construir_plan_de_tomas(escenas, [1.0, 1.0], imagenes=_imagenes(2))

    assert [toma.es_de_enfasis for toma in tomas] == [True, False]
