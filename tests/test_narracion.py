"""Tests de `kota.narracion`: síntesis por grupo de párrafo, no por escena.

Pocos y puntuales, siguiendo el criterio del resto del proyecto: camino feliz
(dos escenas del mismo grupo se sintetizan de una sola vez y quedan con
tiempos relativos correctos) + los casos límite reales (proveedor sin
tiempos, conteo de palabras que no coincide, cancelación entre grupos).
"""

from __future__ import annotations

import wave
from pathlib import Path

import pytest

from kota.core.esquema import Escena
from kota.narracion import (
    UMBRAL_PAUSA_LARGA,
    _huecos_largos,
    acortar_pausas_largas,
    cortar_bloque_en_escenas,
    sintetizar_narracion,
)
from kota.providers.base import PalabraConTiempo, ProveedorDeVoz, ResultadoSintesis
from kota.providers.falso import ProveedorDeVozFalso
from kota.providers.tiempos import duracion_estimada


def _wav_de_silencio(ruta: Path, duracion: float, tasa: int = 22050) -> None:
    ruta.parent.mkdir(parents=True, exist_ok=True)
    marcos = max(1, round(duracion * tasa))
    with wave.open(str(ruta), "wb") as archivo:
        archivo.setnchannels(1)
        archivo.setsampwidth(2)
        archivo.setframerate(tasa)
        archivo.writeframes(b"\x00\x00" * marcos)


def _duracion_de_wav(ruta: Path) -> float:
    with wave.open(str(ruta), "rb") as archivo:
        return archivo.getnframes() / archivo.getframerate()


def _escena(numero: int, texto: str, grupo: int | None) -> Escena:
    return Escena(numero=numero, texto=texto, grupo_de_sintesis=grupo)


# --- cortar_bloque_en_escenas -------------------------------------------------


def test_cortar_bloque_reparte_palabras_y_re_basa_los_tiempos() -> None:
    escenas = [_escena(1, "Hola mundo", 0), _escena(2, "Chau ahora", 0)]
    palabras = [
        PalabraConTiempo(texto="Hola", inicio=0.0, fin=0.3),
        PalabraConTiempo(texto="mundo", inicio=0.3, fin=0.6),
        PalabraConTiempo(texto="Chau", inicio=0.6, fin=0.9),
        PalabraConTiempo(texto="ahora", inicio=0.9, fin=1.2),
    ]

    duraciones, palabras_por_escena = cortar_bloque_en_escenas(escenas, palabras, 1.4)

    assert duraciones == pytest.approx([0.6, 0.8])  # la última llega hasta el fin del bloque
    assert [p.texto for p in palabras_por_escena[0]] == ["Hola", "mundo"]
    assert [p.texto for p in palabras_por_escena[1]] == ["Chau", "ahora"]
    # Relativos al inicio de CADA escena: la segunda arranca en 0.0, no en 0.6.
    assert palabras_por_escena[1][0].inicio == pytest.approx(0.0)
    assert palabras_por_escena[0][0].inicio == pytest.approx(0.0)


def test_primera_escena_absorbe_el_silencio_de_arranque_del_bloque() -> None:
    """Regresión real: el audio de un proveedor de verdad casi siempre trae un
    silencio antes de la primera palabra (edge-tts, medido: ~0,2 s). Si la
    primera escena no lo absorbe, `sum(duraciones)` sale más corto que el
    audio real y `kota.cli.armar_narracion` recorta esa diferencia del FINAL
    del bloque —se come el final de la última palabra en vez del silencio de
    arranque— y la narración se nota cada vez más desfasada bloque a bloque."""
    escenas = [_escena(1, "Hola mundo", 0), _escena(2, "Chau ahora", 0)]
    palabras = [
        PalabraConTiempo(texto="Hola", inicio=0.25, fin=0.55),  # silencio de arranque: 0.25 s
        PalabraConTiempo(texto="mundo", inicio=0.55, fin=0.85),
        PalabraConTiempo(texto="Chau", inicio=0.85, fin=1.15),
        PalabraConTiempo(texto="ahora", inicio=1.15, fin=1.45),
    ]
    duracion_del_bloque = 1.6  # incluye ~0.15 s de silencio final

    duraciones, palabras_por_escena = cortar_bloque_en_escenas(
        escenas, palabras, duracion_del_bloque
    )

    assert sum(duraciones) == pytest.approx(duracion_del_bloque)
    assert duraciones[0] == pytest.approx(0.85)  # 0.0 -> inicio de "Chau", silencio incluido
    # La primera palabra ya no arranca en 0.0 relativo: el silencio de
    # arranque queda ANTES de ella, no descontado.
    assert palabras_por_escena[0][0].inicio == pytest.approx(0.25)


def test_cortar_bloque_levanta_value_error_si_el_conteo_no_coincide() -> None:
    escenas = [_escena(1, "Hola mundo", 0)]
    palabras = [PalabraConTiempo(texto="Hola", inicio=0.0, fin=0.3)]  # falta "mundo"

    with pytest.raises(ValueError, match="palabra"):
        cortar_bloque_en_escenas(escenas, palabras, 0.6)


