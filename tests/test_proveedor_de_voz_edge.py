"""Tests de `kota.providers.edge_tts`: armado de la llamada, puntuación y errores.

Requisitos 3, 4 y 8 de la propuesta de `core-voz-enchufable`.

**Ningún test de este archivo hace red ni necesita `edge-tts` instalada**: el
módulo de la librería se inyecta como un doble por el constructor (D5). Los casos
de puntuación son los equivalentes a los congelados en
`tests/caracterizacion_boceto/test_voz.py` para el boceto, expresados sobre los
modelos de Kota.
"""

from __future__ import annotations

import sys
import tomllib
from collections.abc import AsyncIterator, Iterable
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from kota.core.errores import ErrorDeSistema, ErrorDeUsuario
from kota.providers import edge_tts as modulo_edge
from kota.providers.base import PalabraConTiempo
from kota.providers.edge_tts import (
    BOUNDARY_DE_PALABRA,
    TAMANO_MINIMO_DE_AUDIO,
    ProveedorDeVozEdge,
    formato_de_velocidad,
    restaurar_puntuacion,
)

RAIZ_DEL_REPO = Path(__file__).resolve().parents[1]
AUDIO = {"type": "audio", "data": b"\x00" * (TAMANO_MINIMO_DE_AUDIO + 200)}


def _boundary(texto: str, offset: int, duracion: int) -> dict[str, Any]:
    """Un evento `WordBoundary` como lo manda la librería (unidades de 100 ns)."""
    return {"type": BOUNDARY_DE_PALABRA, "text": texto, "offset": offset, "duration": duracion}


def _modulo_doble(
    trozos: Iterable[dict[str, Any]],
    *,
    acepta_boundary: bool = True,
    explota: Exception | None = None,
) -> tuple[Any, dict[str, Any]]:
    """Devuelve (doble del módulo `edge_tts`, registro de cómo se lo llamó)."""
    registro: dict[str, Any] = {}

    class Comunicacion:
        def __init__(
            self, texto: str, voz: str, rate: str | None = None, boundary: str | None = None
        ) -> None:
            if boundary is not None and not acepta_boundary:
                raise TypeError("boundary no soportado en esta versión")
            registro.update(texto=texto, voz=voz, rate=rate, boundary=boundary)

        async def stream(self) -> AsyncIterator[dict[str, Any]]:
            if explota is not None:
                raise explota
            for trozo in trozos:
                yield trozo

    return SimpleNamespace(Communicate=Comunicacion), registro


# --- Requisito 3: armado de la llamada ---------------------------------------


def test_arma_la_llamada_pidiendo_tiempos_por_palabra(tmp_path: Path) -> None:
    modulo, registro = _modulo_doble([AUDIO, _boundary("hola", 0, 3_000_000)])
    proveedor = ProveedorDeVozEdge(voz="es-MX-JorgeNeural", velocidad=-10, modulo=modulo)

    proveedor.sintetizar("Hola.", tmp_path / "a.mp3")

    assert registro == {
        "texto": "Hola.",
        "voz": "es-MX-JorgeNeural",
        "rate": "-10%",
        "boundary": BOUNDARY_DE_PALABRA,
    }


def test_una_version_vieja_de_la_libreria_sintetiza_sin_tiempos(tmp_path: Path) -> None:
    """Si `boundary` no es soportado se reintenta sin él (fallback del boceto)."""
    modulo, registro = _modulo_doble([AUDIO], acepta_boundary=False)

    resultado = ProveedorDeVozEdge(modulo=modulo).sintetizar("Hola mundo.", tmp_path / "a.mp3")

    assert registro["boundary"] is None
    assert resultado.palabras is None
    assert resultado.duracion > 0


def test_escribe_los_bytes_de_audio_en_orden(tmp_path: Path) -> None:
    trozos = [
        {"type": "audio", "data": b"AAA"},
        _boundary("hola", 0, 3_000_000),
        {"type": "audio", "data": b"\x01" * TAMANO_MINIMO_DE_AUDIO},
    ]
    modulo, _ = _modulo_doble(trozos)
    destino = tmp_path / "a.mp3"

    ProveedorDeVozEdge(modulo=modulo).sintetizar("Hola.", destino)

    assert destino.read_bytes() == b"AAA" + b"\x01" * TAMANO_MINIMO_DE_AUDIO


def test_los_tiempos_salen_de_los_offsets_en_unidades_de_cien_nanosegundos(
    tmp_path: Path,
) -> None:
    modulo, _ = _modulo_doble(
        [AUDIO, _boundary("hola", 0, 3_000_000), _boundary("mundo", 5_000_000, 2_500_000)]
    )

    resultado = ProveedorDeVozEdge(modulo=modulo).sintetizar("Hola mundo.", tmp_path / "a.mp3")

    assert resultado.palabras == [
        PalabraConTiempo(texto="Hola", inicio=0.0, fin=0.3),
        PalabraConTiempo(texto="mundo.", inicio=0.5, fin=0.75),
    ]
    assert resultado.duracion == 0.75


def test_sin_eventos_de_palabra_la_duracion_es_estimada(tmp_path: Path) -> None:
    modulo, _ = _modulo_doble([AUDIO])

    resultado = ProveedorDeVozEdge(modulo=modulo).sintetizar("una dos tres", tmp_path / "a.mp3")

    assert resultado.palabras is None
    assert resultado.duracion == pytest.approx(3 / 2.5)


def test_el_identificador_incluye_voz_y_velocidad() -> None:
    assert ProveedorDeVozEdge(voz="es-AR-ElenaNeural", velocidad=20).identificador == (
        "edge-tts:es-AR-ElenaNeural:+20%"
    )
    assert ProveedorDeVozEdge().extension_de_audio == ".mp3"


