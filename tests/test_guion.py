"""Tests de `kota.core.guion`: división pura del guion en escenas numeradas.

Requisitos 1 y 2 de la propuesta. Son tests **propios** de Kota, no una copia
de `tests/caracterizacion_boceto/test_escenas.py`: el boceto tiraba los títulos
`#` a la basura y permitía que una escena cruzara el límite de un capítulo, y
acá el título se conserva como `capitulo` y corta la división (D3).
"""

from __future__ import annotations

from pathlib import Path

import pytest

from kota.core import guion
from kota.core.guion import MODO_PARRAFOS, dividir_guion


def _textos(texto: str, **opciones: object) -> list[str]:
    return [escena.texto for escena in dividir_guion(texto, **opciones)]  # type: ignore[arg-type]


# --- Requisito 1: división ---------------------------------------------------


def test_dos_parrafos_en_modo_parrafos_dan_dos_escenas_numeradas() -> None:
    texto = "Primer parrafo de prueba.\n\nSegundo parrafo distinto."

    escenas = dividir_guion(texto, modo=MODO_PARRAFOS)

    assert [(escena.numero, escena.texto) for escena in escenas] == [
        (1, "Primer parrafo de prueba."),
        (2, "Segundo parrafo distinto."),
    ]


def test_oracion_larga_en_modo_auto_se_parte_en_escenas_del_tamano_esperado() -> None:
    texto = "Uno dos tres cuatro cinco seis siete ocho nueve diez once doce trece catorce quince."

    escenas = dividir_guion(texto, segundos_por_imagen=3.0)

    assert [escena.texto for escena in escenas] == [
        "Uno dos tres cuatro cinco seis siete ocho",
        "nueve diez once doce trece catorce quince.",
    ]


def test_el_corte_no_cae_inmediatamente_despues_de_una_palabra_debil() -> None:
    """El corte ideal caería después de «de»; la heurística se desplaza una palabra.

    Con `objetivo == 8`, el corte parejo de estas 16 palabras cae en el índice
    8, es decir justo después de «de». `PENALIDAD_TRAS_PALABRA_DEBIL` hace que
    gane el corte de al lado, que cierra con «noche».
    """
    texto = "casa perro gato mesa silla libro árbol de noche luna sol mar río monte valle cielo"

    escenas = dividir_guion(texto, segundos_por_imagen=3.0)

    assert len(escenas) == 2
    assert escenas[0].texto.endswith("de noche")
    for escena in escenas:
        assert escena.texto.split()[-1].lower() not in guion.PALABRAS_DEBILES


def test_dos_oraciones_completas_distintas_no_se_juntan_en_una_escena() -> None:
    """Bug real reportado por el usuario con su propio guion: dos oraciones
    completas y cortas ("impusieron el corralito..." + "miles de personas
    salieron a protestar") entraban juntas en el presupuesto de palabras y
    Kota las metía en una sola escena — una sola imagen para dos ideas
    distintas, que se ve como desfase entre lo que se narra y lo que se
    muestra. Con `objetivo` suficiente para que las dos entrarían juntas,
    ahora quedan en escenas separadas."""
    texto = (
        'El gobierno impuso el llamado "corralito", que limito el retiro de dinero de los '
        "bancos. Miles de personas salieron a las calles a protestar."
    )
    # objetivo = round(6.5 * 2.5) = 16 palabras: las dos oraciones (15 + 9 =
    # 24 palabras) entrarían juntas en una sola escena con la regla vieja.
    escenas = dividir_guion(texto, segundos_por_imagen=6.5)

    assert len(escenas) == 2
    assert escenas[0].texto.endswith("bancos.")
    assert escenas[1].texto == "Miles de personas salieron a las calles a protestar."


def test_oracion_larga_partida_por_comas_sigue_agrupandose_sin_el_freno_nuevo() -> None:
    """El freno de "no juntar oraciones completas" no debe frenar el
    agrupado de los TROZOS de una misma oración larga (los que
    `_partir_larga` cortó por comas): esos trozos no terminan en punto, así
    que siguen juntándose hasta el objetivo como antes."""
    texto = (
        "Ese modelo, que llevaba una decada funcionando, habia logrado controlar la "
        "inflacion, pero tambien habia generado un fuerte endeudamiento, desempleo y una "
        "economia cada vez menos competitiva en la region."
    )
    escenas = dividir_guion(texto, segundos_por_imagen=6.5)

    # Una sola oración larga: se parte por comas y se reagrupa según el
    # objetivo, nunca en una escena por cada coma.
    assert len(escenas) < len(texto.split(","))


