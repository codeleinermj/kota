# Proposal: Voz enchufable (proveedores de TTS detrás de una interfaz propia)

> Documento único: propuesta + especificación + decisiones de arquitectura.
> Este change define **el contrato de voz** de Kota: qué le pide el sistema a un
> proveedor de TTS, qué le devuelve, cómo se cachea y qué pasa cuando el
> proveedor no da tiempos por palabra. No sintetiza ni una escena todavía: la
> capa que decide *qué* se sintetiza es otro change (`core-plan-de-render`).
> Las decisiones se documentan con su rationale, no solo con su resultado.

## Intent

El boceto (`videofacil/motor/voz.py`) resuelve la voz, y la resuelve bien en lo
esencial: usa las voces neuronales de Microsoft gratis vía `edge-tts`, pide
`boundary="WordBoundary"` para tener tiempos por palabra, cachea por hash de
(texto + voz + velocidad) así corregir una escena no re-sintetiza las otras 199,
y cuando el proveedor no da tiempos los reparte a ojo para que los subtítulos
igual aparezcan. Todo eso se porta.

Lo que **no** se porta es la forma:

1. **No hay interfaz.** `generar_voces(textos, carpeta, ajustes, api_key, ...)`
   decide adentro, con un `if ajustes.get("voz_fuente") == "elevenlabs"`, qué
   proveedor usar; arma dos `lambda` distintas y un `paralelo` distinto para
   cada uno. Agregar un tercer proveedor es editar esa función. Probar cualquier
   cosa que use voz es pegarle a internet.
2. **El proveedor sabe de escenas.** `generar_voces` recibe la lista completa de
   textos, abre un `ThreadPoolExecutor`, cuenta progreso y habla de "la escena
   {i+1}" en los mensajes de error. El proveedor de voz está mezclado con la
   orquestación de un render entero.
3. **Errores por substring.** `_reintentar` decide si vale la pena reintentar con
   `if "API key" in str(e)`, y todo lo demás se convierte en un `RuntimeError`
   con texto de UI adentro. Es exactamente el patrón que
   `logging-y-errores-tipados` existe para matar.
4. **El reparto aproximado pesa por caracteres.** `palabras_aproximadas` usa
   `len(palabra) + 2` como peso. "Aproximadamente" es correcto, pero el tiempo
   que tarda una palabra hablada lo manda la cantidad de **sílabas**, no de
   letras: `"guion"` (5 letras, 1 sílaba) y `"área"` (4 letras, 3 sílabas) salen
   casi iguales con el peso por caracteres, y en español la diferencia real es
   de 3x.
5. **La caché se llama "la voz de la escena".** El hash es por texto, que es lo
   correcto, pero todo el vocabulario alrededor (`n_escena`, "la escena {i+1}")
   ata la caché a una granularidad que este change decide **no** fijar (D1).

## Scope

### In Scope
- `kota.providers.base`: el contrato. `ProveedorDeVoz` (ABC) con
  `sintetizar(texto, destino) -> ResultadoSintesis`, y los modelos
  `ResultadoSintesis` y `PalabraConTiempo`.
- `kota.providers.falso`: proveedor de prueba sin red ni dependencias externas,
  que escribe un WAV real de silencio y es configurable para simular "proveedor
  con tiempos" y "proveedor sin tiempos".
- `kota.providers.edge_tts`: proveedor real con `edge-tts` como dependencia
  **opcional**, con la restauración de puntuación portada del boceto y la red
  siempre mockeada en tests.
- `kota.providers.cache`: caché por **bloque de texto** (hash de texto +
  identificador del proveedor, que incluye sus parámetros), dentro de la carpeta
  del proyecto.
- `kota.providers.tiempos`: conteo de sílabas en español y reparto aproximado de
  palabras en una ventana de tiempo, para los proveedores que no dan tiempos.
- `kota.core.rutas`: una función nueva (`carpeta_de_cache_de_voz`) — el único
  cambio a `kota.core` de todo el change (D11).
- `pyproject.toml`: el extra `voz-edge`.
- Tests de todo lo anterior.

### Out of Scope
- **Decidir la granularidad de síntesis** (una llamada por escena, por oración o
  por párrafo) y el corte de escenas por tiempos de palabra. Es `core-plan-de-render`
  y necesita evidencia que todavía no existe; ver D1, que es la decisión central
  de este change.
- **Paralelismo y progreso.** El `ThreadPoolExecutor(4)` y el callback
  `al_avanzar` del boceto son de la capa que hace N llamadas, no del proveedor
  que hace una. Un proveedor que sintetiza un bloque no tiene nada que
  paralelizar ni de qué informar progreso.
- **Reintentos.** Misma razón: la política de reintento (cuántos, con qué espera,
  cuándo no vale la pena) es de quien orquesta N llamadas y sabe cuánto tiempo
  total tiene. El proveedor traduce el fallo a un error tipado con `codigo` y
  deja que el de arriba decida (D9).
- **ElevenLabs.** La rama `_eleven` del boceto (con su alineación por
  caracteres) es un proveedor más y entra como `kota.providers.elevenlabs` en un
  change propio. Este change define el contrato que tiene que cumplir; no lo
  implementa.
- **Convertir MP3 a WAV y medir la duración real.** Necesita FFmpeg, que llega
  con `render-ffmpeg`. Ver D10, donde se declara la aproximación y la deuda.
- **Listar voces disponibles** (`listar_voces` / `PAISES` / `VOCES_RESPALDO` del
  boceto). Es un catálogo de UI, hermano de `estilos-como-presets`; el proveedor
  recibe el id de voz como `str`.
- **Subtítulos.** Este change produce `PalabraConTiempo`; dibujar un subtítulo
  con eso es `render-subtitulos`.
- Tocar `tests/caracterizacion_boceto/` o cualquier cosa bajo
  `~/videofacil`. Son referencia congelada, no dependencia.

## Capabilities

### New Capabilities
- `core-voz`: cómo Kota le pide audio a un proveedor de TTS, qué garantías tiene
  sobre el resultado (duración, tiempos por palabra o su ausencia), y cómo no
  paga dos veces por el mismo texto.

### Modified Capabilities
- `core-almacenamiento`: aparece un segundo tipo de artefacto dentro de la
  carpeta del proyecto (la caché de audio), con su ubicación resuelta por
  `kota.core.rutas` igual que todo lo demás. El esquema de proyecto **no**
  cambia: la caché es contenido derivado y descartable, no estado del proyecto.

---

## Decisiones de arquitectura

### D1 — La interfaz es agnóstica de la granularidad de síntesis (decisión central)

