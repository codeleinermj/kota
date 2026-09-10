"""Tests de caracterización de `videofacil/motor/subtitulos.py` (el boceto, no `kota`).

Congelan cómo `agrupar` arma frases de subtítulos a partir de palabras con tiempos, y
el formato exacto que produce `exportar_srt`. No cubrimos `dibujar` (usa PIL para
componer una imagen final): es puramente de renderizado y no aporta lógica nueva que
haya que congelar para el port. `agrupar` y `exportar_srt` sí son lógica pura.
"""

from motor import subtitulos


def _palabras():
    # Frase con puntuación intermedia y un hueco de 0.05s antes de la última palabra,
    # para poder congelar tanto el corte por puntuación como el cierre de huecos.
    return [
        {"t": "Hola,", "ini": 0.0, "fin": 0.3},
        {"t": "mundo", "ini": 0.3, "fin": 0.6},
        {"t": "cruel", "ini": 0.6, "fin": 1.0},
        {"t": "y", "ini": 1.0, "fin": 1.1},
        {"t": "hermoso.", "ini": 1.1, "fin": 1.6},
        {"t": "Adios", "ini": 1.65, "fin": 2.0},
    ]


def test_agrupar_corta_de_inmediato_en_palabra_con_puntuacion_final() -> None:
    """Una palabra que termina en '.', ',', etc. cierra el grupo YA, aunque sea la única.

    Esto significa que 'agrupar' no arma siempre grupos de hasta max_palabras: una
    palabra sola con puntuación al final (ej. 'Hola,') se convierte en su propio grupo.
    """
    frases = subtitulos.agrupar(_palabras(), max_palabras=3, max_letras=22)
    assert frases == [
        {"texto": "Hola,", "ini": 0.0, "fin": 0.3},
        {"texto": "mundo cruel y", "ini": 0.3, "fin": 1.1},
        {"texto": "hermoso.", "ini": 1.1, "fin": 1.65},
        {"texto": "Adios", "ini": 1.65, "fin": 2.0},
    ]


def test_agrupar_respeta_max_letras_por_encima_de_max_palabras() -> None:
    """Con `max_letras` más chico, el grupo se cierra por longitud de texto antes de llegar
    a `max_palabras`."""
    frases = subtitulos.agrupar(_palabras(), max_palabras=3, max_letras=10)
    assert frases == [
        {"texto": "Hola,", "ini": 0.0, "fin": 0.3},
        {"texto": "mundo cruel", "ini": 0.3, "fin": 1.0},
        {"texto": "y hermoso.", "ini": 1.0, "fin": 1.65},
        {"texto": "Adios", "ini": 1.65, "fin": 2.0},
    ]


def test_agrupar_cierra_huecos_menores_a_0_6s_entre_frases_consecutivas() -> None:
    """Si el hueco entre el fin de una frase y el inicio de la siguiente es < 0.6s, el
    fin de la primera se estira hasta el inicio de la siguiente (evita parpadeos)."""
    frases = subtitulos.agrupar(_palabras(), max_palabras=3, max_letras=22)
    # "hermoso." termina en 1.6 en los datos de entrada, pero el hueco real hasta
    # "Adios" (que arranca en 1.65) es de solo 0.05s, así que se estira a 1.65.
    assert frases[2]["fin"] == 1.65


def test_exportar_srt_formato_exacto(tmp_path) -> None:
    """El .srt generado usa índices desde 1, timestamps 'HH:MM:SS,mmm' y un bloque en
    blanco entre subtítulos."""
    frases = subtitulos.agrupar(_palabras(), max_palabras=3, max_letras=22)
    destino = tmp_path / "salida.srt"
    subtitulos.exportar_srt(frases, destino)
    contenido = destino.read_text(encoding="utf-8")
    assert contenido == (
        "1\n00:00:00,000 --> 00:00:00,300\nHola,\n\n"
        "2\n00:00:00,300 --> 00:00:01,100\nmundo cruel y\n\n"
        "3\n00:00:01,100 --> 00:00:01,650\nhermoso.\n\n"
        "4\n00:00:01,650 --> 00:00:02,000\nAdios\n"
    )
