"""Jerarquía de excepciones tipadas del dominio de Kota.

Decisión de diseño (change ``logging-y-errores-tipados``)
-----------------------------------------------------------
Estas excepciones son la base sobre la que se va a construir *todo* el
núcleo (`kota.core`) de acá en adelante: pipeline de proyecto, ejecutor de
FFmpeg, motor de escenas, providers de TTS/imagen, etc.

Se eligió una jerarquía de **dos ramas** en vez de una excepción plana o de
muchas subclases granulares por tipo de fallo:

- :class:`ErrorDeUsuario` — algo que el usuario puede corregir por su cuenta
  (falta un archivo, un ajuste inválido, falta la imagen de una escena).
  Su mensaje está pensado para mostrarse **tal cual** en una CLI o una API:
  en español, sin jerga técnica ni rutas internas del sistema de archivos.
- :class:`ErrorDeSistema` — algo que falló por fuera del control del
  usuario (FFmpeg no encontrado, timeout, fallo de red, permisos del SO).
  Puede (y en general debe) encadenar la excepción técnica original con
  ``raise ErrorDeSistema(...) from original`` para no perder el traceback
  de diagnóstico, pero el mensaje de cara al usuario se mantiene separado
  del detalle técnico — el ``__cause__`` es para logs/soporte, no para UI.

¿Por qué solo dos ramas y no una subclase por tipo de error (p. ej.
``ImagenFaltanteError``, ``FFmpegNoEncontradoError``, ...)? Multiplicar
subclases obliga a los consumidores (CLI, API HTTP) a mantener un `except`
por cada una, o a volver a la trampa que este change evita: inspeccionar
el tipo o el texto del mensaje para decidir qué hacer. En cambio, cada
excepción lleva un campo ``codigo`` — un string corto y estable (p. ej.
``"imagen_faltante"``, ``"ffmpeg_no_encontrado"``) — que las capas futuras
(API HTTP, CLI) pueden mapear directamente a un status code o una salida
de terminal, sin parsear nada. ``codigo`` es opcional: el dominio puede
lanzar errores sin código todavía y agregarlo cuando un consumidor
concreto lo necesite, sin romper la jerarquía.

Lo que **no** va acá: texto de wizard, nombres de pasos de UI ("paso 1",
"tocá «Dividir en escenas»") o cualquier otra cosa que asuma un consumidor
particular. Estas excepciones son de dominio puro y agnósticas de si
quien las atrapa es una CLI, una API web o un test. Esto es exactamente
lo que el boceto anterior (``videofacil``) no hacía: mezclaba
``RuntimeError`` genéricos con textos de UI en español dentro de la
lógica de dominio, y el código que atrapaba esos errores tenía que
adivinar el tipo real comparando substrings del mensaje
(``if "API key" in str(e)``). Con ``codigo`` tipado, ese patrón deja de
ser necesario.
"""

from __future__ import annotations


class KotaError(Exception):
    """Excepción base de todo el dominio de Kota.

    Args:
        mensaje: Texto del error. Para :class:`ErrorDeUsuario` debe estar
            en español y ser apto para mostrarse directamente al usuario
            final. Para :class:`ErrorDeSistema` es la descripción de alto
            nivel de lo que falló; el detalle técnico va en la causa
            encadenada (``__cause__``), no en este texto.
        codigo: Identificador corto y estable (snake_case) que capas
            futuras (API HTTP, CLI) pueden usar para mapear el error a un
            status code o una salida de terminal sin parsear el mensaje.
            Opcional: ``None`` cuando todavía no hace falta distinguir
            programáticamente este error de otros de la misma rama.
    """

    def __init__(self, mensaje: str, *, codigo: str | None = None) -> None:
        super().__init__(mensaje)
        self.mensaje = mensaje
        self.codigo = codigo

    def __str__(self) -> str:
        return self.mensaje


class ErrorDeUsuario(KotaError):
    """Algo que el usuario puede corregir: falta un archivo, un ajuste
    inválido, falta la imagen de una escena, etc.

    El ``mensaje`` es la única fuente de verdad de cara al usuario: debe
    estar en español, sin jerga técnica ni rutas internas del sistema de
    archivos, listo para mostrarse tal cual en una CLI o en una API.
    """


class ErrorDeSistema(KotaError):
    """Algo que falló por fuera del control del usuario: FFmpeg no
    encontrado, timeout, fallo de red, permisos del sistema operativo.

    Se espera encadenar la excepción técnica original para diagnóstico:

        try:
            ejecutar_ffmpeg(comando)
        except FileNotFoundError as excepcion_original:
            raise ErrorDeSistema(
                "No se pudo generar el video.",
                codigo="ffmpeg_no_encontrado",
            ) from excepcion_original

    ``from excepcion_original`` deja la excepción técnica disponible en
    ``__cause__`` para logs y soporte, sin filtrarla al ``mensaje`` que
    eventualmente ve el usuario.
    """
