"""Proveedor de voz: Azure Speech con la clave del usuario (tier F0, gratis).

Por qué existe (change ``voz-azure-f0``)
--------------------------------------------------------------------------------
``edge-tts`` le pega a un endpoint de Microsoft que no está publicado para este
uso y que ya se rompió varias veces. Azure Speech es el **mismo motor de voces
neuronales** (``es-AR-TomasNeural`` y compañía) por la puerta de adelante: el
tier F0 da 500.000 caracteres por mes sin costo con la clave del propio usuario.
Este proveedor es la salida de emergencia cuando el de arriba se cae, con el
mismo contrato (:class:`kota.providers.base.ProveedorDeVoz`) y el mismo MP3.

Decisión: SDK y no REST API
--------------------------------------------------------------------------------
Se usa el SDK ``azure-cognitiveservices-speech``. El endpoint REST de síntesis en
tiempo real (``/cognitiveservices/v1``) devuelve **solo los bytes del audio**: no
hay formato de salida ni cabecera que traiga marcas de tiempo por palabra. Por
REST los tiempos existen únicamente en la API de *batch synthesis* (crear un
trabajo, pollear hasta que termine y bajar un zip con el JSON de boundaries), que
es asincrónica y de latencia alta — inviable para sintetizar bloque por bloque. El
SDK expone el evento ``SpeechSynthesisWordBoundary`` durante la síntesis, que es
exactamente lo que Kota necesita para los subtítulos, así que el SDK gana a pesar
de ser una dependencia binaria más pesada. Por eso mismo es un extra opcional
(``voz-azure``) con import perezoso, igual que ``edge-tts``.

Secretos (claves de :mod:`kota.core.secretos`)
--------------------------------------------------------------------------------
- ``azure_speech_key`` — la clave de suscripción del recurso de Speech.
- ``azure_speech_region`` — la región del recurso (``"brazilsouth"``,
  ``"eastus"``, ...). Si falta, se usa :data:`REGION_POR_DEFECTO`; la clave no
  tiene default posible y su ausencia es un :class:`ErrorDeUsuario`.

Las dos se pueden pasar al constructor, que es el seam que permite testear sin
tocar el archivo de secretos real del usuario.

Gotchas
--------------------------------------------------------------------------------
- ``SpeechSynthesizer`` necesita ``audio_config=None`` **explícito**: el default
  del SDK es el parlante del sistema, y sin ese argumento la síntesis suena en
  vivo en la máquina del usuario además de escribirse al archivo.
- Los handlers de eventos corren en un hilo del SDK, pero todos los
  ``WordBoundary`` llegan antes de que ``.get()`` retorne, así que la lista ya
  está completa cuando se la lee.
- ``duration`` del evento y ``audio_duration`` del resultado son ``timedelta`` en
  el SDK de Python, mientras que ``audio_offset`` son ticks de 100 ns.
  :func:`_segundos` acepta las dos formas.
- A diferencia de ``edge-tts``, acá la duración es **real** (la informa el
  servicio en ``audio_duration``) y no una estimación por cantidad de palabras.
"""

from __future__ import annotations

from pathlib import Path
from types import ModuleType
from typing import Any
from xml.sax.saxutils import escape

from kota.core.errores import ErrorDeSistema, ErrorDeUsuario, KotaError
from kota.core.registro import obtener_logger
from kota.core.secretos import obtener_secreto
from kota.providers.base import (
    PalabraConTiempo,
    ProveedorDeVoz,
    ResultadoSintesis,
    validar_texto,
)
from kota.providers.edge_tts import formato_de_velocidad, restaurar_puntuacion
from kota.providers.tiempos import DURACION_MINIMA, duracion_estimada

logger = obtener_logger(__name__)

NOMBRE_DEL_PROVEEDOR = "azure-tts"
VOZ_POR_DEFECTO = "es-AR-TomasNeural"
"""Misma convención de ids que ``edge-tts``: son las mismas voces neuronales."""