| | |
|---|---|
| **Decisión** | `ProveedorDeVoz` sabe **una sola cosa**: `sintetizar(texto: str, destino: Path) -> ResultadoSintesis`. No sabe —ni le importa— si `texto` es una escena completa, una oración o un párrafo. La decisión de troceo es de una capa orquestadora que **no se construye en este change**. |
| **Contexto** | El plan original dejaba abierto sintetizar por oración o párrafo y cortar las escenas por tiempos de palabra "si la Fase 0 confirma que la voz por escena suena cortada". Esa evidencia **no existe**: nadie hizo todavía la prueba de escuchar un video con voz sintetizada escena por escena. |
| **Por qué no elegir ahora** | Elegir la granularidad sin la evidencia es elegir dos veces: una ahora a ciegas y otra cuando la prueba diga algo distinto. Y la segunda vez es caraísima si la granularidad quedó horneada en la interfaz (un `sintetizar_escena(escena)` obliga a tocar **todos** los proveedores para pasar a oraciones). Elegir ahora tampoco compra nada: nada en este change necesita saber cuántos bloques hay. |
| **Por qué este contrato mínimo es realmente agnóstico** | El único parámetro de entrada es un `str` sin estructura y una ruta de salida. No hay ningún campo, nombre ni docstring que diga de dónde viene ese texto. Cambiar de "una llamada por escena" a "una llamada por oración, y después pegar los audios" es, del lado del proveedor, **exactamente la misma llamada hecha más veces con strings más cortos**: no cambia la firma, no cambia el resultado, no cambia la caché (que ya es por bloque de texto, D7). Todo el cambio queda contenido en la capa orquestadora. |
| **Qué queda pendiente** | La capa orquestadora (`core-plan-de-render`): quién trocea, quién pega los audios si se troceó más fino que la escena, y quién decide el default de fábrica. El default que hoy usa el boceto (**una llamada por escena**) lo decide **quien llama al proveedor**, no este change. |
| **Trade-off** | Este change entrega piezas que todavía nadie orquesta: se puede sintetizar un bloque y cachearlo, pero no "generar la voz de un proyecto". Es deliberado — es el costo de no adivinar. |
| **Riesgo y mitigación** | El riesgo real es que la interfaz elegida no le sirva a la capa futura. Se mitiga por construcción: el contrato es el **mínimo** que cualquier TTS puede cumplir (texto entra, audio sale, tiempos si los hay). Las tres decisiones que la Fase 0 podría cambiar —cuántas llamadas, con qué texto, y cómo se pegan los audios— son todas **del lado del llamador**; ninguna agrega un parámetro ni un campo acá. Si la evidencia pide un control fino del prosody (SSML, pausas explícitas), eso entra como parámetro del **constructor** del proveedor (como ya entran voz y velocidad, D3), no como cambio de `sintetizar`. |

### D2 — Forma del resultado: `ResultadoSintesis` y `PalabraConTiempo`

| | |
|---|---|
| **Decisión** | Dos modelos Pydantic con `extra="forbid"`, mismo estilo que `Escena` (`kota.core.esquema`): `PalabraConTiempo(texto, inicio, fin)` y `ResultadoSintesis(ruta, duracion, palabras: list[PalabraConTiempo] \| None)`. |
| **Por qué Pydantic y no `dataclass`** | El mismo criterio que separa `Escena` (Pydantic) de `CambioDeDivision` (dataclass) en el change anterior: lo que **cruza un borde** —entra desde un servicio externo o se persiste en JSON— se valida en el modelo; lo que es puro valor interno calculado en el proceso es un `dataclass`. `ResultadoSintesis` viene armado con números que manda un servicio de Microsoft y se escribe/lee de la caché en disco: es un borde por los dos lados. |
| **Qué se valida** | `texto` no vacío tras `strip()`, `inicio >= 0`, `fin >= inicio`, `duracion > 0`. Se rechaza con **`ErrorDeSistema`** (`codigo="tiempos_de_palabra_invalidos"`, `"palabra_sin_texto"`, `"duracion_de_audio_invalida"`), no con `ErrorDeUsuario`: un intervalo invertido no es algo que el usuario escribió mal, es un proveedor (o un port) que devolvió basura. Usar una excepción que no es `ValueError`/`TypeError`/`AssertionError` es lo que hace que salga directa en vez de envuelta en un `ValidationError` — el mismo truco ya documentado en `esquema.py`. |
| **Por qué validar en el borde y no "confiar en el proveedor"** | Estos tiempos terminan en subtítulos, muy lejos de acá. Un `fin < inicio` que pasa sin chequear no revienta en la síntesis: revienta en el render, o peor, no revienta y produce un subtítulo que parpadea. El lugar barato de atajarlo es el modelo. |
| **`palabras = None` vs `[]`** | `None` significa **"este proveedor no da tiempos"**, y es la señal de que hay que usar el reparto aproximado (D8). Una lista vacía **se rechaza** (`codigo="palabras_vacias"`): un bloque que se sintetizó tiene por lo menos una palabra, así que `[]` solo puede ser un proveedor que quiso decir `None` y se equivocó. Dejar pasar `[]` es regalarle un bug al consumidor, que hace `if resultado.palabras is None` y se queda sin subtítulos en silencio. |
| **Por qué el campo se llama `ruta` y no `ruta_wav`** | Porque el contenedor depende del proveedor: el falso escribe WAV (`wave`, stdlib), `edge-tts` devuelve MP3 y convertirlo necesita FFmpeg, que Kota todavía no tiene (D10). Un campo llamado `ruta_wav` con un MP3 adentro es una mentira en el nombre, y el nombre es lo que lee el que viene después. La extensión concreta la elige el llamador cuando arma `destino`, y el proveedor la declara en `extension_de_audio` (D3) para que la caché sepa qué nombre de archivo usar. |

### D3 — ABC, no `Protocol`; `identificador` y `extension_de_audio` son parte del contrato

