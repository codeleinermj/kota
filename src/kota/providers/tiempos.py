"""Tiempos aproximados por palabra, cuando el proveedor de voz no los da.

Decisión de diseño (change ``core-voz-enchufable``, D8 en la propuesta)
--------------------------------------------------------------------------------
El boceto (``videofacil/motor/voz.py::palabras_aproximadas``) repartía la ventana
de tiempo con peso ``len(palabra) + 2``. Acá el peso es la cantidad de
**sílabas** más una pausa si la palabra termina en puntuación.

¿Por qué sílabas? Porque es lo que determina cuánto tarda una palabra hablada.
El peso por caracteres falla fuerte en los dos extremos del español:
``"guion"`` y ``"desarrollo"`` tienen 5 y 10 letras pero 1 y 4 sílabas (el peso
por caracteres da 1,7x donde la realidad es 4x), y cualquier palabra cargada de
consonantes (``"transformar"``) infla su tiempo sin motivo. Este reparto es lo
que va a posicionar los subtítulos cuando no haya tiempos exactos; un error
sistemático acá se ve como subtítulos que se adelantan al final de cada frase.

¿Por qué pausa tras puntuación? El ``+2`` del boceto era un piso genérico por
palabra: repartía algo de tiempo fijo a cada una, lo que amortiguaba el problema
de las monosílabas pero sin saber dónde están las pausas reales. Una narración
hace silencio después de un punto, no después de cada palabra, así que el peso
extra va al token que **termina** en puntuación.

Los valores de las pausas son a oído (como los factores de la heurística de
división), y están como constantes con nombre por la misma razón: para que se
puedan ajustar sin arqueología. Lo que sí está validado es que ponerlos en el
token con puntuación es mejor que repartirlos parejo.
"""

from __future__ import annotations

from kota.core.guion import PALABRAS_POR_SEGUNDO
from kota.providers.base import PalabraConTiempo

VOCALES_FUERTES = frozenset("aeo")
"""Vocales abiertas sin tilde. Dos fuertes contiguas son hiato (``aéreo``)."""

VOCALES_FUERTES_ACENTUADAS = frozenset("áéó")
"""Fuertes con tilde: siguen siendo fuertes (``murciélago`` es ``mur-cié-la-go``)."""

VOCALES_DEBILES = frozenset("iuü")
"""Cerradas sin tilde: forman diptongo con cualquier vecina (``aire``, ``guion``)."""

VOCALES_DEBILES_ACENTUADAS = frozenset("íú")
"""Cerradas con tilde: rompen el diptongo y crean hiato (``día``, ``país``)."""

PAUSA_TRAS_PUNTUACION_FUERTE = 1.0
"""Peso extra (en "sílabas equivalentes") para un token que cierra una frase."""

PAUSA_TRAS_PUNTUACION_SUAVE = 0.5
"""Peso extra para un token que cierra una cláusula (coma, paréntesis, comilla)."""

PUNTUACION_FUERTE = ".!?…:;"
PUNTUACION_SUAVE = ",)»\"'—"

DURACION_MINIMA = 0.01
"""Piso de duración (segundos) para no dividir por cero con ventanas degeneradas."""

_Y = "y"
_TODAS_LAS_VOCALES = (
    VOCALES_FUERTES | VOCALES_FUERTES_ACENTUADAS | VOCALES_DEBILES | VOCALES_DEBILES_ACENTUADAS
)
_DEBILES_O_Y = VOCALES_DEBILES | VOCALES_DEBILES_ACENTUADAS | {_Y}
_FUERTES = VOCALES_FUERTES | VOCALES_FUERTES_ACENTUADAS
_ACENTUADAS_DEBILES = VOCALES_DEBILES_ACENTUADAS
_DECIMALES = 3


def _es_vocal(caracter: str, siguiente: str | None) -> bool:
    """¿``caracter`` funciona como vocal, mirando qué viene después?

    La única letra ambigua es la ``y``: es vocal cuando **no** la sigue una
    vocal (``muy``, ``rey``, la conjunción ``y``) y consonante cuando sí
    (``ayer``, ``yo``). Sin esa regla, ``ayer`` contaría una sola sílaba.
    """
    if caracter == _Y:
        return siguiente is None or siguiente not in _TODAS_LAS_VOCALES
    return caracter in _TODAS_LAS_VOCALES


def _hay_hiato(primera: str, segunda: str) -> bool:
    """¿Dos vocales contiguas se parten en dos sílabas?

    Hiato si son iguales (``leer``), si alguna es débil **acentuada**
    (``día``, ``país``) o si las dos son fuertes (``aéreo``). En cualquier otro
    caso es diptongo o triptongo y va en una sola sílaba (``aire``, ``cielo``,
    ``buey``, ``guion``). La ``y`` cuenta como débil sin tilde.
    """
    if primera == segunda:
        return True
    if primera in _ACENTUADAS_DEBILES or segunda in _ACENTUADAS_DEBILES:
        return True
    return primera in _FUERTES and segunda in _FUERTES


