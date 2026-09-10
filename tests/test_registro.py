"""Tests de la configuración central de logging de `kota.core.registro`."""

import logging

from kota.core import registro


def test_obtener_logger_devuelve_logger_con_el_nombre_pedido() -> None:
    logger = registro.obtener_logger("kota.core.pruebas")
    assert isinstance(logger, logging.Logger)
    assert logger.name == "kota.core.pruebas"


def test_logger_loguea_en_los_tres_niveles_sin_explotar(caplog) -> None:
    logger = registro.obtener_logger(__name__)
    with caplog.at_level(logging.DEBUG):
        logger.debug("comando de ejemplo")
        logger.info("progreso de ejemplo")
        logger.error("fallo de ejemplo")

    mensajes = [registro_de_log.message for registro_de_log in caplog.records]
    assert "comando de ejemplo" in mensajes
    assert "progreso de ejemplo" in mensajes
    assert "fallo de ejemplo" in mensajes


def test_configurar_logging_es_idempotente() -> None:
    registro.configurar_logging()
    cantidad_tras_primera_llamada = len(logging.getLogger().handlers)

    registro.configurar_logging()
    registro.configurar_logging(nivel=logging.DEBUG)

    assert len(logging.getLogger().handlers) == cantidad_tras_primera_llamada
