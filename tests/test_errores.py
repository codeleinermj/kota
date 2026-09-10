"""Tests de la jerarquía de excepciones tipadas de `kota.core.errores`."""

from kota.core.errores import ErrorDeSistema, ErrorDeUsuario, KotaError


def test_kota_error_guarda_mensaje_y_codigo_por_defecto_none() -> None:
    error = KotaError("mensaje genérico")
    assert str(error) == "mensaje genérico"
    assert error.mensaje == "mensaje genérico"
    assert error.codigo is None


def test_error_de_usuario_es_kota_error_con_mensaje_en_espanol() -> None:
    error = ErrorDeUsuario("Falta la imagen de la escena 3.")
    assert isinstance(error, KotaError)
    assert str(error) == "Falta la imagen de la escena 3."


def test_error_de_usuario_acepta_codigo_opcional() -> None:
    error = ErrorDeUsuario("Ajuste inválido.", codigo="ajuste_invalido")
    assert error.codigo == "ajuste_invalido"


def test_error_de_sistema_es_kota_error_con_codigo() -> None:
    error = ErrorDeSistema("No se pudo generar el video.", codigo="ffmpeg_no_encontrado")
    assert isinstance(error, KotaError)
    assert error.codigo == "ffmpeg_no_encontrado"


def test_error_de_sistema_encadena_la_causa_original() -> None:
    original = FileNotFoundError("ffmpeg no está en el PATH")

    try:
        try:
            raise original
        except FileNotFoundError as excepcion_original:
            raise ErrorDeSistema(
                "No se pudo generar el video.",
                codigo="ffmpeg_no_encontrado",
            ) from excepcion_original
    except ErrorDeSistema as error:
        assert error.__cause__ is original
        assert isinstance(error.__cause__, FileNotFoundError)
    else:
        raise AssertionError("se esperaba que ErrorDeSistema se propagara")


def test_error_de_sistema_sin_causa_explicita_no_tiene_cause() -> None:
    error = ErrorDeSistema("Fallo desconocido.")
    assert error.__cause__ is None
