"""Tests del asistente web (change ``ui-asistente``).

Pocos y puntuales, a propósito: esto es sobre todo frontend (HTML/CSS/JS sin
build), así que acá solo se prueba lo que es responsabilidad del servidor —
que Flask sirva la plantilla y los estáticos correctamente — y no la lógica
de las rutas ``/api/...`` (ya cubiertas en ``test_api.py``) ni interacción de
UI (clicks, ``EventSource``), que se verifica corriendo la app de verdad.
"""

from __future__ import annotations

import pytest

from kota.api.app import crear_app


@pytest.fixture
def cliente(kota_datos_tmp):
    app = crear_app()
    app.config["TESTING"] = True
    with app.test_client() as client:
        yield client


def test_index_responde_200_con_titulo(cliente):
    respuesta = cliente.get("/")
    assert respuesta.status_code == 200
    assert "Kota" in respuesta.get_data(as_text=True)


def test_index_referencia_sus_propios_estaticos(cliente):
    cuerpo = cliente.get("/").get_data(as_text=True)
    assert "/static/app.js" in cuerpo
    assert "/static/style.css" in cuerpo


def test_index_incluye_los_tres_pasos_del_asistente(cliente):
    cuerpo = cliente.get("/").get_data(as_text=True)
    assert 'data-paso="1"' in cuerpo
    assert 'data-paso="2"' in cuerpo
    assert 'data-paso="3"' in cuerpo


def test_estatico_app_js_se_sirve_como_javascript(cliente):
    respuesta = cliente.get("/static/app.js")
    assert respuesta.status_code == 200
    assert "javascript" in respuesta.content_type


def test_estatico_api_js_se_sirve(cliente):
    respuesta = cliente.get("/static/api.js")
    assert respuesta.status_code == 200


def test_estatico_style_css_se_sirve_como_css(cliente):
    respuesta = cliente.get("/static/style.css")
    assert respuesta.status_code == 200
    assert "css" in respuesta.content_type


def test_estatico_inexistente_404(cliente):
    respuesta = cliente.get("/static/no-existe.js")
    assert respuesta.status_code == 404