@pytest.mark.parametrize(
    ("valor", "esperado"), [(0, "+0%"), (None, "+0%"), (10, "+10%"), (-25, "-25%"), (7.9, "+7%")]
)
def test_formato_de_velocidad(valor: object, esperado: str) -> None:
    assert formato_de_velocidad(valor) == esperado  # type: ignore[arg-type]


# --- Requisito 4: restauración de puntuación ---------------------------------


def test_restaura_mayuscula_y_signos_del_texto_original() -> None:
    """Caso equivalente al congelado del boceto: las palabras vienen planas."""
    palabras = [
        PalabraConTiempo(texto="hola", inicio=0.0, fin=0.3),
        PalabraConTiempo(texto="mundo", inicio=0.3, fin=0.6),
        PalabraConTiempo(texto="cruel", inicio=0.6, fin=1.0),
    ]

    resultado = restaurar_puntuacion(palabras, "Hola, mundo cruel.")

    assert [(palabra.texto, palabra.inicio, palabra.fin) for palabra in resultado] == [
        ("Hola,", 0.0, 0.3),
        ("mundo", 0.3, 0.6),
        ("cruel.", 0.6, 1.0),
    ]


def test_conserva_la_palabra_y_sus_tiempos_si_no_encuentra_coincidencia() -> None:
    palabras = [PalabraConTiempo(texto="xyz", inicio=0.0, fin=0.3)]

    resultado = restaurar_puntuacion(palabras, "Hola mundo.")

    assert [(palabra.texto, palabra.inicio, palabra.fin) for palabra in resultado] == [
        ("xyz", 0.0, 0.3)
    ]


def test_una_palabra_sin_caracteres_de_palabra_no_consume_tokens() -> None:
    """El guard del boceto: `"" in cualquier_cosa` es True y desalinearía todo."""
    palabras = [
        PalabraConTiempo(texto="...", inicio=0.0, fin=0.1),
        PalabraConTiempo(texto="hola", inicio=0.1, fin=0.4),
    ]

    resultado = restaurar_puntuacion(palabras, "Hola mundo.")

    assert [palabra.texto for palabra in resultado] == ["...", "Hola"]


def test_tolera_que_el_servicio_parta_una_palabra() -> None:
    """Se compara con `in` y no con `==` justamente para esto."""
    palabras = [PalabraConTiempo(texto="veinti", inicio=0.0, fin=0.3)]

    resultado = restaurar_puntuacion(palabras, "veintitrés pesos.")

    assert resultado[0].texto == "veintitrés"


def test_no_retrocede_el_puntero_de_tokens() -> None:
    """Una palabra repetida toma el token siguiente, no el primero del texto."""
    palabras = [
        PalabraConTiempo(texto="no", inicio=0.0, fin=0.2),
        PalabraConTiempo(texto="no", inicio=0.2, fin=0.4),
    ]

    resultado = restaurar_puntuacion(palabras, "No, no.")

    assert [palabra.texto for palabra in resultado] == ["No,", "no."]


# --- Requisito 4: errores ----------------------------------------------------


def test_sin_la_libreria_instalada_es_un_error_de_usuario_accionable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`None` en `sys.modules` hace fallar el import sin depender del entorno."""
    monkeypatch.setitem(sys.modules, "edge_tts", None)

    with pytest.raises(ErrorDeUsuario) as error:
        ProveedorDeVozEdge().sintetizar("Hola.", tmp_path / "a.mp3")

    assert error.value.codigo == "edge_tts_no_instalado"
    assert "voz-edge" in error.value.mensaje


def test_el_modulo_propio_no_importa_la_libreria_al_cargarse() -> None:
    """El import es perezoso: `import kota.providers.edge_tts` funciona sin la librería."""
    assert not hasattr(modulo_edge, "edge_tts")


def test_un_fallo_de_red_es_error_de_sistema_con_la_causa_encadenada(tmp_path: Path) -> None:
    original = ConnectionResetError("se cortó")
    modulo, _ = _modulo_doble([], explota=original)

    with pytest.raises(ErrorDeSistema) as error:
        ProveedorDeVozEdge(modulo=modulo).sintetizar("Hola.", tmp_path / "a.mp3")

    assert error.value.codigo == "voz_no_disponible"
    assert error.value.__cause__ is original


def test_un_audio_sospechosamente_chico_es_error_de_sistema(tmp_path: Path) -> None:
    """Del boceto: un MP3 de 200 bytes es un video mudo con subtítulos que corren."""
    modulo, _ = _modulo_doble([{"type": "audio", "data": b"\x00" * 10}])

    with pytest.raises(ErrorDeSistema) as error:
        ProveedorDeVozEdge(modulo=modulo).sintetizar("Hola.", tmp_path / "a.mp3")

    assert error.value.codigo == "voz_sin_audio"


def test_texto_vacio_no_llega_al_servicio(tmp_path: Path) -> None:
    modulo, registro = _modulo_doble([AUDIO])

    with pytest.raises(ErrorDeUsuario) as error:
        ProveedorDeVozEdge(modulo=modulo).sintetizar("  ", tmp_path / "a.mp3")

    assert error.value.codigo == "texto_de_voz_vacio"
    assert registro == {}


# --- Requisito 8: la dependencia es opcional ---------------------------------


def test_edge_tts_solo_esta_como_extra_opcional() -> None:
    datos = tomllib.loads((RAIZ_DEL_REPO / "pyproject.toml").read_text(encoding="utf-8"))
    proyecto = datos["project"]
    extras = proyecto["optional-dependencies"]

    assert not any("edge-tts" in dependencia for dependencia in proyecto["dependencies"])
    assert not any("edge-tts" in dependencia for dependencia in extras["dev"])
    assert any("edge-tts" in dependencia for dependencia in extras["voz-edge"])