| | |
|---|---|
| **Decisión** | `ProveedorDeVoz` es una `abc.ABC` con un método abstracto (`sintetizar`), una propiedad abstracta (`identificador`) y una propiedad concreta sobreescribible (`extension_de_audio`, default `".wav"`). |
| **Por qué ABC y no `Protocol`** | Tres razones concretas. (1) El test de conformidad se escribe `isinstance(ProveedorDeVozFalso(), ProveedorDeVoz)` y falla **al instanciar** si alguien agrega un proveedor sin implementar `sintetizar`; con `Protocol` (sin `runtime_checkable` no hay `isinstance`, y con él solo se chequean nombres, no firmas) el error aparece recién cuando alguien lo llama. (2) Hay comportamiento que conviene compartir, no solo tipos: la validación de "texto vacío" es idéntica para todo proveedor. (3) La lista de proveedores de Kota es cerrada y propia (los escribimos nosotros); `Protocol` se gana el sueldo cuando hay que aceptar objetos de terceros que no pueden heredar de nuestra clase, y ese no es el caso. |
| **Por qué los parámetros van en el constructor** | `voz`, `velocidad`, `palabras_por_segundo` son configuración del proveedor, no del bloque. Si fueran parámetros de `sintetizar`, cada llamada podría cambiar de voz a mitad de un video y la caché tendría que llevarlos en la firma de cada llamada. Con los parámetros en el constructor, un `ProveedorDeVoz` ya construido **es** una configuración de voz concreta, y eso es justo lo que la caché necesita hashear. |
| **`identificador`** | Un `str` estable que incluye el nombre del proveedor y todos sus parámetros que afectan el audio (`"edge-tts:es-AR-TomasNeural:+0%"`, `"falso:2.5:con-tiempos"`). Es lo que la caché hashea junto al texto (D7). Que lo declare el proveedor —y no la caché inspeccionando atributos— es lo que permite que un proveedor nuevo con parámetros nuevos cachee bien sin tocar `cache.py`: el proveedor es el único que sabe cuáles de sus parámetros cambian el audio. |
| **Gotcha** | Si un proveedor se olvida un parámetro en su `identificador`, la caché devuelve audio viejo tras cambiar ese parámetro, y el síntoma ("cambié la velocidad y suena igual") no apunta para nada a la causa. Por eso `identificador` es **abstracto**: no hay default que se pueda heredar por descuido. |

### D4 — Proveedor falso: WAV real de silencio, configurable en los dos modos

| | |
|---|---|
| **Decisión** | `ProveedorDeVozFalso(con_tiempos=True, palabras_por_segundo=PALABRAS_POR_SEGUNDO)` escribe con el módulo `wave` de la stdlib un WAV **real** de silencio (mono, 16 bits, 22050 Hz) de `len(palabras) / palabras_por_segundo` segundos, y devuelve `palabras` repartidas por sílabas (D8) o `None` si `con_tiempos=False`. |
| **Por qué un WAV real y no un archivo vacío o un `.touch()`** | Porque lo que viene después va a abrir ese archivo: FFmpeg para concatenar, un probe para medir duración, un test de integración para chequear que el audio existe y no está corrupto. Un archivo de 0 bytes convierte todos esos tests futuros en tests que mockean FFmpeg, que es exactamente la clase de test que no prueba nada. Un WAV de silencio es válido para cualquier herramienta y cuesta `wave` + un `bytes` de ceros: 44 KB por segundo de silencio, y los tests usan textos de una línea. |
| **Por qué configurable en los dos modos** | Porque "el proveedor no dio tiempos" es un camino de código real (D8), no una rareza: `edge-tts` con una versión vieja, o sin eventos `WordBoundary`, cae ahí. Si el falso siempre diera tiempos, ese camino no se probaría nunca con un proveedor de verdad y el `None` sería un tipo que nadie ejercita. |
| **Por qué reusa `PALABRAS_POR_SEGUNDO` de `kota.core.guion`** | Es la **misma** magnitud física (ritmo de narración en español) que usa la heurística de división para decidir cuántas palabras entran en una escena. Duplicar el 2.5 permitiría que driftee, y el día que driftee los tests del plan de render van a estar probando un mundo inconsistente: escenas cortadas para 2.5 p/s y audio falso de otro ritmo. Es la única dependencia de `kota.providers` hacia `kota.core` además de `errores`, `registro`, `archivos` y `rutas`. |
| **Test seam** | El falso lleva un contador público `llamadas` que incrementa en cada síntesis. Es lo que usan los tests de caché para afirmar "no se volvió a sintetizar" sin tener que envolver nada en un mock. Un contador es más barato y más legible que un `unittest.mock` acá, y es parte del propósito del objeto: existe para tests. |

### D5 — `edge-tts` es dependencia opcional, y el módulo se inyecta

| | |
|---|---|
| **Decisión** | `edge-tts` entra en `[project.optional-dependencies]` como extra `voz-edge` (`pip install kota[voz-edge]`). **No** entra en `dev`. El proveedor importa la librería de forma **perezosa**, dentro de la función, y el constructor acepta `modulo=` para inyectar un doble en tests. |
| **Por qué opcional** | Kota tiene que poder instalarse y correr sin voz: el núcleo (proyecto, guion, escenas, imágenes) no la necesita, y mañana el usuario puede querer ElevenLabs y no Microsoft. `edge-tts` arrastra `aiohttp` y amigos; pagarlo siempre para una función opcional es la clase de peso que hace que un `pip install` falle en una máquina de usuario final. |
| **Por qué NO está en `dev` (y por qué el CI no la instala)** | Si estuviera en `dev`, un test podría pasar porque la librería está instalada y pegarle a internet sin que nadie se dé cuenta. Dejándola afuera del entorno de tests, **es imposible** que la suite haga una llamada real: no hay qué importar. El test que prueba el camino "no está instalada" (`ErrorDeUsuario`, `codigo="edge_tts_no_instalado"`) es, encima, el caso por default del entorno de CI. |
| **Por qué inyección por constructor y no `monkeypatch` del import** | Parchear un `import` dentro de una función obliga al test a conocer el mecanismo de import (`sys.modules`, `importlib`) en vez del contrato. Con `ProveedorDeVozEdge(modulo=doble)` el test declara exactamente lo que reemplaza —el objeto que expone `Communicate`— y el doble puede registrar con qué argumentos se lo llamó, que es la mitad de lo que hay que verificar (Requisito 4). |
| **Gotcha de naming** | El módulo se llama `kota/providers/edge_tts.py` y adentro hace `import edge_tts`. No hay sombra: en Python 3 los imports son absolutos, así que `import edge_tts` resuelve el paquete de PyPI y no a sí mismo (el módulo propio vive en `sys.modules` como `kota.providers.edge_tts`). Es seguro, pero es lo bastante raro para merecer un comentario en el código. |
| **Gotcha de `asyncio`** | `edge-tts` es async y `sintetizar` es sync, así que el proveedor hace `asyncio.run(...)`. `asyncio.run` **falla** si ya hay un event loop corriendo en ese hilo: si algún día una API async llama a este proveedor, tiene que hacerlo en un hilo aparte (`asyncio.to_thread`). Está documentado en el docstring del método, que es donde lo va a leer quien lo rompa. |

### D6 — La restauración de puntuación se porta tal cual