def test_oraciones_cortas_seguidas_dan_una_escena_por_oracion() -> None:
    """El caso general que motiva el freno: con oraciones de longitud normal
    (cada una ya por encima del piso de "no huérfana"), el objetivo de
    palabras pasa a ser un techo que rara vez se cruza sumando más de una
    oración — no un piso que haya que rellenar juntando las que hagan
    falta. (Oraciones más cortas que el piso de huérfana siguen
    juntándose a propósito — ver la regla de huérfanas — no es este caso.)
    """
    texto = (
        "Argentina vivió una crisis económica muy fuerte. "
        "El desempleo aumentó de forma alarmante. "
        "La gente perdió gran parte de sus ahorros."
    )

    escenas = dividir_guion(texto, segundos_por_imagen=6.5)

    assert [escena.texto for escena in escenas] == [
        "Argentina vivió una crisis económica muy fuerte.",
        "El desempleo aumentó de forma alarmante.",
        "La gente perdió gran parte de sus ahorros.",
    ]


# --- grupo_de_sintesis (change `narracion-fluida-por-parrafo`) --------------


def test_escenas_del_mismo_parrafo_comparten_grupo_de_sintesis() -> None:
    """Tres oraciones de un mismo párrafo (sin línea en blanco entre ellas)
    se sintetizan como un solo bloque continuo: comparten `grupo_de_sintesis`,
    aunque la heurística las haya dividido en tres escenas."""
    texto = (
        "Argentina vivió una crisis económica muy fuerte. "
        "El desempleo aumentó de forma alarmante. "
        "La gente perdió gran parte de sus ahorros."
    )

    escenas = dividir_guion(texto, segundos_por_imagen=6.5)

    assert len(escenas) == 3
    assert len({escena.grupo_de_sintesis for escena in escenas}) == 1
    assert escenas[0].grupo_de_sintesis is not None


def test_escenas_de_parrafos_distintos_tienen_grupos_de_sintesis_distintos() -> None:
    texto = "Primer parrafo con algo de texto.\n\nSegundo parrafo con otra idea distinta."

    escenas = dividir_guion(texto, segundos_por_imagen=6.5)

    assert len(escenas) == 2
    assert escenas[0].grupo_de_sintesis != escenas[1].grupo_de_sintesis


def test_titulo_en_el_medio_corta_tambien_el_grupo_de_sintesis() -> None:
    texto = "Antes del titulo.\n# Medio\nDespues del titulo."

    escenas = dividir_guion(texto)

    assert escenas[0].grupo_de_sintesis != escenas[1].grupo_de_sintesis


def test_modo_parrafos_da_un_grupo_de_sintesis_por_escena() -> None:
    texto = "Primer parrafo.\n\nSegundo parrafo distinto."

    escenas = dividir_guion(texto, modo=MODO_PARRAFOS)

    assert [escena.grupo_de_sintesis for escena in escenas] == [0, 1]


def test_limpieza_quita_negrita_subrayado_indicaciones_vineta_y_prefijo() -> None:
    texto = "- Escena 3: Hola **mundo** __otra vez__ [música épica] esto es."

    assert _textos(texto, modo=MODO_PARRAFOS) == ["Hola mundo otra vez esto es."]


def test_limpieza_colapsa_los_espacios() -> None:
    texto = "Hola    mundo\tde     prueba."

    assert _textos(texto, modo=MODO_PARRAFOS) == ["Hola mundo de prueba."]


def test_numeracion_consecutiva_desde_1() -> None:
    texto = "\n\n".join(f"Parrafo numero {numero} del guion." for numero in range(1, 8))

    escenas = dividir_guion(texto, modo=MODO_PARRAFOS)

    assert [escena.numero for escena in escenas] == list(range(1, 8))


def test_segundos_por_imagen_mas_chico_da_mas_escenas_y_mas_grande_menos() -> None:
    texto = " ".join(f"palabra{numero}" for numero in range(1, 121)) + "."

    cortas = dividir_guion(texto, segundos_por_imagen=2.0)
    medias = dividir_guion(texto, segundos_por_imagen=4.0)
    largas = dividir_guion(texto, segundos_por_imagen=12.0)

    assert len(cortas) > len(medias) > len(largas)