# --- sintetizar_narracion ------------------------------------------------------


def test_dos_escenas_del_mismo_grupo_se_sintetizan_en_una_sola_llamada(tmp_path: Path) -> None:
    proveedor = ProveedorDeVozFalso()
    escenas = [
        _escena(1, "Primera escena del grupo.", 0),
        _escena(2, "Segunda escena del mismo grupo.", 0),
    ]

    resultado = sintetizar_narracion(escenas, proveedor, carpeta_del_proyecto=tmp_path)

    assert resultado is not None
    assert proveedor.llamadas == 1
    assert resultado.tamanos_de_grupo == [2]
    assert len(resultado.audios_por_grupo) == 1
    assert len(resultado.duraciones) == 2
    assert len(resultado.palabras_por_escena) == 2
    # Las duraciones de las dos escenas suman la duración real del bloque.
    texto_del_bloque = "Primera escena del grupo. Segunda escena del mismo grupo."
    assert sum(resultado.duraciones) == pytest.approx(duracion_estimada(texto_del_bloque))
    # La segunda escena arranca en 0.0 relativo a sí misma.
    assert resultado.palabras_por_escena[1][0].inicio == pytest.approx(0.0)


def test_dos_grupos_distintos_dan_dos_llamadas_y_dos_audios(tmp_path: Path) -> None:
    proveedor = ProveedorDeVozFalso()
    escenas = [
        _escena(1, "Escena del primer grupo.", 0),
        _escena(2, "Escena del segundo grupo.", 1),
    ]

    resultado = sintetizar_narracion(escenas, proveedor, carpeta_del_proyecto=tmp_path)

    assert resultado is not None
    assert proveedor.llamadas == 2
    assert resultado.tamanos_de_grupo == [1, 1]
    assert len(resultado.audios_por_grupo) == 2


def test_escena_sin_grupo_es_su_propio_grupo_de_una(tmp_path: Path) -> None:
    proveedor = ProveedorDeVozFalso()
    escenas = [_escena(1, "Una escena suelta.", None), _escena(2, "Otra escena suelta.", None)]

    resultado = sintetizar_narracion(escenas, proveedor, carpeta_del_proyecto=tmp_path)

    assert resultado is not None
    assert proveedor.llamadas == 2
    assert resultado.tamanos_de_grupo == [1, 1]


def test_proveedor_sin_tiempos_reparte_por_silabas_a_nivel_de_bloque(tmp_path: Path) -> None:
    proveedor = ProveedorDeVozFalso(con_tiempos=False)
    escenas = [
        _escena(1, "Primera escena del grupo.", 0),
        _escena(2, "Segunda escena del mismo grupo.", 0),
    ]

    resultado = sintetizar_narracion(escenas, proveedor, carpeta_del_proyecto=tmp_path)

    assert resultado is not None
    assert len(resultado.palabras_por_escena[0]) == 4  # "Primera escena del grupo."
    assert len(resultado.palabras_por_escena[1]) == 5  # "Segunda escena del mismo grupo."
    texto_del_bloque = "Primera escena del grupo. Segunda escena del mismo grupo."
    assert sum(resultado.duraciones) == pytest.approx(duracion_estimada(texto_del_bloque))


def test_debe_cancelar_activado_tras_el_primer_grupo_corta_el_bucle(tmp_path: Path) -> None:
    proveedor = ProveedorDeVozFalso()
    escenas = [
        _escena(1, "Escena del primer grupo.", 0),
        _escena(2, "Escena del segundo grupo.", 1),
    ]
    llamadas_de_cancelar = 0

    def debe_cancelar() -> bool:
        nonlocal llamadas_de_cancelar
        llamadas_de_cancelar += 1
        return llamadas_de_cancelar > 1  # deja pasar el primer grupo, corta antes del segundo

    resultado = sintetizar_narracion(
        escenas, proveedor, carpeta_del_proyecto=tmp_path, debe_cancelar=debe_cancelar
    )

    assert resultado is None
    assert proveedor.llamadas == 1


def test_informar_progreso_se_llama_una_vez_por_grupo(tmp_path: Path) -> None:
    proveedor = ProveedorDeVozFalso()
    escenas = [
        _escena(1, "Escena del primer grupo.", 0),
        _escena(2, "Escena del segundo grupo.", 1),
    ]
    llamadas: list[tuple[int, int]] = []

    sintetizar_narracion(
        escenas,
        proveedor,
        carpeta_del_proyecto=tmp_path,
        informar_progreso=lambda g, total: llamadas.append((g, total)),
    )

    assert llamadas == [(1, 2), (2, 2)]


# --- _huecos_largos / acortar_pausas_largas -----------------------------------


def test_huecos_largos_ignora_el_espaciado_normal_entre_palabras() -> None:
    palabras = [
        PalabraConTiempo(texto="Hola", inicio=0.0, fin=0.3),
        PalabraConTiempo(texto="mundo", inicio=0.35, fin=0.6),  # 0.05s, normal
    ]

    assert _huecos_largos(palabras, UMBRAL_PAUSA_LARGA) == []