| | |
|---|---|
| **Decisión** | `restaurar_puntuacion(palabras, texto)` se porta de `_restaurar_puntuacion` del boceto **sin cambiarle el algoritmo**: normaliza cada palabra a `[^\w]` vacío, y busca en una ventana de 4 tokens del texto original el primero que la contenga normalizada; si lo encuentra, reemplaza el texto de la palabra por el token original (con su puntuación y sus mayúsculas) y avanza el puntero; si no, conserva la palabra como vino. |
| **Por qué** | `edge-tts` devuelve las palabras planas: sin puntuación y sin mayúsculas. Un subtítulo con `hola mundo cruel` en vez de `Hola, mundo cruel.` se nota en el primer segundo de video. El algoritmo del boceto ya está sintonizado contra el comportamiento real del servicio (la ventana de 4 existe porque `edge-tts` a veces parte una palabra en dos eventos o se come una); está congelado en `tests/caracterizacion_boceto/test_voz.py` y se replica con tests propios sobre los modelos de Kota. |
| **Por qué `in` y no `==`** | Es lo que tolera que `edge-tts` devuelva `"dos"` donde el texto dice `"dos,"`, o que corte `"veintitrés"` en `"veinti"`. Con `==` el fallback se dispararía seguido y los subtítulos perderían puntuación justamente en los casos donde el servicio se portó raro. |
| **Gotcha (el que encontré portándolo)** | `_norm("...")` es `""`, y `"" in cualquier_cosa` es `True`. El boceto se salva con el guard `if w and ...`: sin ese `and`, una palabra que normaliza a vacío matchearía el primer token de la ventana, le robaría su texto y dejaría corrido el puntero `j` para **todas** las palabras siguientes — un desfase global a partir de un evento raro. El guard se porta explícitamente y con un comentario, porque es de los que se "limpian" en una refactorización distraída. |
| **Límite conocido** | La ventana de 4 es una apuesta: si `edge-tts` se come 5 tokens seguidos, el resto del bloque queda desalineado. No se cambia acá (sería cambiar comportamiento sin evidencia); queda anotado y cubierto por el caso de fallback, que conserva los tiempos y nunca rompe. |

### D7 — Caché por **bloque de texto**, nunca por escena

| | |
|---|---|
| **Decisión** | `sintetizar_con_cache(proveedor, texto, *, carpeta_del_proyecto)`. La clave es `sha1(f"{proveedor.identificador}\|{texto}")[:16]`, y genera dos archivos: `<clave><extension_del_proveedor>` (el audio) y `<clave>.json` (duración + palabras). Si los dos existen y el JSON se lee, se devuelve sin llamar al proveedor. |
| **Por qué la unidad es el bloque y no la escena** | Es el corolario directo de D1. Si la caché se llamara `cache_de_escenas` y sus claves fueran números de escena, pasar a sintetizar por oración invalidaría la caché entera y obligaría a reescribir el módulo. Siendo por texto, el mismo archivo sirve a cualquier granularidad: una oración que aparece idéntica en dos divisiones distintas del guion se sintetiza una sola vez, para siempre. **Ni un nombre de función, ni una clave, ni un docstring de `cache.py` menciona "escena"** — es un requisito verificable (Requisito 6), no una buena intención. |
| **Por qué SHA1 truncado a 16** | Se porta del boceto. No es un hash de seguridad (va con `usedforsecurity=False` explícito, que documenta la intención para quien audite): es un nombre de archivo corto, estable y seguro para cualquier sistema de archivos a partir de un texto de largo arbitrario con acentos, saltos de línea y emoji. 16 hex son 64 bits; para unos miles de bloques por proyecto la probabilidad de colisión es despreciable, y el costo de una colisión es "una escena suena distinta", no pérdida de datos. Un nombre derivado del texto (sanitizado) sería ilegible a los 80 caracteres y chocaría con el límite de ruta de Windows. |
| **El `identificador` va adentro del hash** | Es lo que hace que cambiar de voz, de velocidad o de proveedor **sí** re-sintetice, sin borrar nada a mano. Cambiar el texto también, obviamente. Es el mismo `firma + texto` del boceto, con el `firma` delegado al proveedor (D3). |
| **Por qué metadatos en un JSON aparte y no dentro del nombre** | La duración y los tiempos por palabra no se pueden reconstruir del WAV sin FFmpeg ni re-sintetizar: si no se guardan, la caché sirve para ahorrar la descarga pero no el resto, y un `ResultadoSintesis` cacheado quedaría a medias. El JSON lleva además el `texto` y el `identificador` en claro, **que no se leen nunca**: están para que un humano pueda mirar la carpeta de caché y entender qué es cada hash. |
| **Caché corrupta = warning, no error** | Si el JSON no parsea o no valida (editado a mano, escritura cortada a la mitad), se loguea un `warning` y **se re-sintetiza**. La caché es contenido derivado y descartable: borrar la carpeta siempre tiene que ser una operación segura, y por lo tanto encontrarla a medio borrar también. Nunca un `ErrorDeUsuario`: el usuario no editó eso, y si lo editó, arreglárselo es gratis. |
| **Ubicación** | `<carpeta del proyecto>/audio/voz/`, resuelta por `kota.core.rutas.carpeta_de_cache_de_voz` (D11). Dentro del proyecto y no en un temp global porque es el proyecto el que le da sentido al audio y el que el usuario puede borrar, copiar o mover entero. |
| **Escritura del JSON** | Con `escribir_json_atomico` de `kota.core.archivos`: el audio se escribe primero y el JSON después, así que el orden es "si hay JSON, hay audio". Un corte entre los dos deja un audio huérfano que simplemente se vuelve a sobreescribir en la próxima corrida. |

### D8 — Reparto aproximado por **sílabas**, no por caracteres