IDIOMA_POR_DEFECTO = "es-AR"
"""``xml:lang`` de respaldo si el id de voz no tiene la forma ``idioma-REGION-...``."""

REGION_POR_DEFECTO = "eastus"
"""Región usada si el usuario guardó la clave pero no la región."""

CLAVE_DE_SUSCRIPCION = "azure_speech_key"
CLAVE_DE_REGION = "azure_speech_region"
"""Nombres de los secretos en ``secretos.json``."""

FORMATO_DE_AUDIO = "Audio24Khz48KBitRateMonoMp3"
"""Miembro de ``SpeechSynthesisOutputFormat``: MP3, igual contenedor que ``edge-tts``."""

UNIDADES_POR_SEGUNDO = 1e7
"""El SDK informa ``audio_offset`` en unidades de 100 ns (ticks)."""

TAMANO_MINIMO_DE_AUDIO = 1000
"""Bytes. Menos que esto es un "audio" que existe y dura 0 segundos."""

TIPO_DE_BOUNDARY_DE_PALABRA = "Word"
"""Los boundaries de oración y de puntuación se descartan (ver :func:`_es_palabra`)."""

_CODIGOS_DE_CLAVE_INVALIDA = frozenset({"AuthenticationFailure", "Forbidden"})
"""401 y 403 del servicio: la clave no sirve, y eso lo arregla el usuario."""

_CODIGOS_DE_CUOTA_AGOTADA = frozenset({"TooManyRequests"})
"""429: se terminaron los 500.000 caracteres del mes (o hay demasiadas llamadas)."""

_DECIMALES = 3


def idioma_de_voz(voz: str) -> str:
    """Deriva el ``xml:lang`` del id de voz: ``es-AR-TomasNeural`` -> ``es-AR``.

    Azure acepta SSML con un ``xml:lang`` que no coincida con la voz, pero
    mandarlo bien evita que el servicio elija otra pronunciación para los números
    y las abreviaturas. Si el id no tiene la forma esperada se usa
    :data:`IDIOMA_POR_DEFECTO` en vez de fallar: un id raro es problema del
    catálogo de voces, no una razón para no sintetizar.
    """
    partes = voz.split("-")
    if len(partes) >= 2 and partes[0] and partes[1]:
        return f"{partes[0]}-{partes[1]}"
    return IDIOMA_POR_DEFECTO


def construir_ssml(texto: str, voz: str, velocidad: str) -> str:
    """Arma el SSML de un bloque: una voz, una velocidad, el texto escapado.

    ``escape`` no es opcional: un guion que diga ``"3 < 5 & punto"`` rompe el XML
    y el servicio responde un error de sintaxis que no apunta al texto del
    usuario. La velocidad va como porcentaje relativo con signo (``"+10%"``), el
    mismo formato que usa ``edge-tts``, así que se reusa
    :func:`kota.providers.edge_tts.formato_de_velocidad`.
    """
    return (
        '<speak version="1.0" xmlns="http://www.w3.org/2001/10/synthesis" '
        f'xml:lang="{idioma_de_voz(voz)}">'
        f'<voice name="{voz}">'
        f'<prosody rate="{velocidad}">{escape(texto)}</prosody>'
        "</voice>"
        "</speak>"
    )


def _importar_sdk() -> ModuleType:
    """Importa el SDK de Azure Speech, o explica cómo instalarlo.

    Levanta:
        ErrorDeUsuario: con ``codigo="azure_sdk_no_instalado"`` si falta. Es de
            usuario y no de sistema porque hay una acción concreta que esta
            persona puede ejecutar: instalar el extra.
    """
    try:
        import azure.cognitiveservices.speech as sdk
    except ImportError as excepcion_original:
        raise ErrorDeUsuario(
            "La voz de Azure necesita el paquete «azure-cognitiveservices-speech», que no está "
            "instalado. Instalalo con: pip install kota[voz-azure]",
            codigo="azure_sdk_no_instalado",
        ) from excepcion_original
    return sdk


