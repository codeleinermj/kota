"""Tests de caracterización de `videofacil/motor/escenas.py` (el boceto, no `kota`).

Congelan el comportamiento ACTUAL de la división de guion en escenas y del reparto
de imágenes, tal como están hoy en el boceto, para tenerlos documentados antes de
portar esta lógica a `src/kota/` en un change futuro. No son tests de `kota`: si el
comportamiento del boceto parece "raro", es intencional — se documenta, no se arregla.
"""

from motor import escenas

# --- dividir_guion -----------------------------------------------------------


def test_dividir_guion_filtra_titulos_markdown() -> None:
    """Una línea que empieza con '#' (título markdown) se descarta, no se narra."""
    texto = "# Introducción\nEste es el guion real de la escena inicial."
    assert escenas.dividir_guion(texto, modo="parrafos") == [
        "Este es el guion real de la escena inicial."
    ]


def test_dividir_guion_limpia_negrita_e_indicaciones() -> None:
    """Los '**negrita**' se borran (sin dejar espacio) y las '[indicaciones]' se quitan enteras."""
    texto = "Hola **mundo** [música épica] esto es una prueba."
    assert escenas.dividir_guion(texto, modo="parrafos") == ["Hola mundo esto es una prueba."]


def test_dividir_guion_quita_prefijo_de_escena_y_viñeta() -> None:
    """Un prefijo tipo 'Escena 1:' se quita junto con la viñeta/negrita de la línea."""
    texto = "- Escena 1: Hola **mundo**, bienvenidos."
    assert escenas._limpiar_linea(texto) == "Hola mundo, bienvenidos."


def test_dividir_guion_parrafo_normal_separa_por_linea_en_blanco() -> None:
    """Dos párrafos separados por una línea en blanco producen dos escenas en modo 'parrafos'."""
    texto = "Primer parrafo de prueba.\n\nSegundo parrafo distinto."
    assert escenas.dividir_guion(texto, modo="parrafos") == [
        "Primer parrafo de prueba.",
        "Segundo parrafo distinto.",
    ]


def test_dividir_guion_modo_auto_parte_oracion_muy_larga() -> None:
    """En modo 'auto' (default), una oración larga sin puntuación se parte en dos trozos."""
    texto = "Uno dos tres cuatro cinco seis siete ocho nueve diez once doce trece catorce quince."
    assert escenas.dividir_guion(texto) == [
        "Uno dos tres cuatro cinco seis siete ocho",
        "nueve diez once doce trece catorce quince.",
    ]


# --- repartir_imagenes (incluye el bug conocido de sincronía) ----------------


def test_repartir_imagenes_con_imagenes_exactas_es_1_a_1() -> None:
    """Con tantas imágenes como escenas, cada escena recibe exactamente una, en orden."""
    imagenes = [f"img{k}.png" for k in range(4)]
    assert escenas.repartir_imagenes(4, imagenes) == [
        ["img0.png"],
        ["img1.png"],
        ["img2.png"],
        ["img3.png"],
    ]


def test_repartir_imagenes_con_mas_imagenes_que_escenas_agrupa_proporcional() -> None:
    """Con más imágenes que escenas, el reparto proporcional agrupa varias imágenes por escena."""
    imagenes = [f"img{k}.png" for k in range(7)]
    assert escenas.repartir_imagenes(3, imagenes) == [
        ["img0.png", "img1.png", "img2.png"],
        ["img3.png", "img4.png"],
        ["img5.png", "img6.png"],
    ]