| | |
|---|---|
| **Decisión** | `repartir_palabras_por_silabas(texto, inicio, fin)` reparte la ventana `[inicio, fin]` entre las palabras con peso `contar_silabas(palabra) + pausa`, donde la pausa es `1.0` "sílaba equivalente" después de puntuación fuerte (`.!?…:;`) y `0.5` después de suave (`,)»"'—`). |
| **Por qué por sílabas** | Porque es lo que determina la duración de una palabra hablada. El peso por caracteres del boceto (`len + 2`) falla fuerte en los dos extremos del español: `"guion"` y `"desarrollo"` tienen 5 y 10 letras pero 1 y 4 sílabas (el peso por caracteres da 1.7x donde la realidad es 4x), y cualquier palabra con muchas consonantes (`"transformar"`) infla su tiempo sin motivo. Este reparto es lo que va a posicionar los subtítulos cuando no haya tiempos exactos; un error sistemático acá se ve como subtítulos que se adelantan al final de cada frase. |
| **Por qué pausa tras puntuación** | El `+2` del boceto era un piso genérico para todas las palabras: repartía *algo* de tiempo fijo por palabra, lo que amortiguaba el problema de las monosílabas pero sin saber dónde están las pausas reales. Una narración hace silencio después de un punto, no después de cada palabra. Darle el peso extra al token que **termina** en puntuación pone ese silencio donde de verdad está. |
| **Por qué `0.5` y `1.0`** | Son valores a oído, igual que los factores de la heurística de división, y están como constantes con nombre por la misma razón: para que se puedan ajustar sin arqueología. No hay evidencia que los valide; lo que sí está validado es que ponerlos en el token con puntuación es mejor que repartirlos parejo. |
| **`contar_silabas`: el algoritmo** | Grupos vocálicos maximales; cada grupo vale 1 sílaba más 1 por cada **hiato** interno. Hay hiato entre dos vocales contiguas si son iguales (`leer`), si alguna es débil **acentuada** (`día`, `país`), o si las dos son fuertes (`aéreo`); si no, es diptongo o triptongo y va en una sola sílaba (`aire`, `cielo`, `buey`, `guion`). La `y` cuenta como vocal débil solo si **no** la sigue una vocal: así `muy` y `rey` son monosílabos y `ayer` y `yo` se cortan bien. Una palabra sin vocales (`1984`, una sigla) pesa 1. |
| **Límites conocidos (en el docstring)** | No maneja el hiato de prefijo (`reunir` es `re-u-nir` y la heurística dice 2 sílabas); no sabe de sinalefa entre palabras (no hace falta: reparte palabra por palabra); la regla de la `y` falla en préstamos (`yihad`); no trata la `h` intervocálica como transparente (acierta en `ahora` y `prohibido` por casualidad estructural, no por saberlo). Es una aproximación **declarada**, y su error es local: una palabra que pesa una sílaba de más corre el subtítulo unas décimas dentro de su propia frase, nunca acumula a lo largo del bloque porque la última palabra se ancla exactamente en `fin`. |
| **Anclaje de la última palabra** | El tiempo de fin de la última palabra se fuerza a `fin` en vez de acumular floats redondeados, así el reparto cubre la ventana completa sin drift. El boceto no lo hacía y el error era invisible (milisegundos), pero con bloques largos y redondeo a 3 decimales se acumula. |

### D9 — Mapeo de errores del proveedor a la jerarquía de Kota

| | |
|---|---|
| **Decisión** | Todo fallo que sale de un proveedor es `ErrorDeUsuario` o `ErrorDeSistema` con `codigo`. Nunca un `RuntimeError`, nunca una excepción cruda de la librería. |
| **`ErrorDeUsuario`** | Lo que el usuario puede arreglar solo: `texto_de_voz_vacio` (pidió voz de un bloque vacío), `edge_tts_no_instalado` (le falta el extra `voz-edge`). El criterio es el de `errores.py`: hay una acción concreta que esta persona puede ejecutar. Cuando entre ElevenLabs, su `401` cae acá (`api_key_invalida`): una key vencida se cambia en Ajustes. |
| **`ErrorDeSistema`** | Lo que no depende del usuario: `voz_no_disponible` (cualquier fallo de red o de la librería, con la excepción original encadenada en `__cause__`), `voz_sin_audio` (el servicio respondió pero el audio pesa menos que `_TAMANO_MINIMO_DE_AUDIO`), `escritura_de_audio_fallida` (`OSError` al escribir el WAV), más los de validación de los modelos (D2). |
| **Por qué "audio sospechosamente chico" es error y no se devuelve igual** | Se porta del boceto (`< 1000` bytes). Un MP3 de 200 bytes es un audio que "existe" y dura 0 segundos: pasa todos los chequeos de existencia y aparece como un video mudo con subtítulos que corren. Fallar fuerte acá es mucho más barato que debuggear eso después. |
| **Por qué el proveedor no reintenta** | Lo traduce y lo levanta. El `_reintentar(fn, n_escena, intentos=4)` del boceto vive en quien hace N llamadas y sabe cuánto tiempo total tiene (fuera de scope). Y el `codigo` es exactamente lo que esa capa necesita para decidir: `voz_no_disponible` se reintenta, `api_key_invalida` no — sin el `if "API key" in str(e)` del boceto. |
| **Gotcha** | El `except Exception` que envuelve la llamada al servicio **re-levanta los `KotaError` sin tocarlos** antes de envolver el resto. Sin ese chequeo, un `ErrorDeSistema("voz_sin_audio")` levantado adentro saldría envuelto como `voz_no_disponible` y el código perdería la precisión que es todo el punto de tenerlo. |

### D10 — Duración sin FFmpeg: aproximada y declarada

| | |
|---|---|
| **Decisión** | El proveedor falso sabe su duración exacta (la construye él). El de `edge-tts` la toma del **fin de la última palabra** de `WordBoundary`, y si no hubo eventos, la estima con `palabras / PALABRAS_POR_SEGUNDO`. |
| **Por qué no medir el archivo** | Medir un MP3 (o convertirlo a WAV) necesita FFmpeg, que llega con `render-ffmpeg`. Meter `imageio-ffmpeg` en este change para un campo sería invertir el orden del plan y atar el contrato de voz a una dependencia binaria. |
| **Cuánto se equivoca** | Por abajo, y poco: falta el silencio de cola después de la última palabra (décimas). Para lo que se usa hoy (ordenar bloques y posicionar subtítulos relativos) alcanza. |
| **Cómo se paga la deuda, sin cambiar esta interfaz** | Cuando exista el probe de FFmpeg, la capa de render puede corregir `duracion` midiendo el archivo — es un `float` en un modelo, no un invariante que alguien derivó. Y la caché se puede tirar sin consecuencias (D7), así que las duraciones aproximadas guardadas no son un dato que haya que migrar. |

### D11 — `carpeta_de_cache_de_voz` en `rutas.py`: el único cambio a `kota.core`