def _segundos(valor: object) -> float:
    """Convierte a segundos un tiempo del SDK: ``timedelta`` o ticks de 100 ns."""
    total = getattr(valor, "total_seconds", None)
    if callable(total):
        return float(total())
    if isinstance(valor, int | float):
        return float(valor) / UNIDADES_POR_SEGUNDO
    return 0.0


def _es_palabra(evento: Any) -> bool:
    """¿El evento es un boundary de **palabra** (y no de oración o puntuación)?

    Un boundary de oración abarca la frase entera: aceptarlo mezclaría ventanas
    solapadas con las de las palabras y los subtítulos quedarían superpuestos. Se
    compara por nombre del miembro del enum (y no con el enum del SDK) para no
    obligar a tener el SDK instalado solo para clasificar un evento. Un evento sin
    ``boundary_type`` se acepta: las versiones viejas del SDK solo emitían
    palabras.
    """
    tipo = getattr(evento, "boundary_type", None)
    if tipo is None:
        return True
    return TIPO_DE_BOUNDARY_DE_PALABRA in getattr(tipo, "name", str(tipo))


def _palabra_de_evento(evento: Any) -> PalabraConTiempo | None:
    """Convierte un ``SpeechSynthesisWordBoundary`` en :class:`PalabraConTiempo`.

    Devuelve ``None`` para lo que no sirve como palabra (otro tipo de boundary, o
    texto vacío), en vez de dejar que :class:`PalabraConTiempo` levante
    ``palabra_sin_texto`` y tire abajo una síntesis que por lo demás salió bien.
    """
    if not _es_palabra(evento):
        return None
    texto = getattr(evento, "text", "") or ""
    if not texto.strip():
        return None
    inicio = _segundos(getattr(evento, "audio_offset", 0))
    fin = inicio + _segundos(getattr(evento, "duration", 0))
    return PalabraConTiempo(
        texto=texto,
        inicio=round(inicio, _DECIMALES),
        fin=round(fin, _DECIMALES),
    )