def test_huecos_largos_detecta_una_pausa_de_fin_de_oracion() -> None:
    palabras = [
        PalabraConTiempo(texto="Hola.", inicio=0.0, fin=0.3),
        PalabraConTiempo(texto="Chau.", inicio=1.3, fin=1.6),  # 1.0s, pausa real
    ]

    huecos = _huecos_largos(palabras, UMBRAL_PAUSA_LARGA)

    assert huecos == [(0, pytest.approx(1.0))]


def test_acortar_pausas_largas_sin_huecos_devuelve_todo_igual(tmp_path: Path) -> None:
    audio = tmp_path / "bloque.wav"
    _wav_de_silencio(audio, 1.0)
    palabras = [
        PalabraConTiempo(texto="Hola", inicio=0.0, fin=0.3),
        PalabraConTiempo(texto="mundo", inicio=0.35, fin=0.6),
    ]

    ruta, palabras_ajustadas, duracion = acortar_pausas_largas(
        audio, palabras, 1.0, tmp_path / "no_deberia_crearse.wav"
    )

    assert ruta == audio  # no se tocó ni se generó ningún archivo nuevo
    assert palabras_ajustadas == palabras
    assert duracion == 1.0
    assert not (tmp_path / "no_deberia_crearse.wav").exists()


def test_acortar_pausas_largas_recorta_el_silencio_y_reubica_las_palabras(
    tmp_path: Path,
) -> None:
    audio = tmp_path / "bloque.wav"
    _wav_de_silencio(audio, 3.0)
    palabras = [
        PalabraConTiempo(texto="Hola", inicio=0.1, fin=0.4),
        PalabraConTiempo(texto="mundo", inicio=1.9, fin=2.2),  # hueco real: 1.5s
    ]
    destino = tmp_path / "recortado.wav"

    ruta, palabras_ajustadas, duracion = acortar_pausas_largas(audio, palabras, 3.0, destino)

    assert ruta == destino
    assert destino.is_file()
    # 3.0s - (1.5s de hueco - 0.35s objetivo) = 1.85s.
    assert duracion == pytest.approx(1.85, abs=0.02)
    assert _duracion_de_wav(destino) == pytest.approx(duracion, abs=0.02)
    # Las palabras se re-ubican en la nueva línea de tiempo, nunca se pierden.
    assert [p.texto for p in palabras_ajustadas] == ["Hola", "mundo"]
    assert palabras_ajustadas[0].inicio == pytest.approx(0.1, abs=0.02)
    assert palabras_ajustadas[1].inicio == pytest.approx(0.75, abs=0.02)


class _ProveedorConHuecoLargo(ProveedorDeVoz):
    """Proveedor de prueba que devuelve un WAV real con un hueco de silencio
    real de más de un segundo entre dos palabras — lo que un `ProveedorDeVozFalso`
    nunca produce (su reparto por sílabas siempre da palabras contiguas), pero
    lo que edge-tts sí produce después de cada punto (ver el docstring de
    módulo de `kota.narracion`)."""

    @property
    def identificador(self) -> str:
        return "prueba-con-hueco"

    def sintetizar(self, texto: str, destino: Path) -> ResultadoSintesis:
        _wav_de_silencio(Path(destino), 3.0)
        return ResultadoSintesis(
            ruta=Path(destino),
            duracion=3.0,
            palabras=[
                PalabraConTiempo(texto="Primera", inicio=0.1, fin=0.4),
                PalabraConTiempo(texto="escena.", inicio=0.4, fin=0.7),
                PalabraConTiempo(texto="Segunda", inicio=2.2, fin=2.5),  # hueco: 1.5s
                PalabraConTiempo(texto="escena.", inicio=2.5, fin=2.8),
            ],
        )


def test_sintetizar_narracion_acorta_pausas_largas_con_tiempos_reales(tmp_path: Path) -> None:
    """De punta a punta: un bloque con una pausa real de 1.5s entre dos
    oraciones termina con esa pausa recortada a `PAUSA_OBJETIVO_TRAS_RECORTE`,
    y la segunda escena arranca en la nueva línea de tiempo más corta."""
    escenas = [
        _escena(1, "Primera escena.", 0),
        _escena(2, "Segunda escena.", 0),
    ]

    resultado = sintetizar_narracion(
        escenas, _ProveedorConHuecoLargo(), carpeta_del_proyecto=tmp_path
    )

    assert resultado is not None
    # 3.0s de bloque - (1.5s de hueco - 0.35s objetivo) = 1.85s en total.
    assert sum(resultado.duraciones) == pytest.approx(1.85, abs=0.02)
    # Sin recorte, la escena 1 duraría hasta el inicio original de "Segunda"
    # (2.2s de silencio real incluido). Con el recorte, mucho menos.
    assert resultado.duraciones[0] == pytest.approx(1.05, abs=0.02)