| | |
|---|---|
| **Decisión** | Se agrega a `kota.core.rutas` una sola función: `carpeta_de_cache_de_voz(carpeta_del_proyecto: Path) -> Path`, que devuelve `carpeta_del_proyecto / "audio" / "voz"`. Nada más de `kota.core` se toca. |
| **Por qué ahí** | `rutas.py` es el módulo que ya concentra "dónde viven las cosas", justamente para que ningún otro módulo arme rutas a mano (la lección del boceto, que las derivaba de `__file__`). Si `cache.py` hiciera `carpeta / "audio" / "voz"` por su cuenta, habría dos lugares decidiendo el layout de un proyecto. |
| **Por qué recibe un `Path` y no un id de proyecto** | Porque validar un id es de `esquema.validar_id` y resolver la carpeta de un id es de `proyecto.carpeta_de_proyecto`. Si `rutas` aceptara un id tendría que validarlo (importando `esquema`) o no validarlo (y ser una puerta de path traversal). Recibiendo la carpeta ya resuelta, `rutas` sigue siendo composición pura de paths sin un solo import de dominio. |
| **Por qué una subcarpeta `voz/` dentro de `audio/`** | `audio/` ya existe (la crea `proyecto.crear()`) y va a tener más cosas que la caché de TTS: música, el audio final mezclado. Separar la caché en su propia subcarpeta es lo que hace que "borrar la caché" sea borrar una carpeta y no seleccionar archivos por nombre de hash. |
| **Gotcha aceptado a conciencia** | El literal `"audio"` queda en dos lugares: `_SUBCARPETAS` de `proyecto.py` y esta función. Unificarlo obligaba a modificar `proyecto.py`, que este change prefiere dejar intacto por el mismo criterio con el que lo dejó intacto el change anterior. Si aparece un tercer lugar, ahí sí hay que centralizar los nombres de subcarpeta en `rutas.py` y que `proyecto.py` los consuma. |

---

## Especificación

### Requisito 1 — Contrato del proveedor de voz
El sistema **MUST** exponer `ProveedorDeVoz` con un único método de síntesis que
recibe un texto y una ruta de destino.

- **Given** cualquier proveedor concreto, **when** se inspecciona su tipo,
  **then** **MUST** ser instancia de `ProveedorDeVoz` y **MUST** exponer
  `sintetizar(texto, destino)`, `identificador` y `extension_de_audio`.
- **Given** una subclase que no implementa `sintetizar` o `identificador`,
  **when** se la instancia, **then** **MUST** levantar `TypeError` (garantía de
  `abc`), no fallar más tarde al llamarla.
- La firma de `sintetizar` **MUST NOT** incluir ningún parámetro, tipo o nombre
  que refiera a una escena, oración o párrafo; ni `base.py` ni ningún proveedor
  **MUST** importar `kota.core.esquema`, `kota.core.guion` (salvo la constante de
  ritmo, D4) ni `kota.core.escenas`.
- **Given** un texto vacío o en blanco, **when** se sintetiza, **then** **MUST**
  levantar `ErrorDeUsuario` con `codigo="texto_de_voz_vacio"`.
- `PalabraConTiempo` con `texto` vacío tras `strip()`, `inicio` negativo o
  `fin < inicio` **MUST** levantar `ErrorDeSistema`.
- `ResultadoSintesis` con `duracion <= 0` **MUST** levantar `ErrorDeSistema` con
  `codigo="duracion_de_audio_invalida"`, y con `palabras == []` **MUST**
  levantar `ErrorDeSistema` con `codigo="palabras_vacias"` (la ausencia de
  tiempos se expresa **solo** con `None`).
- Los dos modelos **MUST** rechazar campos desconocidos (`extra="forbid"`).

### Requisito 2 — Proveedor falso
- **Given** `ProveedorDeVozFalso()` y un texto de N palabras, **when** se
  sintetiza, **then** el archivo en `destino` **MUST** ser un WAV válido
  (abrible con `wave`) cuya duración **MUST** ser
  `N / palabras_por_segundo` segundos (±1 frame), y `duracion` **MUST**
  coincidir con ese valor.
- **Given** dos textos de largo distinto, **when** se sintetizan, **then** la
  duración del más largo **MUST** ser mayor, proporcionalmente a la cantidad de
  palabras.
- **Given** `con_tiempos=True`, **when** se sintetiza, **then** `palabras`
  **MUST** tener una entrada por palabra del texto, en orden, con
  `palabras[0].inicio == 0.0` y `palabras[-1].fin == duracion`.
- **Given** `con_tiempos=False`, **when** se sintetiza, **then** `palabras`
  **MUST** ser `None` y el WAV **MUST** generarse igual.
- **Given** el mismo texto dos veces, **when** se sintetiza, **then** el
  resultado **MUST** ser idéntico (el proveedor **MUST NOT** usar azar, reloj ni
  red) y `llamadas` **MUST** valer 2.
- `identificador` **MUST** cambiar al cambiar `palabras_por_segundo` o
  `con_tiempos`.
- El proveedor **MUST** crear la carpeta de `destino` si no existe y **MUST NOT**
  importar nada fuera de la stdlib y de `kota`.

### Requisito 3 — Proveedor `edge-tts`: armado de la llamada
- **Given** un doble del módulo `edge_tts`, **when** se sintetiza un bloque,
  **then** **MUST** construirse `Communicate` con el texto, el id de voz, el
  `rate` formateado (`"+0%"`, `"-10%"`) y **MUST** pasarse
  `boundary="WordBoundary"`.
- **Given** un `Communicate` que levanta `TypeError` al recibir `boundary` (una
  versión vieja de la librería), **when** se sintetiza, **then** **MUST**
  reintentarse sin ese argumento y la síntesis **MUST** completarse.
- **Given** un stream con trozos `audio`, **when** se sintetiza, **then** los
  bytes **MUST** escribirse en `destino` en orden y sin modificar.
- **Given** trozos `WordBoundary` con `offset` y `duration` en unidades de 100 ns,
  **when** se sintetiza, **then** cada palabra **MUST** tener
  `inicio == offset / 1e7` y `fin == inicio + duration / 1e7`, redondeados a 3
  decimales.
- **Given** un stream sin ningún `WordBoundary`, **when** se sintetiza, **then**
  `palabras` **MUST** ser `None` (nunca `[]`) y `duracion` **MUST** ser la
  estimación por cantidad de palabras.
- **Given** un stream con `WordBoundary`, **when** se sintetiza, **then**
  `duracion` **MUST** ser el `fin` de la última palabra.
- Ningún test del módulo **MUST** hacer una llamada de red real ni requerir que
  `edge-tts` esté instalado.

### Requisito 4 — Proveedor `edge-tts`: puntuación y errores
- **Given** palabras planas `["hola", "mundo", "cruel"]` y el texto
  `"Hola, mundo cruel."`, **when** se restaura la puntuación, **then** los
  textos **MUST** ser `["Hola,", "mundo", "cruel."]` y los tiempos **MUST**
  quedar intactos (equivalente al caso congelado del boceto).
- **Given** una palabra que no coincide con ningún token de la ventana
  (`"xyz"` contra `"Hola mundo."`), **when** se restaura, **then** **MUST**
  conservarse tal cual, con sus tiempos, sin romper ni descartar nada.