def contar_silabas(palabra: str) -> int:
    """Cuenta (aproximadamente) las sílabas de una palabra en español.

    El algoritmo: se toman los grupos vocálicos maximales de la palabra y cada
    grupo aporta 1 sílaba más 1 por cada hiato interno (ver :func:`_hay_hiato`).
    Nunca devuelve menos de 1: un token sin vocales (``"1984"``, ``"pff"``, una
    sigla) pesa 1, porque un peso de cero lo dejaría fuera del reparto.

    Límites conocidos de la heurística (es una aproximación, no un silabeador):

    - **Hiato de prefijo**: ``reunir`` es ``re-u-nir`` (3) y acá cuenta 2,
      porque ortográficamente ``eu`` es un diptongo perfecto.
    - **Préstamos con ``y``**: la regla de la ``y`` está pensada para el español
      (``muy``, ``ayer``) y falla en palabras importadas (``yihad``).
    - **``h`` intervocálica**: no se trata como transparente. Acierta en
      ``ahora`` y ``prohibido`` por cómo caen los grupos vocálicos, no porque la
      conozca; un caso como ``ahí`` (hiato real) sale bien por la tilde, pero no
      hay garantía general.
    - **Sin sinalefa**: no hace falta, porque se cuenta palabra por palabra.

    El error es local y acotado: una palabra con una sílaba de más corre el
    subtítulo unas décimas dentro de su propia frase, y no acumula a lo largo
    del bloque porque :func:`repartir_palabras_por_silabas` ancla la última
    palabra exactamente en el fin de la ventana.
    """
    limpia = palabra.lower()
    grupos: list[list[str]] = []
    actual: list[str] = []

    for indice, caracter in enumerate(limpia):
        siguiente = limpia[indice + 1] if indice + 1 < len(limpia) else None
        if _es_vocal(caracter, siguiente):
            actual.append(caracter)
            continue
        if actual:
            grupos.append(actual)
            actual = []
    if actual:
        grupos.append(actual)

    silabas = 0
    for grupo in grupos:
        pares = zip(grupo, grupo[1:], strict=False)
        silabas += 1 + sum(1 for primera, segunda in pares if _hay_hiato(primera, segunda))
    return max(1, silabas)


def _pausa_de(token: str) -> float:
    """Peso extra por la puntuación con la que **termina** ``token``."""
    for caracter in reversed(token):
        if caracter in PUNTUACION_FUERTE:
            return PAUSA_TRAS_PUNTUACION_FUERTE
        if caracter in PUNTUACION_SUAVE:
            return PAUSA_TRAS_PUNTUACION_SUAVE
        if caracter.isalnum():
            return 0.0
    return 0.0


def repartir_palabras_por_silabas(texto: str, inicio: float, fin: float) -> list[PalabraConTiempo]:
    """Reparte la ventana ``[inicio, fin]`` entre las palabras de ``texto``.

    Se usa cuando el proveedor de voz no devolvió tiempos
    (``ResultadoSintesis.palabras is None``). El peso de cada palabra es
    ``contar_silabas(palabra) + pausa por su puntuación final``.

    Las palabras quedan contiguas (el ``fin`` de una es el ``inicio`` de la
    siguiente) y la última se ancla **exactamente** en ``fin`` en vez de
    acumular floats redondeados: el boceto no lo hacía y el error era invisible
    (milisegundos), pero con bloques largos y redondeo a 3 decimales se acumula.

    Un texto vacío o en blanco devuelve ``[]``, sin excepción: no es un error
    preguntar por el reparto de nada.
    """
    tokens = (texto or "").split()
    if not tokens:
        return []

    pesos = [float(contar_silabas(token)) + _pausa_de(token) for token in tokens]
    total = sum(pesos)
    duracion = max(fin - inicio, DURACION_MINIMA)

    palabras: list[PalabraConTiempo] = []
    momento = inicio
    ultimo = len(tokens) - 1
    for indice, (token, peso) in enumerate(zip(tokens, pesos, strict=True)):
        final = inicio + duracion if indice == ultimo else momento + duracion * peso / total
        palabras.append(
            PalabraConTiempo(
                texto=token,
                inicio=round(momento, _DECIMALES),
                fin=round(final, _DECIMALES),
            )
        )
        momento = final
    return palabras


def duracion_estimada(texto: str, palabras_por_segundo: float = PALABRAS_POR_SEGUNDO) -> float:
    """Duración aproximada (segundos) de narrar ``texto``.

    El ritmo por defecto es :data:`kota.core.guion.PALABRAS_POR_SEGUNDO`, y se
    **reusa** a propósito en vez de redefinirlo: es la misma magnitud física que
    usa la heurística de división para decidir cuántas palabras entran en una
    escena. Si los dos valores driftearan, los tests del plan de render estarían
    probando un mundo inconsistente (escenas cortadas para un ritmo y audio
    generado con otro).
    """
    palabras = len((texto or "").split())
    return max(palabras / palabras_por_segundo, DURACION_MINIMA)