@pytest.mark.parametrize("texto_vacio", ["", "   ", "\n\n\t  \n", "[solo una indicación]"])
def test_guion_vacio_devuelve_lista_vacia_sin_excepcion(texto_vacio: str) -> None:
    assert dividir_guion(texto_vacio) == []


def test_guion_solo_con_titulos_devuelve_lista_vacia() -> None:
    assert dividir_guion("# Uno\n## Dos\n") == []


def test_ninguna_escena_queda_con_texto_vacio() -> None:
    texto = (
        "# Introducción\n\n- **Primer** punto [pausa]\n\n> Segundo punto, un poco más largo.\n\n"
        "Escena 4: tercer punto final.\n"
    )

    escenas = dividir_guion(texto)

    assert escenas
    for escena in escenas:
        assert escena.texto.strip() == escena.texto
        assert escena.texto


# --- Requisito 2: títulos como capítulo --------------------------------------


def test_titulo_al_inicio_queda_como_capitulo_de_la_escena_1_y_no_se_narra() -> None:
    texto = "# Introducción\nHoy vamos a ver tres trucos."

    escenas = dividir_guion(texto)

    assert escenas[0].capitulo == "Introducción"
    assert "Introducción" not in escenas[0].texto
    assert escenas[0].texto == "Hoy vamos a ver tres trucos."


def test_titulo_en_el_medio_corta_la_division() -> None:
    texto = "Antes del titulo.\n# Medio\nDespues del titulo."

    escenas = dividir_guion(texto)

    assert [(escena.texto, escena.capitulo) for escena in escenas] == [
        ("Antes del titulo.", None),
        ("Despues del titulo.", "Medio"),
    ]
    for escena in escenas:
        assert not ("Antes" in escena.texto and "Despues" in escena.texto)


def test_guion_sin_titulos_deja_todos_los_capitulos_en_none() -> None:
    texto = "Primera idea del video.\n\nSegunda idea del video.\n\nTercera idea del video."

    escenas = dividir_guion(texto, modo=MODO_PARRAFOS)

    assert all(escena.capitulo is None for escena in escenas)


def test_dos_titulos_seguidos_conservan_el_ultimo_y_loguean_warning(
    caplog: pytest.LogCaptureFixture,
) -> None:
    texto = "# Parte uno\n## Sección detallada\nEsto sí se narra."

    with caplog.at_level("WARNING"):
        escenas = dividir_guion(texto)

    assert [(escena.texto, escena.capitulo) for escena in escenas] == [
        ("Esto sí se narra.", "Sección detallada")
    ]
    assert any("Parte uno" in registro.getMessage() for registro in caplog.records)


def test_titulo_al_final_sin_texto_se_descarta_con_warning_y_el_resto_queda_intacto(
    caplog: pytest.LogCaptureFixture,
) -> None:
    texto = "Primera idea del video.\n\nSegunda idea del video.\n\n# Cierre pendiente"

    with caplog.at_level("WARNING"):
        escenas = dividir_guion(texto, modo=MODO_PARRAFOS)

    assert [(escena.numero, escena.texto, escena.capitulo) for escena in escenas] == [
        (1, "Primera idea del video.", None),
        (2, "Segunda idea del video.", None),
    ]
    assert any("Cierre pendiente" in r.getMessage() for r in caplog.records)


@pytest.mark.parametrize("marca", ["#", "##", "###", "######"])
def test_cualquier_nivel_de_titulo_se_trata_igual(marca: str) -> None:
    texto = f"{marca} Mi capítulo\nTexto narrado de la escena."

    escenas = dividir_guion(texto)

    assert escenas[0].capitulo == "Mi capítulo"


def test_capitulos_devuelve_los_pares_numero_titulo() -> None:
    texto = "# Uno\nPrimera idea del video.\n\n# Dos\nSegunda idea del video."

    escenas = dividir_guion(texto, modo=MODO_PARRAFOS)

    assert guion.capitulos(escenas) == [(1, "Uno"), (2, "Dos")]


# --- Pureza ------------------------------------------------------------------


def test_dividir_guion_no_escribe_nada_en_disco(tmp_path: Path) -> None:
    """No necesita `kota_datos_tmp`: la función es pura, no toca el proyecto."""
    dividir_guion("# Título\nUn guion cualquiera, con varias palabras adentro.")

    assert list(tmp_path.iterdir()) == []