- **Given** una palabra cuyo texto normaliza a vacío, **when** se restaura,
  **then** **MUST NOT** consumir ningún token del texto original (el guard del
  boceto: un match vacío desalinearía todo lo que sigue).
- **Given** que `edge-tts` no está instalado y no se inyectó ningún módulo,
  **when** se sintetiza, **then** **MUST** levantar `ErrorDeUsuario` con
  `codigo="edge_tts_no_instalado"` y el mensaje **MUST** decir cómo instalarlo.
- **Given** un stream que levanta una excepción de red, **when** se sintetiza,
  **then** **MUST** levantar `ErrorDeSistema` con `codigo="voz_no_disponible"` y
  **MUST** encadenar la excepción original en `__cause__`.
- **Given** un stream que devuelve menos de `_TAMANO_MINIMO_DE_AUDIO` bytes,
  **when** se sintetiza, **then** **MUST** levantar `ErrorDeSistema` con
  `codigo="voz_sin_audio"`.
- Un `KotaError` levantado dentro de la síntesis **MUST NOT** quedar envuelto en
  `voz_no_disponible`.

### Requisito 5 — Caché por bloque de texto
- **Given** un proveedor y un texto, **when** se sintetiza con caché **dos
  veces**, **then** el proveedor **MUST** sintetizar **una sola vez** y los dos
  resultados **MUST** ser iguales (misma ruta, misma duración, mismas palabras).
- **Given** la misma caché, **when** cambia el **texto**, **then** **MUST**
  sintetizarse de nuevo y **MUST** escribirse otro archivo de audio.
- **Given** el mismo texto, **when** cambia un **parámetro** del proveedor (voz,
  velocidad, ritmo, modo de tiempos) o el proveedor entero, **then** **MUST**
  sintetizarse de nuevo: la clave **MUST** incluir `identificador`.
- **Given** un resultado sin tiempos (`palabras is None`), **when** se lee de la
  caché, **then** **MUST** seguir siendo `None` (el `None` **MUST** sobrevivir
  al round-trip por JSON).
- **Given** un JSON de metadatos corrupto o inválido, **when** se sintetiza con
  caché, **then** **MUST** loguearse un `warning`, **MUST** re-sintetizarse y
  **MUST NOT** levantarse excepción.
- **Given** un audio borrado a mano con su JSON presente, **when** se sintetiza
  con caché, **then** **MUST** re-sintetizarse.
- La caché **MUST** vivir en `carpeta_de_cache_de_voz(carpeta_del_proyecto)` y
  **MUST** crearla si no existe.

### Requisito 6 — Vocabulario de la caché agnóstico de la granularidad
- Ningún nombre de función, clase, constante, parámetro ni texto de docstring de
  `kota/providers/cache.py` **MUST** contener `escena`/`escenas` (ni
  `oracion`/`parrafo`): la unidad es el **bloque de texto**. Verificado por un
  test que lee el archivo.
- `kota/providers/base.py` **MUST NOT** mencionar `escena` en la firma ni en los
  campos de los modelos.

### Requisito 7 — Reparto aproximado por sílabas
- **When** se cuentan las sílabas de `"sol"`, `"hola"`, `"aire"`, `"cielo"`,
  `"día"`, `"país"`, `"muy"`, `"rey"`, `"ayer"`, `"guion"`, `"aéreo"`,
  `"corazón"`, `"murciélago"`, **then** **MUST** devolver
  `1, 2, 2, 2, 2, 2, 1, 1, 2, 1, 4, 3, 4` respectivamente (diptongos,
  monosílabos con `y`, hiatos por tilde y vocales fuertes contiguas).
- **Given** una palabra sin vocales (`"1984"`, `"pff"`), **when** se cuentan sus
  sílabas, **then** **MUST** devolver 1 (nunca 0: el peso de un token no puede
  ser cero).
- **Given** un texto vacío o en blanco, **when** se reparte, **then** **MUST**
  devolver `[]` sin excepción.
- **Given** un texto de N palabras y una ventana `[inicio, fin]`, **when** se
  reparte, **then** las palabras **MUST** ser N, contiguas
  (`palabras[i].fin == palabras[i+1].inicio`), **MUST** empezar en `inicio` y
  **MUST** terminar exactamente en `fin`.
- **Given** dos palabras con la misma cantidad de sílabas donde **una termina en
  punto**, **when** se reparte, **then** la que tiene puntuación **MUST** recibir
  más tiempo (pausa tras puntuación).
- **Given** `"guion"` y `"área"` en el mismo texto, **when** se reparte,
  **then** `"área"` **MUST** recibir más tiempo que `"guion"` (la inversión que
  el peso por caracteres del boceto no captura).
- Las constantes de pausa y el conjunto de vocales **MUST** estar expresados como
  constantes de módulo con nombre.

### Requisito 8 — Dependencia opcional y ruta de la caché
- `edge-tts` **MUST** estar declarada en `[project.optional-dependencies]` bajo
  un extra propio y **MUST NOT** estar en `dependencies` ni en el extra `dev`.
- `import kota.providers.edge_tts` **MUST** funcionar con `edge-tts`
  **no** instalada (el import de la librería es perezoso).
- `carpeta_de_cache_de_voz(carpeta)` **MUST** devolver
  `carpeta / "audio" / "voz"`, **MUST** ser pura y **MUST NOT** crear nada en
  disco.

---

## Affected Areas

| Área | Impacto | Descripción |
|---|---|---|
| `src/kota/providers/base.py` | New | `ProveedorDeVoz` (ABC), `ResultadoSintesis`, `PalabraConTiempo`, `validar_texto` |
| `src/kota/providers/tiempos.py` | New | `contar_silabas`, `repartir_palabras_por_silabas`, `duracion_estimada`, constantes de pausa |
| `src/kota/providers/falso.py` | New | `ProveedorDeVozFalso` (WAV de silencio con `wave`, contador `llamadas`) |
| `src/kota/providers/edge_tts.py` | New | `ProveedorDeVozEdge`, `restaurar_puntuacion`, `formato_de_velocidad`, import perezoso |
| `src/kota/providers/cache.py` | New | `sintetizar_con_cache`, `clave_de_bloque` |
| `src/kota/core/rutas.py` | Modified | Se agrega `carpeta_de_cache_de_voz` (D11). Es el único cambio en `kota.core` |
| `pyproject.toml` | Modified | Extra `voz-edge = ["edge-tts..."]` |
| `tests/test_proveedor_de_voz_base.py` | New | Requisito 1 |
| `tests/test_proveedor_de_voz_falso.py` | New | Requisito 2 |
| `tests/test_proveedor_de_voz_edge.py` | New | Requisitos 3 y 4 (módulo `edge_tts` doblado) |
| `tests/test_cache_de_voz.py` | New | Requisitos 5 y 6 |
| `tests/test_tiempos_de_voz.py` | New | Requisito 7 |
| `tests/test_rutas.py` | Modified | Requisito 8: la ruta de la caché |
| `tests/test_import_smoke.py` | Modified | Se extiende el guard de ciclos a `kota.providers` |
| `src/kota/core/*` (resto) | Untouched | `esquema`, `proyecto`, `guion`, `escenas`, `imagenes`, `pedido`, `archivos`, `errores`, `registro` sin cambios |
| `tests/caracterizacion_boceto/`, `~/videofacil` | Untouched | Referencia congelada, no dependencia |