def test_repartir_imagenes_con_una_imagen_faltante_desplaza_todo_el_resto() -> None:
    """BUG CONOCIDO: ver PLAN.md sección de sincronía.

    Con más escenas que imágenes (falta una sola imagen, ej. Flow no la generó), el
    reparto proporcional de `repartir_imagenes` NO hace una correspondencia 1:1 por
    número: a partir de la escena 1 (índice 1), cada escena recibe la imagen de la
    escena ANTERIOR, no la suya. El error no se queda en la escena que falta: se
    desparrama por el resto del video (documentado en PLAN.md con el caso real de
    200 escenas / 199 imágenes). Este test congela ese comportamiento actual, no lo
    corrige — la corrección (correspondencia 1:1 con aviso de faltantes) es un
    change futuro de `kota`.
    """
    imagenes = [f"img{k}.png" for k in range(9)]
    asignacion = escenas.repartir_imagenes(10, imagenes)
    assert asignacion == [
        ["img0.png"],
        ["img0.png"],  # <- debería ser img1.png: ya arrancó desfasada una imagen atrás
        ["img1.png"],
        ["img2.png"],
        ["img3.png"],
        ["img4.png"],
        ["img5.png"],
        ["img6.png"],
        ["img7.png"],
        ["img8.png"],
    ]


def test_repartir_imagenes_sin_escenas_devuelve_lista_vacia() -> None:
    """Con 0 escenas no hay nada que asignar, devuelve lista vacía (no rompe)."""
    assert escenas.repartir_imagenes(0, ["a.png"]) == []


def test_repartir_imagenes_sin_imagenes_devuelve_listas_vacias_por_escena() -> None:
    """Sin imágenes, cada escena recibe una lista vacía (no una excepción)."""
    assert escenas.repartir_imagenes(3, []) == [[], [], []]


# --- funciones internas: _oraciones, _partir_larga, _partir_palabras, _agrupar --


def test_oraciones_corta_despues_de_punto_signo_y_puntos_suspensivos() -> None:
    """`_oraciones` corta después de '.', '!', '?' y '…' seguidos de espacio."""
    texto = "Hola. Como estas? Bien... Vamos!"
    assert escenas._oraciones(texto) == ["Hola.", "Como estas?", "Bien...", "Vamos!"]


def test_partir_larga_corta_primero_por_comas_si_los_trozos_ya_quedan_cortos() -> None:
    """Si partir por comas ya deja trozos cortos, `_partir_larga` no los parte más."""
    frase = (
        "Primero vamos a ver el paisaje, despues entramos a la casa abandonada, "
        "y finalmente escapamos corriendo"
    )
    assert escenas._partir_larga(frase, 8) == [
        "Primero vamos a ver el paisaje,",
        "despues entramos a la casa abandonada,",
        "y finalmente escapamos corriendo",
    ]


def test_partir_larga_sin_comas_delega_en_partir_palabras() -> None:
    """Una oración larga sin comas (un solo trozo) se reparte palabra por palabra."""
    frase = (
        "uno dos tres cuatro cinco seis y siete ocho nueve diez once doce trece "
        "catorce quince dieciseis"
    )
    assert escenas._partir_larga(frase, 8) == [
        "uno dos tres cuatro cinco seis y siete",
        "ocho nueve diez once doce trece catorce quince dieciseis",
    ]


def test_partir_palabras_reparte_en_trozos_parejos_evitando_cortar_tras_palabra_debil() -> None:
    """`_partir_palabras` corta en trozos parejos, evitando dejar 'sueltas' palabras débiles."""
    frase = (
        "uno dos tres cuatro cinco seis y siete ocho nueve diez once doce trece "
        "catorce quince dieciseis"
    )
    palabras = frase.split()
    assert escenas._partir_palabras(palabras, 8) == [
        "uno dos tres cuatro cinco seis y siete",
        "ocho nueve diez once doce trece catorce quince dieciseis",
    ]


def test_agrupar_interno_junta_piezas_hasta_alcanzar_el_objetivo() -> None:
    """`_agrupar` va sumando piezas a la escena actual hasta llegar (o pasar) el objetivo."""
    piezas = ["uno dos tres", "cuatro cinco", "seis siete ocho nueve diez", "once doce"]
    assert escenas._agrupar(piezas, 8) == [
        "uno dos tres cuatro cinco seis siete ocho nueve diez",
        "once doce",
    ]
