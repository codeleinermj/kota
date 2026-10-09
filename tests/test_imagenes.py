"""Tests de `kota.core.imagenes`: número en el nombre, emparejamiento 1:1 y reparto.

Requisitos 3, 4 y 5 de la propuesta.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from kota.core.esquema import Escena
from kota.core.imagenes import (
    emparejar_por_numero,
    es_imagen,
    es_medio_visual,
    es_video,
    listar_imagenes,
    numero_de_escena_en_nombre,
    orden_natural,
    repartir_proporcional,
)

RAIZ_DEL_PAQUETE = Path(__file__).resolve().parents[1] / "src" / "kota"


def _escenas(cantidad: int) -> list[Escena]:
    return [Escena(numero=numero, texto=f"Escena {numero}.") for numero in range(1, cantidad + 1)]


# --- Requisito 3: número de escena en el nombre de archivo -------------------


@pytest.mark.parametrize(
    "nombre",
    [
        "047.png",
        "47.png",
        "escena_047.png",
        "Escena 47.jpg",
        "img-47.webp",
        "imagen47.png",
        "img (47).png",
        "047_v2.png",
        "047 - caballo.png",
        "047 (1).png",
        "Flow_2026-03-01_047.png",
    ],
)
def test_numero_de_escena_en_nombre_resuelve_las_variantes_a_47(nombre: str) -> None:
    assert numero_de_escena_en_nombre(nombre) == 47


@pytest.mark.parametrize(
    "nombre",
    ["portada.png", "000.png", "0.jpg", "notas.txt", "Thumbs.db", "", "escena.png"],
)
def test_numero_de_escena_en_nombre_devuelve_none_cuando_no_puede(nombre: str) -> None:
    assert numero_de_escena_en_nombre(nombre) is None


def test_sufijo_de_duplicado_se_ignora_solo_si_el_resto_tiene_digitos() -> None:
    """En `img (1).png` el paréntesis **es** el número de escena, no un duplicado."""
    assert numero_de_escena_en_nombre("img (1).png") == 1
    assert numero_de_escena_en_nombre("047 (1).png") == 47


def test_el_padding_de_ceros_no_cambia_el_numero() -> None:
    assert numero_de_escena_en_nombre("7.png") == numero_de_escena_en_nombre("007.png") == 7


def test_numero_de_escena_en_nombre_no_toca_el_sistema_de_archivos(tmp_path: Path) -> None:
    """Funciona con nombres inventados: nada de esto existe en disco."""
    assert numero_de_escena_en_nombre("escena_0150.jpeg") == 150
    assert list(tmp_path.iterdir()) == []


# --- Requisito 4: emparejamiento 1:1 ----------------------------------------


def test_emparejamiento_exacto_uno_a_uno_no_deja_faltantes_ni_sobrantes() -> None:
    escenas = _escenas(10)
    archivos = [Path(f"{numero:03d}.png") for numero in range(1, 11)]

    resultado = emparejar_por_numero(escenas, archivos)

    assert resultado.por_escena == {numero: Path(f"{numero:03d}.png") for numero in range(1, 11)}
    assert resultado.escenas_sin_imagen == []
    assert resultado.imagenes_sin_escena == []
    assert resultado.imagenes_duplicadas == {}


def test_doscientas_escenas_sin_la_imagen_150_solo_deja_esa_escena_sin_imagen() -> None:
    """EL test del change (Requisito 4).

    Es el escenario que el boceto rompía: `repartir_imagenes` desplazaba todas
    las escenas siguientes una imagen hacia atrás (congelado en
    `tests/caracterizacion_boceto/test_escenas.py::
    test_repartir_imagenes_con_una_imagen_faltante_desplaza_todo_el_resto`).
    Con el emparejamiento por número, una imagen faltante cuesta exactamente
    una escena.
    """
    escenas = _escenas(200)
    archivos = [Path(f"{numero:03d}.png") for numero in range(1, 201) if numero != 150]

    resultado = emparejar_por_numero(escenas, archivos)

    assert resultado.escenas_sin_imagen == [150]
    assert len(resultado.por_escena) == 199
    assert resultado.por_escena[151] == Path("151.png")
    assert resultado.por_escena[2] == Path("002.png")
    assert 150 not in resultado.por_escena
    for numero, archivo in resultado.por_escena.items():
        assert numero_de_escena_en_nombre(archivo.name) == numero


def test_es_video_reconoce_las_extensiones_de_video() -> None:
    for nombre in ("001.mp4", "escena_2.mov", "3.webm", "004.m4v"):
        assert es_video(nombre)
        assert not es_imagen(nombre)
        assert es_medio_visual(nombre)


def test_es_video_no_confunde_una_imagen() -> None:
    assert es_imagen("001.png")
    assert not es_video("001.png")
    assert es_medio_visual("001.png")


def test_emparejamiento_acepta_una_mezcla_de_imagenes_y_video_por_numero() -> None:
    """Change `mezclar-video-e-imagenes`: el emparejamiento no distingue —
    una escena puede ilustrarse con una imagen fija o con un clip corto."""
    escenas = _escenas(3)
    archivos = [Path("001.png"), Path("002.mp4"), Path("003.webm")]

    resultado = emparejar_por_numero(escenas, archivos)

    assert resultado.por_escena == {
        1: Path("001.png"),
        2: Path("002.mp4"),
        3: Path("003.webm"),
    }
    assert resultado.escenas_sin_imagen == []


def test_imagenes_con_numeros_fuera_de_rango_van_a_sobrantes_sin_afectar_al_resto() -> None:
    escenas = _escenas(3)
    archivos = [Path("001.png"), Path("002.png"), Path("003.png"), Path("009.png"), Path("x.png")]

    resultado = emparejar_por_numero(escenas, archivos)

    assert resultado.por_escena == {1: Path("001.png"), 2: Path("002.png"), 3: Path("003.png")}
    assert resultado.imagenes_sin_escena == [Path("009.png"), Path("x.png")]
    assert resultado.escenas_sin_imagen == []


def test_sin_imagenes_todas_las_escenas_quedan_faltantes_sin_excepcion() -> None:
    resultado = emparejar_por_numero(_escenas(4), [])

    assert resultado.por_escena == {}
    assert resultado.escenas_sin_imagen == [1, 2, 3, 4]
    assert resultado.imagenes_sin_escena == []


def test_sin_escenas_todas_las_imagenes_quedan_sobrantes() -> None:
    archivos = [Path("001.png"), Path("002.png")]

    resultado = emparejar_por_numero([], archivos)

    assert resultado.por_escena == {}
    assert resultado.escenas_sin_imagen == []
    assert resultado.imagenes_sin_escena == archivos


def test_archivos_que_no_son_imagen_se_filtran_y_no_se_reportan() -> None:
    archivos = [Path("001.png"), Path("Thumbs.db"), Path("notas.txt")]

    resultado = emparejar_por_numero(_escenas(1), archivos)

    assert resultado.por_escena == {1: Path("001.png")}
    assert resultado.imagenes_sin_escena == []


def test_duplicadas_gana_la_primera_en_orden_natural_y_el_resultado_es_estable() -> None:
    escenas = _escenas(1)
    archivos = [Path("escena_001.jpg"), Path("001.png")]

    primera = emparejar_por_numero(escenas, archivos)
    segunda = emparejar_por_numero(escenas, list(reversed(archivos)))

    assert primera.por_escena == {1: Path("001.png")}
    assert primera.imagenes_duplicadas == {1: [Path("escena_001.jpg")]}
    assert primera == segunda


def test_faltantes_sobrantes_y_duplicadas_loguean_warning_sin_excepcion(
    caplog: pytest.LogCaptureFixture,
) -> None:
    escenas = _escenas(3)
    archivos = [Path("001.png"), Path("escena_001.jpg"), Path("002.png"), Path("009.png")]

    with caplog.at_level("WARNING"):
        resultado = emparejar_por_numero(escenas, archivos)

    mensajes = " | ".join(registro.getMessage() for registro in caplog.records)
    assert resultado.escenas_sin_imagen == [3]
    assert "3" in mensajes  # faltante
    assert "009.png" in mensajes  # sobrante
    assert "escena_001.jpg" in mensajes  # duplicada


# --- listar_imagenes --------------------------------------------------------


def test_listar_imagenes_filtra_extensiones_y_ordena_naturalmente(tmp_path: Path) -> None:
    for nombre in [
        "img (10).png",
        "img (2).png",
        "notas.txt",
        "Thumbs.db",
        "foto.JPG",
        "clip (5).mp4",
    ]:
        (tmp_path / nombre).write_bytes(b"")
    (tmp_path / "subcarpeta").mkdir()

    listado = listar_imagenes(tmp_path)

    assert [ruta.name for ruta in listado] == [
        "clip (5).mp4",
        "foto.JPG",
        "img (2).png",
        "img (10).png",
    ]


def test_listar_imagenes_con_carpeta_inexistente_devuelve_lista_vacia(tmp_path: Path) -> None:
    assert listar_imagenes(tmp_path / "no-existe") == []


def test_orden_natural_pone_el_2_antes_del_10() -> None:
    assert sorted(["img (10).png", "img (2).png"], key=orden_natural) == [
        "img (2).png",
        "img (10).png",
    ]


# --- Requisito 5: reparto proporcional (el modo del boceto) -----------------


def _rutas(nombres: list[str]) -> list[Path]:
    return [Path(nombre) for nombre in nombres]


def test_repartir_proporcional_con_imagenes_exactas_es_uno_a_uno() -> None:
    imagenes = _rutas([f"img{indice}.png" for indice in range(4)])

    assert repartir_proporcional(4, imagenes) == [[imagen] for imagen in imagenes]


def test_repartir_proporcional_con_mas_imagenes_que_escenas_agrupa() -> None:
    imagenes = _rutas([f"img{indice}.png" for indice in range(7)])

    assert repartir_proporcional(3, imagenes) == [
        imagenes[0:3],
        imagenes[3:5],
        imagenes[5:7],
    ]


def test_repartir_proporcional_arrastra_el_desfase_del_boceto() -> None:
    """Replica el comportamiento que `caracterizacion_boceto` congela, a propósito.

    Con 10 escenas y 9 imágenes, a partir de la segunda escena cada una recibe
    la imagen de la escena anterior. Por eso esta función nunca es el default
    ni un fallback automático (D7).
    """
    imagenes = _rutas([f"img{indice}.png" for indice in range(9)])

    assert repartir_proporcional(10, imagenes) == [
        [imagenes[0]],
        [imagenes[0]],  # <- debería ser img1.png: el desfase del boceto
        [imagenes[1]],
        [imagenes[2]],
        [imagenes[3]],
        [imagenes[4]],
        [imagenes[5]],
        [imagenes[6]],
        [imagenes[7]],
        [imagenes[8]],
    ]


def test_repartir_proporcional_sin_escenas_devuelve_lista_vacia() -> None:
    assert repartir_proporcional(0, _rutas(["a.png"])) == []


def test_repartir_proporcional_sin_imagenes_devuelve_listas_vacias_por_escena() -> None:
    assert repartir_proporcional(3, []) == [[], [], []]


def test_ningun_modulo_de_kota_llama_a_repartir_proporcional() -> None:
    """Requisito 5: existe, pero ninguna ruta de Kota la usa (ni como fallback)."""
    usos = [
        modulo
        for modulo in RAIZ_DEL_PAQUETE.rglob("*.py")
        if modulo.name != "imagenes.py"
        and "repartir_proporcional" in modulo.read_text(encoding="utf-8")
    ]

    assert usos == []
