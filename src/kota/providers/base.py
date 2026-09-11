"""Contrato de voz de Kota: qué le pide el sistema a un proveedor de TTS.

Decisión central (change ``core-voz-enchufable``, D1 en la propuesta)
--------------------------------------------------------------------------------
:class:`ProveedorDeVoz` sabe **una sola cosa**::

    sintetizar(texto: str, destino: Path) -> ResultadoSintesis

No sabe —ni le importa— si ``texto`` es una escena completa, una oración o un
párrafo. **La interfaz es agnóstica de la granularidad de síntesis**, y eso es
deliberado: el plan original dejaba abierto sintetizar por oración o por párrafo
"si la Fase 0 confirma que la voz por escena suena cortada", y esa evidencia
todavía no existe. Elegir la granularidad ahora sería elegir dos veces: una a
ciegas y otra cuando la prueba diga algo distinto; y la segunda vez es caraísima
si la granularidad quedó horneada en la interfaz (un ``sintetizar_escena(escena)``
obliga a tocar *todos* los proveedores para pasar a oraciones).

Con este contrato, pasar de "una llamada por escena" a "una llamada por oración"
es, del lado del proveedor, **exactamente la misma llamada hecha más veces con
strings más cortos**: no cambia la firma, no cambia el resultado, y no cambia la
caché (que es por bloque de texto, :mod:`kota.providers.cache`). Todo el cambio
queda contenido en la capa orquestadora, que **todavía no se construye**: es el
change ``core-plan-de-render``. El default de fábrica (hoy el boceto hace una
llamada por escena) lo decide quien llame al proveedor, no este módulo.

Si algún día hace falta control fino de prosodia (SSML, pausas explícitas), eso
entra como parámetro del **constructor** del proveedor —como ya entran la voz y
la velocidad— y no como parámetro de :meth:`ProveedorDeVoz.sintetizar`.

¿ABC y no ``Protocol``? (D3)
--------------------------------------------------------------------------------
Tres razones: el test de conformidad se escribe ``isinstance(...)`` y una
subclase incompleta falla **al instanciarse** (con ``Protocol`` el error aparece
recién cuando alguien la llama); hay comportamiento compartido real y no solo
tipos (:func:`validar_texto`); y la lista de proveedores de Kota es cerrada y
propia — ``Protocol`` se gana el sueldo cuando hay que aceptar objetos de
terceros que no pueden heredar de nuestra clase, y no es el caso.

Mapeo de errores (D9)
--------------------------------------------------------------------------------
Un proveedor **nunca** deja salir una excepción cruda de su librería ni un
``RuntimeError`` con texto de UI adentro (lo que hacía el boceto, y que obligaba
a decidir con ``if "API key" in str(e)``):

- :class:`~kota.core.errores.ErrorDeUsuario` — hay una acción concreta que esta
  persona puede ejecutar: ``texto_de_voz_vacio``, ``edge_tts_no_instalado``, y
  en el futuro ``api_key_invalida``.
- :class:`~kota.core.errores.ErrorDeSistema` — no depende del usuario:
  ``voz_no_disponible`` (red o librería, con la causa encadenada),
  ``voz_sin_audio``, ``escritura_de_audio_fallida``, y los errores de validación
  de los modelos de acá.

Reintentos y paralelismo **no** viven en el proveedor: son de quien hace N
llamadas y sabe cuánto tiempo total tiene. El ``codigo`` del error es justamente
lo que esa capa necesita para decidir si vale la pena reintentar.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from pathlib import Path

from pydantic import BaseModel, ConfigDict, field_validator, model_validator

from kota.core.errores import ErrorDeSistema, ErrorDeUsuario


def validar_texto(texto: object) -> str:
    """Valida el texto de un bloque a sintetizar y lo devuelve.

    Es la única validación compartida por todos los proveedores, y está acá
    para que ninguno se la olvide: un texto en blanco llega igual a la API
    externa, que responde un audio de 0 segundos o un error técnico, y el
    usuario termina viendo "el servicio de voz falló" cuando lo que pasó es
    que el bloque estaba vacío.

    Levanta:
        ErrorDeUsuario: con ``codigo="texto_de_voz_vacio"`` si no es un texto
            o queda vacío tras ``strip()``.
    """
    if not isinstance(texto, str) or not texto.strip():
        raise ErrorDeUsuario(
            "No hay texto para convertir en voz.",
            codigo="texto_de_voz_vacio",
        )
    return texto


class PalabraConTiempo(BaseModel):
    """Una palabra hablada con su ventana de tiempo, en segundos desde el inicio
    del audio del bloque.

    Es Pydantic y no un ``dataclass`` por el mismo criterio que separa
    ``Escena`` de ``CambioDeDivision`` en :mod:`kota.core`: lo que cruza un
    borde —acá, números que manda un servicio externo y que después viajan a un
    JSON de caché— se valida en el modelo.

    La validación importa porque estos tiempos terminan en subtítulos, muy
    lejos de acá: un ``fin < inicio`` no revienta en la síntesis, revienta en el
    render o (peor) no revienta y produce un subtítulo que parpadea.
    """

    model_config = ConfigDict(extra="forbid")

    texto: str
    inicio: float
    fin: float

    @field_validator("texto", mode="before")
    @classmethod
    def _validar_campo_texto(cls, valor: object) -> str:
        if not isinstance(valor, str) or not valor.strip():
            raise ErrorDeSistema(
                "El proveedor de voz devolvió una palabra sin texto.",
                codigo="palabra_sin_texto",
            )
        return valor

    @model_validator(mode="after")
    def _validar_ventana_de_tiempo(self) -> PalabraConTiempo:
        if self.inicio < 0 or self.fin < self.inicio:
            raise ErrorDeSistema(
                "El proveedor de voz devolvió tiempos de palabra inconsistentes.",
                codigo="tiempos_de_palabra_invalidos",
            )
        return self


class ResultadoSintesis(BaseModel):
    """Lo que devuelve una síntesis: el audio, cuánto dura y (si hay) los tiempos.

    ``ruta`` **no** se llama ``ruta_wav`` a propósito: el contenedor depende del
    proveedor. El falso escribe WAV (módulo ``wave``, stdlib) y ``edge-tts``
    devuelve MP3, que convertir necesita FFmpeg —que Kota todavía no tiene—. Un
    campo llamado ``ruta_wav`` con un MP3 adentro es una mentira en el nombre, y
    el nombre es lo que lee quien viene después. La extensión la elige el
    llamador al armar ``destino``, y el proveedor la declara en
    :attr:`ProveedorDeVoz.extension_de_audio`.

    ``palabras is None`` significa **"este proveedor no da tiempos"**, y es la
    señal de que hay que usar
    :func:`kota.providers.tiempos.repartir_palabras_por_silabas`. Una lista
    vacía se rechaza: un bloque sintetizado tiene por lo menos una palabra, así
    que ``[]`` solo puede ser un proveedor que quiso decir ``None`` y se
    equivocó — y dejarlo pasar le regala un bug al consumidor, que chequea
    ``is None`` y se queda sin subtítulos en silencio.
    """

    model_config = ConfigDict(extra="forbid")

    ruta: Path
    duracion: float
    palabras: list[PalabraConTiempo] | None = None

    @model_validator(mode="after")
    def _validar_duracion_y_palabras(self) -> ResultadoSintesis:
        if self.duracion <= 0:
            raise ErrorDeSistema(
                "El proveedor de voz devolvió un audio de duración inválida.",
                codigo="duracion_de_audio_invalida",
            )
        if self.palabras is not None and not self.palabras:
            raise ErrorDeSistema(
                "Un resultado sin tiempos por palabra se expresa con None, no con una lista vacía.",
                codigo="palabras_vacias",
            )
        return self


class ProveedorDeVoz(ABC):
    """Un proveedor de voz: convierte un bloque de texto en un archivo de audio.

    Los parámetros que configuran la voz (id de voz, velocidad, ritmo) van en el
    **constructor** de la implementación concreta, no en :meth:`sintetizar`: un
    proveedor ya construido *es* una configuración de voz concreta, y eso es
    justo lo que la caché necesita hashear. Si fueran parámetros por llamada, la
    voz podría cambiar a mitad de un video y la caché tendría que arrastrarlos en
    cada firma.
    """

    @property
    @abstractmethod
    def identificador(self) -> str:
        """Identidad del proveedor **con todos sus parámetros que afectan el audio**.

        Por ejemplo ``"edge-tts:es-AR-TomasNeural:+0%"``. La caché lo hashea
        junto al texto del bloque, así que es lo que hace que cambiar de voz o
        de velocidad re-sintetice en vez de devolver audio viejo.

        Es **abstracto** justamente para que no haya un default que se herede
        por descuido: un proveedor que se olvida un parámetro acá produce el
        síntoma "cambié la velocidad y suena igual", que no apunta para nada a
        su causa.
        """

    @property
    def extension_de_audio(self) -> str:
        """Extensión (con punto) del archivo que escribe este proveedor.

        La usa la caché para nombrar el archivo. El default es ``".wav"`` porque
        es lo que puede producir cualquier proveedor con la stdlib; los que
        devuelven otro contenedor (``edge-tts`` devuelve MP3) la sobreescriben.
        """
        return ".wav"

    @abstractmethod
    def sintetizar(self, texto: str, destino: Path) -> ResultadoSintesis:
        """Convierte ``texto`` en audio y lo escribe en ``destino``.

        ``texto`` es un **bloque de texto** cualquiera: quien llama decide si es
        una escena, una oración o un párrafo (ver el docstring del módulo). La
        implementación debe crear la carpeta de ``destino`` si no existe.

        Levanta:
            ErrorDeUsuario: con ``codigo="texto_de_voz_vacio"`` si ``texto``
                está vacío o en blanco; y lo que cada proveedor considere
                corregible por el usuario (por ejemplo una dependencia que
                falta o una API key inválida).
            ErrorDeSistema: ante cualquier fallo fuera del control del usuario
                (red, librería, escritura del archivo), encadenando la
                excepción original en ``__cause__``.
        """
