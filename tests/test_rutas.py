"""Tests de `kota.core.rutas`: resolución de la raíz de datos configurable.

Ninguno de estos tests toca la carpeta real del usuario: los que necesitan
el default por SO monkeypatchean `sys.platform` y las variables de entorno
relevantes, sin crear nada en disco (solo se verifica el `Path` devuelto).
"""

from __future__ import annotations

from pathlib import Path

from kota.core import rutas


def test_raiz_de_datos_respeta_kota_datos_seteada(kota_datos_tmp: Path) -> None:
    assert rutas.raiz_de_datos() == kota_datos_tmp


def test_raiz_de_datos_aplica_expanduser(monkeypatch) -> None:
    monkeypatch.setenv("KOTA_DATOS", "~")
    assert rutas.raiz_de_datos() == Path("~").expanduser()


def test_raiz_de_datos_ignora_kota_datos_vacia(monkeypatch) -> None:
    monkeypatch.setattr(rutas.sys, "platform", "linux")
    monkeypatch.delenv("XDG_DATA_HOME", raising=False)
    monkeypatch.setenv("KOTA_DATOS", "")
    assert rutas.raiz_de_datos() == Path.home() / ".local" / "share" / "kota"


def test_raiz_de_datos_ignora_kota_datos_en_blanco(monkeypatch) -> None:
    monkeypatch.setattr(rutas.sys, "platform", "linux")
    monkeypatch.delenv("XDG_DATA_HOME", raising=False)
    monkeypatch.setenv("KOTA_DATOS", "   ")
    assert rutas.raiz_de_datos() == Path.home() / ".local" / "share" / "kota"


def test_raiz_de_datos_default_windows_usa_localappdata(monkeypatch) -> None:
    monkeypatch.delenv("KOTA_DATOS", raising=False)
    monkeypatch.setattr(rutas.sys, "platform", "win32")
    monkeypatch.setenv("LOCALAPPDATA", r"C:\Users\prueba\AppData\Local")
    assert rutas.raiz_de_datos() == Path(r"C:\Users\prueba\AppData\Local") / "Kota"


def test_raiz_de_datos_windows_sin_localappdata_usa_fallback(monkeypatch) -> None:
    monkeypatch.delenv("KOTA_DATOS", raising=False)
    monkeypatch.setattr(rutas.sys, "platform", "win32")
    monkeypatch.delenv("LOCALAPPDATA", raising=False)
    assert rutas.raiz_de_datos() == Path.home() / "AppData" / "Local" / "Kota"


def test_raiz_de_datos_default_macos(monkeypatch) -> None:
    monkeypatch.delenv("KOTA_DATOS", raising=False)
    monkeypatch.setattr(rutas.sys, "platform", "darwin")
    assert rutas.raiz_de_datos() == Path.home() / "Library" / "Application Support" / "Kota"


def test_raiz_de_datos_default_linux_con_xdg(monkeypatch) -> None:
    monkeypatch.delenv("KOTA_DATOS", raising=False)
    monkeypatch.setattr(rutas.sys, "platform", "linux")
    monkeypatch.setenv("XDG_DATA_HOME", str(Path("/tmp/xdg-data")))
    assert rutas.raiz_de_datos() == Path("/tmp/xdg-data") / "kota"


def test_raiz_de_datos_default_linux_sin_xdg(monkeypatch) -> None:
    monkeypatch.delenv("KOTA_DATOS", raising=False)
    monkeypatch.setattr(rutas.sys, "platform", "linux")
    monkeypatch.delenv("XDG_DATA_HOME", raising=False)
    assert rutas.raiz_de_datos() == Path.home() / ".local" / "share" / "kota"


def test_raiz_de_datos_default_no_deriva_de_ubicacion_del_codigo(monkeypatch) -> None:
    monkeypatch.delenv("KOTA_DATOS", raising=False)
    monkeypatch.setattr(rutas.sys, "platform", "linux")
    monkeypatch.setenv("XDG_DATA_HOME", str(Path("/tmp/xdg-data")))

    carpeta_del_codigo = Path(rutas.__file__).resolve().parent
    assert carpeta_del_codigo not in rutas.raiz_de_datos().parents


def test_carpeta_de_proyectos_esta_bajo_la_raiz(kota_datos_tmp: Path) -> None:
    assert rutas.carpeta_de_proyectos() == kota_datos_tmp / "proyectos"


def test_archivo_de_secretos_esta_bajo_la_raiz(kota_datos_tmp: Path) -> None:
    assert rutas.archivo_de_secretos() == kota_datos_tmp / "secretos.json"


def test_carpeta_de_cache_de_voz_esta_dentro_del_proyecto(tmp_path: Path) -> None:
    """La caché de voz vive en `<proyecto>/audio/voz` (change core-voz-enchufable, D11)."""
    assert rutas.carpeta_de_cache_de_voz(tmp_path) == tmp_path / "audio" / "voz"


def test_carpeta_de_cache_de_voz_no_crea_nada_en_disco(tmp_path: Path) -> None:
    """Es composición pura de rutas: la carpeta la crea quien escribe."""
    carpeta = rutas.carpeta_de_cache_de_voz(tmp_path)

    assert not carpeta.exists()
    assert list(tmp_path.iterdir()) == []