## Risks

| Riesgo | Prob. | Mitigación |
|---|---|---|
| La evidencia de la Fase 0 pide sintetizar por oración y la interfaz no sirve | Med | Es el riesgo que D1 mitiga por construcción: cambiar de granularidad es cambiar el **llamador**, no la interfaz ni los proveedores ni la caché (que ya es por bloque de texto). Lo que sí queda pendiente es escribir esa capa |
| El doble de `edge_tts` no refleja la librería real (API cambió, chunks distintos) | **Alta** | El riesgo intrínseco de mockear un servicio: el test prueba el contrato que creemos, no el real. Se acota pegándole al `Communicate(texto, voz, rate=..., boundary=...)` + `stream()` que el boceto usa **en producción hoy**, y dejando la verificación real para una prueba manual (`muestra()` del boceto ya la hace). El extra está pineado por rango de versión |
| La heurística de sílabas se equivoca y los subtítulos se corren | Med | Solo afecta el camino **sin** tiempos exactos (`edge-tts` sí los da). El error es local: la última palabra se ancla en `fin`, así que no acumula. Los límites están documentados en el docstring y cubiertos por tests con casos concretos |
| `duracion` aproximada (sin FFmpeg) se propaga a la caché | Med | Declarado en D10. La caché es descartable, así que no hay dato que migrar: cuando llegue el probe, se borra la carpeta y se recalcula |
| Colisión de hash SHA1 truncado a 16 hex | Low | 64 bits para miles de bloques. El costo de una colisión es un bloque que suena como otro, reparable borrando la caché |
| Olvidarse un parámetro nuevo en `identificador` y servir audio viejo | Med | `identificador` es abstracto (no hay default heredable) y el Requisito 5 exige un test por cada parámetro que afecta el audio. Está anotado como gotcha en D3 |
| Un futuro caller async llama al proveedor dentro de un event loop y `asyncio.run` falla | Low | Documentado en el docstring del método (D5): desde código async hay que usar `asyncio.to_thread` |

## Rollback Plan

Los cinco módulos nuevos de `src/kota/providers/` y sus cinco archivos de test se
borran sin dejar rastro: nadie en `kota.core` los importa (la flecha va en la
otra dirección), así que sacarlos no rompe nada existente. El extra `voz-edge` de
`pyproject.toml` se saca en la misma línea que se agregó; no está en
`dependencies`, así que ningún entorno instalado depende de él. La función
`carpeta_de_cache_de_voz` de `rutas.py` es aditiva y pura: borrarla solo afecta a
código de este change.

Lo único que queda en disco son carpetas `<proyecto>/audio/voz/` con WAVs y JSONs
de caché. No son estado del proyecto (el `proyecto.json` no las menciona y el
esquema **no cambió**, así que no hay migración que revertir): se borran a mano o
se quedan ahí sin molestar. Un `git revert` del commit alcanza.

## Dependencies

- `logging-y-errores-tipados` (ya hecho): `ErrorDeUsuario` / `ErrorDeSistema` con
  `codigo`, `obtener_logger`.
- `core-proyecto-y-esquema` (ya hecho): `kota.core.rutas` (raíz de datos
  configurable), `kota.core.archivos.escribir_json_atomico` / `leer_json`, y la
  carpeta `audio/` que `proyecto.crear()` ya crea.
- `core-guion-y-escenas` (ya hecho): **solo** la constante
  `PALABRAS_POR_SEGUNDO` (D4). Ningún proveedor conoce `Escena`.
- Runtime: nada nuevo obligatorio. `wave`, `hashlib`, `asyncio`, `re` y `unicodedata`
  son stdlib; Pydantic ya estaba. `edge-tts` es **opcional** (extra `voz-edge`) y
  no se instala en el entorno de tests a propósito (D5).
- Habilita: `core-plan-de-render` (decide la granularidad y orquesta N llamadas),
  `render-subtitulos` (consume `PalabraConTiempo`), los timestamps de capítulos de
  YouTube (consumen `duracion`), y un futuro `kota.providers.elevenlabs` (cumple
  este contrato).

## Success Criteria

- [ ] `ProveedorDeVoz.sintetizar(texto, destino)` no menciona escena, oración ni
      párrafo en ninguna parte, y la decisión de granularidad queda documentada
      como pendiente de `core-plan-de-render` (D1)
- [ ] `ResultadoSintesis` / `PalabraConTiempo` validan en el borde y distinguen
      `palabras=None` ("sin tiempos") de una lista con datos, rechazando `[]`
- [ ] `ProveedorDeVozFalso` escribe un WAV real abrible con `wave`, con duración
      proporcional a la cantidad de palabras, en los dos modos de tiempos
- [ ] `ProveedorDeVozEdge` arma `Communicate(..., boundary="WordBoundary")`,
      tolera versiones viejas, y ningún test le pega a la red ni necesita
      `edge-tts` instalada
- [ ] La restauración de puntuación da los mismos resultados que los casos
      congelados en `tests/caracterizacion_boceto/test_voz.py`
- [ ] La caché no re-sintetiza con mismo texto + mismo `identificador`, y sí
      re-sintetiza al cambiar cualquiera de los dos
- [ ] `cache.py` no contiene la palabra "escena" en ningún nombre ni docstring
      (test que lee el archivo)
- [ ] `contar_silabas` acierta los casos del Requisito 7 y documenta sus límites
- [ ] El reparto cubre la ventana completa y ancla la última palabra en `fin`
- [ ] `edge-tts` solo en `[project.optional-dependencies]`, extra `voz-edge`
- [ ] `kota.core` intacto salvo `carpeta_de_cache_de_voz` en `rutas.py`
- [ ] `ruff check .`, `ruff format --check .`, `pytest` en verde (236 tests
      previos incluidos, sin tocar ninguno)
- [ ] `tests/caracterizacion_boceto/` y `videofacil` sin tocar