class ProveedorDeVozAzure(ProveedorDeVoz):
    """Voz neuronal de Azure Speech. Devuelve MP3 con tiempos por palabra.

    Args:
        voz: Id de voz de Azure (``"es-AR-TomasNeural"``). Es un ``str`` libre:
            el catálogo con nombres lindos es de la capa de UI.
        velocidad: Porcentaje de variación de velocidad (``0``, ``-10``, ``20``).
        clave: Clave de suscripción. ``None`` (default) la busca en los secretos
            del usuario bajo :data:`CLAVE_DE_SUSCRIPCION`.
        region: Región del recurso. ``None`` la busca bajo
            :data:`CLAVE_DE_REGION` y si tampoco está usa
            :data:`REGION_POR_DEFECTO`.
        modulo: Módulo del SDK a usar. ``None`` lo importa perezosamente.
            Inyectarlo es el seam que permite testear el armado de la llamada sin
            red ni SDK instalado.
    """

    def __init__(
        self,
        *,
        voz: str = VOZ_POR_DEFECTO,
        velocidad: int | float | None = 0,
        clave: str | None = None,
        region: str | None = None,
        modulo: ModuleType | Any | None = None,
    ) -> None:
        self.voz = voz
        self.velocidad = formato_de_velocidad(velocidad)
        self._clave = clave
        self._region = region
        self._modulo = modulo

    @property
    def identificador(self) -> str:
        """Nombre del proveedor + voz + velocidad: todo lo que cambia el audio.

        La clave y la región **no** entran: la misma voz con la misma velocidad
        suena igual pagada con cualquier clave, y meterlas acá invalidaría toda la
        caché de audio cada vez que el usuario rota su clave (además de dejar un
        secreto en el nombre de un archivo).
        """
        return f"{NOMBRE_DEL_PROVEEDOR}:{self.voz}:{self.velocidad}"

    @property
    def extension_de_audio(self) -> str:
        """MP3, por :data:`FORMATO_DE_AUDIO` (convertir a WAV necesita FFmpeg)."""
        return ".mp3"

    def sintetizar(self, texto: str, destino: Path) -> ResultadoSintesis:
        """Sintetiza ``texto`` con Azure Speech y escribe el MP3 en ``destino``.

        Levanta:
            ErrorDeUsuario: ``texto_de_voz_vacio`` si el bloque está en blanco;
                ``azure_speech_sin_clave`` si no hay clave configurada;
                ``azure_speech_clave_invalida`` si el servicio la rechaza (401 o
                403); ``azure_sdk_no_instalado`` si falta el extra.
            ErrorDeSistema: ``voz_cuota_agotada`` si se agotó el tier gratuito
                (429), ``voz_no_disponible`` ante cualquier otro fallo de red o
                del servicio (con la causa en ``__cause__``), o ``voz_sin_audio``
                si el servicio devolvió un audio vacío.
        """
        validar_texto(texto)
        # Las credenciales se chequean **antes** de importar el SDK: sin clave, el
        # mensaje útil es "configurá tu clave", no "instalá este paquete".
        clave, region = self._credenciales()
        modulo = self._modulo if self._modulo is not None else _importar_sdk()
        destino = Path(destino)
        destino.parent.mkdir(parents=True, exist_ok=True)

        try:
            resultado, palabras = self._sintetizar(modulo, texto, clave, region)
        except KotaError:
            # Un error ya tipado sale tal cual: envolverlo en `voz_no_disponible`
            # perdería la precisión del `codigo`, que es todo el punto de tenerlo.
            raise
        except Exception as excepcion_original:
            raise ErrorDeSistema(
                "No se pudo generar la voz. Revisá tu conexión a internet.",
                codigo="voz_no_disponible",
            ) from excepcion_original

        self._verificar_resultado(modulo, resultado)
        destino.write_bytes(getattr(resultado, "audio_data", None) or b"")
        if destino.stat().st_size < TAMANO_MINIMO_DE_AUDIO:
            raise ErrorDeSistema(
                "El servicio de voz devolvió un audio vacío.",
                codigo="voz_sin_audio",
            )

        return self._resultado_de(resultado, palabras, texto, destino)

    def _credenciales(self) -> tuple[str, str]:
        """Resuelve (clave, región), del constructor o de los secretos del usuario.

        Se resuelve en cada síntesis y no en el constructor para que el proveedor
        se pueda construir (y listar en una UI) sin clave, y para que guardar la
        clave tenga efecto sin reconstruir nada.

        Levanta:
            ErrorDeUsuario: con ``codigo="azure_speech_sin_clave"`` si no hay clave.
        """
        clave = self._clave or obtener_secreto(CLAVE_DE_SUSCRIPCION)
        if not clave:
            raise ErrorDeUsuario(
                "No hay una clave de Azure Speech configurada. Creá un recurso de Speech "
                "gratuito (tier F0) en el portal de Azure y guardá su clave y su región en "
                "los ajustes de voz de Kota.",
                codigo="azure_speech_sin_clave",
            )
        region = self._region or obtener_secreto(CLAVE_DE_REGION) or REGION_POR_DEFECTO
        return clave, region

    def _sintetizar(
        self, modulo: Any, texto: str, clave: str, region: str
    ) -> tuple[Any, list[PalabraConTiempo]]:
        """Hace la síntesis y junta los tiempos por palabra en orden de llegada."""
        configuracion = modulo.SpeechConfig(subscription=clave, region=region)
        configuracion.set_speech_synthesis_output_format(
            getattr(modulo.SpeechSynthesisOutputFormat, FORMATO_DE_AUDIO)
        )
        # `audio_config=None` es obligatorio: el default del SDK es el parlante
        # del sistema y la síntesis se escucharía en vivo.
        sintetizador = modulo.SpeechSynthesizer(speech_config=configuracion, audio_config=None)

        palabras: list[PalabraConTiempo] = []

        def al_llegar_una_palabra(evento: Any) -> None:
            palabra = _palabra_de_evento(evento)
            if palabra is not None:
                palabras.append(palabra)

        sintetizador.synthesis_word_boundary.connect(al_llegar_una_palabra)
        ssml = construir_ssml(texto, self.voz, self.velocidad)
        return sintetizador.speak_ssml_async(ssml).get(), palabras

    def _verificar_resultado(self, modulo: Any, resultado: Any) -> None:
        """Traduce un resultado cancelado del SDK al error tipado que corresponde.

        El SDK **no levanta excepciones** cuando el servicio rechaza la llamada:
        devuelve un resultado con ``reason == Canceled`` y el detalle en
        ``cancellation_details``. Sin esta traducción, un 401 terminaría como
        "el servicio devolvió un audio vacío", que manda al usuario a buscar el
        problema en el lugar equivocado.
        """
        if resultado.reason == modulo.ResultReason.SynthesizingAudioCompleted:
            return

        detalles = getattr(resultado, "cancellation_details", None)
        codigo_del_sdk = getattr(getattr(detalles, "error_code", None), "name", "")
        logger.error(
            "Azure Speech canceló la síntesis (%s): %s",
            codigo_del_sdk or "sin código",
            getattr(detalles, "error_details", "") or "sin detalle",
        )

        if codigo_del_sdk in _CODIGOS_DE_CLAVE_INVALIDA:
            raise ErrorDeUsuario(
                "Azure rechazó tu clave de Speech. Revisá que la clave y la región sean las "
                "del recurso que creaste y volvé a guardarlas.",
                codigo="azure_speech_clave_invalida",
            )
        if codigo_del_sdk in _CODIGOS_DE_CUOTA_AGOTADA:
            raise ErrorDeSistema(
                "Se agotó la cuota gratuita de voz de Azure de este mes. Probá de nuevo más "
                "tarde o usá la otra voz.",
                codigo="voz_cuota_agotada",
            )
        raise ErrorDeSistema(
            "No se pudo generar la voz. Revisá tu conexión a internet.",
            codigo="voz_no_disponible",
        )

    def _resultado_de(
        self,
        resultado: Any,
        palabras: list[PalabraConTiempo],
        texto: str,
        destino: Path,
    ) -> ResultadoSintesis:
        """Arma el :class:`ResultadoSintesis`: duración real y puntuación restaurada.

        La duración sale de ``audio_duration`` (la informa el servicio, así que es
        exacta) y cae al ``fin`` de la última palabra o a una estimación por
        cantidad de palabras si el SDK no la trajo.

        Los tiempos pasan por
        :func:`kota.providers.edge_tts.restaurar_puntuacion`: Azure informa las
        palabras sin la puntuación del texto original, igual que ``edge-tts``, y
        un subtítulo sin comas ni puntos se nota en el primer segundo de video. El
        SDK también trae ``text_offset``, que permitiría cortar el texto original
        exacto, pero con entrada SSML ese offset es contra el **SSML** y no contra
        el texto — recalcularlo sería más frágil que reusar el algoritmo que ya
        está probado.
        """
        duracion = _segundos(getattr(resultado, "audio_duration", None))

        if not palabras:
            logger.warning("Azure Speech no devolvió tiempos por palabra; se usará una estimación.")
            return ResultadoSintesis(
                ruta=destino,
                duracion=duracion if duracion > 0 else duracion_estimada(texto),
                palabras=None,
            )

        con_puntuacion = restaurar_puntuacion(palabras, texto)
        return ResultadoSintesis(
            ruta=destino,
            duracion=max(duracion, con_puntuacion[-1].fin, DURACION_MINIMA),
            palabras=con_puntuacion,
        )
