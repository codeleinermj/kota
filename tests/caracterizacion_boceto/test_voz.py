"""Tests de caracterización de `videofacil/motor/voz.py` (el boceto, no `kota`).

Congelan el reparto aproximado de tiempos por palabra (`palabras_aproximadas`, usado
cuando el proveedor de voz no da tiempos exactos) y la restauración de puntuación
sobre palabras "planas" que devuelve edge-tts (`_restaurar_puntuacion`). No cubrimos
`generar_voces`, `_edge` ni `_eleven`: hacen red y disco (TTS real, FFmpeg), fuera del
alcance de tests de caracterización de lógica pura.
"""

from motor import voz


def test_palabras_aproximadas_reparte_segun_largo_de_cada_palabra() -> None:
    """El tiempo de cada palabra es proporcional a (largo_de_la_palabra + 2)."""
    resultado = voz.palabras_aproximadas("a bb ccc", 0.0, 6.0)
    assert resultado == [
        {"t": "a", "ini": 0.0, "fin": 1.5},
        {"t": "bb", "ini": 1.5, "fin": 3.5},
        {"t": "ccc", "ini": 3.5, "fin": 6.0},
    ]


def test_palabras_aproximadas_texto_vacio_devuelve_lista_vacia() -> None:
    """Un texto vacío (o solo espacios) no produce ninguna palabra."""
    assert voz.palabras_aproximadas("", 0.0, 3.0) == []
    assert voz.palabras_aproximadas("   ", 0.0, 3.0) == []


def test_palabras_aproximadas_una_sola_palabra_ocupa_toda_la_ventana() -> None:
    """Con una sola palabra, ocupa la ventana [ini, fin] completa."""
    assert voz.palabras_aproximadas("Hola", 1.0, 2.0) == [{"t": "Hola", "ini": 1.0, "fin": 2.0}]


def test_restaurar_puntuacion_recupera_mayuscula_y_signos_del_texto_original() -> None:
    """edge-tts devuelve palabras en minúscula y sin puntuación; se recuperan del texto
    original buscando una coincidencia normalizada dentro de una ventana de 4 tokens."""
    palabras = [
        {"t": "hola", "ini": 0.0, "fin": 0.3},
        {"t": "mundo", "ini": 0.3, "fin": 0.6},
        {"t": "cruel", "ini": 0.6, "fin": 1.0},
    ]
    resultado = voz._restaurar_puntuacion(palabras, "Hola, mundo cruel.")
    assert resultado == [
        {"t": "Hola,", "ini": 0.0, "fin": 0.3},
        {"t": "mundo", "ini": 0.3, "fin": 0.6},
        {"t": "cruel.", "ini": 0.6, "fin": 1.0},
    ]


def test_restaurar_puntuacion_conserva_tiempos_si_no_encuentra_coincidencia() -> None:
    """Si ninguna palabra del texto original coincide dentro de la ventana, se conserva
    la palabra tal cual vino (sin puntuación), sin romper ni perder el tiempo."""
    palabras = [{"t": "xyz", "ini": 0.0, "fin": 0.3}]
    resultado = voz._restaurar_puntuacion(palabras, "Hola mundo.")
    assert resultado == [{"t": "xyz", "ini": 0.0, "fin": 0.3}]
