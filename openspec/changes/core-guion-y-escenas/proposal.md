# Proposal: Guion, escenas y correspondencia 1:1 con las imágenes

> Documento único: propuesta + especificación + decisiones de arquitectura.
> Este change arregla **el bug más caro del boceto** (la desincronización
> imagen/voz) y establece el contrato de numeración que después usan el pedido
> de prompts, el render y los capítulos de YouTube. Las decisiones se documentan
> con su rationale, no solo con su resultado.

## Intent

El boceto ya sabe dividir un guion en escenas (`videofacil/motor/escenas.py`) y
armar el pedido de prompts para una IA (`videofacil/motor/estilos.py`). Esa
heurística de corte es buena y se porta tal cual: corta en oraciones, parte las
oraciones largas por comas, y cuando tiene que cortar en seco evita hacerlo
después de una palabra débil (`de`, `la`, `en`) — es lo que hace que la voz no
suene cortada a la mitad de una idea.

Lo que **no** se porta es cómo el boceto une escenas con imágenes:

1. **El bug de sincronía.** `repartir_imagenes`
   (`videofacil/motor/escenas.py:119-131`) reparte **proporcionalmente**: cuando
   hay menos imágenes que escenas, la escena `i` recibe la imagen
   `i * n_img // n_escenas`. Con 200 escenas y 199 imágenes (falta **una**, Flow
   no la generó), para toda `i ≥ 1` eso da la imagen **anterior**. Si la que
   falta es la 150, las escenas 2 a 150 muestran la imagen de la escena previa:
   ~75% del video queda atrasado una imagen respecto de la voz. Un hueco local
   se convierte en un error global, y en silencio: no hay ni un warning.
   (Congelado en `tests/caracterizacion_boceto/test_escenas.py::test_repartir_imagenes_con_una_imagen_faltante_desplaza_todo_el_resto`.)
2. **Las escenas no tienen identidad.** Son una `list[str]` anónima: el índice
   es la única referencia, y el índice cambia cada vez que se re-divide el guion.
   Las imágenes ya descargadas dejan de corresponder y nadie se da cuenta.
3. **Los títulos `#` se tiran a la basura.** `_limpiar_linea` devuelve `""` para
   cualquier línea que empiece con `#`. Está bien que no se narren; está mal que
   se pierdan: son exactamente los capítulos y timestamps de YouTube.
4. **Números mágicos sin nombre.** `objetivo * 1.6`, `objetivo * 0.5`,
   `objetivo * 1.5`, `objetivo * 0.35`, `(0, 1, -1, 2, -2, 3, -3)`,
   `puntaje = abs(d) + (0 if ... else 2) + (3 if ... else 0)`. Funciona, pero
   nadie —incluido el autor— puede ajustarlo sin hacer arqueología.
5. **El pedido de prompts viene pegado al catálogo de 6 estilos.**
   `pedido_para_ia(textos, estilo_id, ...)` hace `ESTILOS.get(estilo_id)` adentro:
   para generar un pedido hay que pasar por el catálogo hardcodeado.

## Scope

### In Scope
- `kota.core.guion`: división del guion en escenas **numeradas**, función pura,
  con la heurística del boceto y **constantes con nombre** en vez de números
  mágicos. Captura de los títulos `#` como marca de capítulo.
- `kota.core.imagenes`: correspondencia **1:1 por número** escena ↔ imagen,
  extracción del número de escena desde el nombre de archivo, y reporte de
  faltantes / sobrantes / duplicadas como **advertencia**.
- `kota.core.pedido`: texto del pedido de prompts, numerado con el número de
  escena, con el estilo como **texto suelto** (parámetro, no catálogo).
- `kota.core.escenas`: las operaciones sobre un `Proyecto` (aplicar la división,
  generar el pedido, detectar que la división ya está congelada).
- `kota.core.esquema`: **schema v2** (`guion`, `escenas`, `segundos_por_imagen`,
  `pedido_generado_en`) + migración `1 → 2` con el mecanismo que ya existe.
- Tests de todo lo anterior, incluida la migración v1 → v2 con un
  `proyecto.json` v1 real de fixture.

### Out of Scope
- **El catálogo de estilos.** Los 6 estilos de `videofacil/motor/estilos.py` y
  sus presets (incluido qué `segundos_por_imagen` usa cada uno) son el change
  `estilos-como-presets`. Acá el estilo es un `str` que entra por parámetro.
- **Los timestamps de YouTube.** Este change **persiste** las marcas de capítulo
  (que es la parte que se pierde para siempre si no se captura ahora); calcular
  `00:00 Introducción` necesita la duración real de la voz, que llega con
  `core-voz-enchufable`.
- **Generar imágenes.** Kota no llama a ninguna API de imagen: el usuario lleva
  el pedido a un LLM, los prompts a Google Flow, y baja los archivos a mano. Lo
  único que hace Kota es emparejar lo que aparezca en la carpeta.
- **Renderizar.** El plan de render (qué imagen en qué segundo) es
  `render-ffmpeg`; este change solo define la correspondencia.
- Tocar `tests/caracterizacion_boceto/` o cualquier cosa bajo
  `~/videofacil`. Son referencia congelada, no dependencia.

## Capabilities

### New Capabilities
- `core-guion`: cómo un texto se convierte en escenas numeradas y estables, y
  cómo esos números amarran las imágenes del usuario a la narración.

### Modified Capabilities
- `core-almacenamiento`: el esquema de proyecto pasa a v2. Es la **primera
  migración real** del mecanismo que construyó `core-proyecto-y-esquema`.

---

## Decisiones de arquitectura

### D1 — Cuatro módulos: lo puro separado de lo que toca el `Proyecto`

| | |
|---|---|
| **Decisión** | `guion.py` (texto → escenas), `imagenes.py` (escenas + archivos → emparejamiento), `pedido.py` (escenas + estilo → texto) son **funciones puras**: no leen el proyecto, no escriben disco, no miran el reloj. `escenas.py` es la única capa que recibe y devuelve un `Proyecto`. |
| **Por qué** | La heurística de división es lo que más se va a tocar (presets de estilo, ajuste de ritmo) y es lo que más tests finos necesita. Si `dividir_guion` recibiera un `Proyecto`, cada test de la heurística tendría que construir un proyecto con id válido y `creado`, o peor, tocar disco. Con el corte puro/estado, `tests/test_guion.py` es `texto -> lista esperada` y nada más. |
| **Gotcha** | `escenas.py` **tampoco** escribe a disco: devuelve un `Proyecto` nuevo (`model_copy(update=...)`) y el llamador decide cuándo `proyecto.guardar()`. `kota.core.proyecto` sigue siendo el único módulo de todo Kota que escribe un `proyecto.json`. Si este change agregara un `guardar()` implícito, dos módulos pasarían a tener permiso de escritura y el orden de las escrituras dejaría de ser obvio. |
| **Nota de naming** | El test de `kota.core.escenas` se llama `tests/test_escenas_de_proyecto.py`, **no** `test_escenas.py`: pytest resuelve el nombre de módulo por basename (no hay `__init__.py` en `tests/`) y colisionaría con `tests/caracterizacion_boceto/test_escenas.py`, que está congelado. Es el mismo problema que ya obligó a nombrar `test_nucleo_proyecto.py` en el change anterior. |

### D2 — División del guion: heurística portada, con constantes con nombre

| | |
|---|---|
| **Decisión** | Se porta el algoritmo del boceto **sin cambiarle el comportamiento** (párrafos → oraciones → partir oración larga → agrupar → absorber escena huérfana), reemplazando cada número mágico por una constante de módulo con nombre y un comentario de una línea sobre qué pasa si se sube o se baja. |
| **Por qué no reescribirlo** | La heurística está *sintonizada*: el puntaje `abs(d) + (0 if conector else 2) + (3 if anterior_es_debil else 0)` dice "prefiero cortar cerca del punto ideal, mucho mejor si corto antes de un conector, y nunca justo después de un `de`/`la`/`en`". Eso no se deduce de la nada; sale de escuchar videos mal cortados. Reescribirlo es tirar la sintonización y volver a pagar el aprendizaje. |
| **Constantes** | `PALABRAS_POR_SEGUNDO = 2.5` (ritmo de narración en español); `MINIMO_PALABRAS_POR_ESCENA = 3` (piso del objetivo, el `max(3, ...)` del boceto); `FACTOR_ORACION_LARGA = 1.6` (arriba de `objetivo × esto`, la oración se parte); `FACTOR_CIERRE_TEMPRANO = 0.5` y `FACTOR_DESBORDE = 1.5` (cerrar la escena antes de tiempo si la próxima pieza la pasaría de largo); `FACTOR_ESCENA_HUERFANA = 0.35` y `MINIMO_PALABRAS_HUERFANA = 2` (una escena más corta que eso se pega a la anterior); `DESPLAZAMIENTOS_DE_CORTE = (0, 1, -1, 2, -2, 3, -3)` (hasta dónde se busca un corte mejor); `PENALIDAD_NO_CONECTOR = 2`; `PENALIDAD_TRAS_PALABRA_DEBIL = 3`; `CONECTORES` y `PALABRAS_DEBILES` (renombrado de `DEBILES`). |
| **Trade-off** | Nombrar los umbrales no los valida: siguen siendo los valores del boceto, elegidos a oído. El valor es que ahora son ajustables por alguien que no escribió el código original, y que el día que `estilos-como-presets` quiera un ritmo distinto por estilo, hay un lugar obvio donde engancharlo. |
| **`segundos_por_imagen` es parámetro** | `dividir_guion(texto, *, segundos_por_imagen=...)`, y el valor se **persiste** en el proyecto. Dos razones: re-dividir con otro valor da otra cantidad de escenas, así que comparar dos divisiones solo tiene sentido con el mismo valor a la vista (D7); y es el primer campo que un preset de estilo va a querer fijar. |

### D3 — Los títulos `#` se capturan como capítulo y **cortan** la división

| | |
|---|---|
| **Decisión** | Una línea `^\s*#{1,6}\s*(.+)$` no se narra (igual que en el boceto) pero su texto se conserva: el guion se parte en **segmentos** por título, cada segmento se divide por separado, y la **primera escena** de cada segmento lleva `capitulo="<título>"`. Las demás llevan `capitulo=None`. |
| **Por qué un campo en la escena y no una lista aparte** | Una lista `[{titulo, escena_inicial}]` es información derivable y por lo tanto duplicada: dos lugares que pueden desincronizarse al re-dividir. Con el título en la escena donde arranca el capítulo hay una sola fuente de verdad; la lista que va a necesitar YouTube se calcula con un helper (`capitulos(escenas)` → `list[(numero, titulo)]`) cuando haga falta, en el change de timestamps. |
| **Por qué el título corta la división** | En el boceto el título solo desaparecía, así que el final de un capítulo y el comienzo del siguiente podían terminar **en la misma escena**. Si una escena cruza el límite, el timestamp del capítulo cae en la mitad de una imagen y de una frase: no hay número de escena correcto para poner en `00:00`. Cortar ahí es la única forma de que el capítulo tenga un punto de inicio exacto. |
| **Gotcha (cambia el resultado vs. el boceto)** | Para un mismo guion con títulos, Kota puede devolver **una escena más** que el boceto por cada título intermedio. Es intencional y es la razón de que los tests de división de Kota sean propios y no reutilicen los de caracterización. |
| **Gotcha (modo de párrafos global)** | El boceto decide *una vez para todo el texto* si los párrafos se separan por línea en blanco o por salto simple (`re.split(r"\n\s*\n")` si hay alguna línea en blanco, si no `split("\n")`). Esa decisión **se toma sobre el texto completo** y se aplica igual a todos los segmentos: si se decidiera por segmento, agregar un título cambiaría la forma de cortar de los párrafos vecinos. |
| **Gotcha (títulos sin escenas)** | Un título al final del guion, o dos títulos seguidos sin narración en el medio, dejan un capítulo sin escena donde anclarse. Regla: se conserva el **último** título del grupo (en markdown `# Parte` / `## Sección`, el más específico es el último) y el segmento sin escenas se descarta logueando un `warning`. Nunca es un error: un guion a medio escribir tiene que poder dividirse. |
| **Limpieza** | Se porta tal cual: se quitan viñetas y citas (`^[>*•\-\s]+`), el prefijo `Escena 3:` / `[Toma 12]` (`_PREFIJO` del boceto), los marcadores `**` y `__`, y las `[indicaciones]` enteras; después se colapsan los espacios. `"Hola **mundo** [música épica] esto es."` → `"Hola mundo esto es."`, igual que hoy. |

### D4 — Correspondencia 1:1 por número: el arreglo del bug

| | |
|---|---|
| **Decisión** | Cada escena tiene un `numero` secuencial desde 1, consecutivo y sin huecos (invariante validado en el modelo). El emparejamiento es **por número, no por posición**: la escena 47 usa la imagen cuyo nombre contiene el número 47, y si no hay ninguna, la escena 47 queda sin imagen y **ninguna otra escena se entera**. |
| **Por qué** | Es exactamente la propiedad que el reparto proporcional no tiene. El reparto proporcional convierte un hueco local en un desfase global porque calcula cada asignación **en función del total**; el emparejamiento por número calcula cada asignación en función de **una sola escena**. Con 200 escenas y 199 imágenes, el resultado deja de ser "150 escenas corridas" y pasa a ser "falta la imagen de la escena 150", que es además lo que el usuario puede arreglar: baja esa imagen y listo. |
| **Forma del resultado** | `emparejar_por_numero(escenas, archivos)` devuelve un `Emparejamiento` con cuatro campos separados: `por_escena: dict[int, Path]`, `escenas_sin_imagen: list[int]`, `imagenes_sin_escena: list[Path]` e `imagenes_duplicadas: dict[int, list[Path]]`. Devolver el emparejamiento **y** los problemas por separado es lo que permite que el caller renderice el 99,5% que sí está y al mismo tiempo muestre el aviso. |
| **Duplicadas** | Dos archivos que reclaman el mismo número (`047.png` y `escena_047.jpg`) no son un error: gana el primero en **orden natural** (la clave `orden_natural` del boceto, que ordena `img (2)` antes que `img (10)`), el resto va a `imagenes_duplicadas` con un `warning`. Elegir determinísticamente es más importante que elegir bien: un render que cambia de imagen entre dos corridas es imposible de debuggear. |
| **Número 0 y archivos sin número** | La numeración arranca en 1, así que un `000.png` no corresponde a ninguna escena: cae en `imagenes_sin_escena`, igual que un `portada.png`. Los archivos con extensión que no está en `EXTENSIONES_DE_IMAGEN` se filtran **antes** y no se reportan: un `Thumbs.db` o un `.txt` en la carpeta no es un problema del usuario. |

### D5 — Convención de nombre de archivo: una apuesta razonada, **sin evidencia**

| | |
|---|---|
| **Aviso explícito** | **No hay evidencia real de cómo nombra Google Flow las descargas.** Nadie verificó todavía un archivo bajado de Flow. Lo que sigue es una apuesta diseñada para cubrir variantes plausibles, no un hecho confirmado. Cuando haya un nombre real a la vista, el único lugar a cambiar es la tupla `_PATRONES_DE_NUMERO` de `imagenes.py` — ni el esquema, ni el emparejamiento, ni el pedido. |
| **Decisión** | `numero_de_escena_en_nombre(nombre) -> int \| None` prueba patrones **en orden de prioridad** sobre el nombre sin extensión, y devuelve el primero que matchea (`int()` se come los ceros a la izquierda, así que `047` y `47` son el mismo número). |
| **Algoritmo** | 1. Si la extensión no está en `EXTENSIONES_DE_IMAGEN` → `None`. 2. `base = Path(nombre).stem.strip()`. 3. **Sufijo de duplicado del navegador**: si `base` matchea `^(?P<base>.*\d.*?)\s*\(\s*\d+\s*\)$`, se reemplaza por el grupo `base` (`047 (1)` → `047`). La condición `.*\d.*?` —que el resto ya tenga dígitos— es la que evita romper `img (47)`, donde el paréntesis **es** el número de escena. 4. Primer patrón que matchee: `^(\d+)$` (`047`); `^(?:escena\|scene\|toma\|shot\|img\|imagen\|image\|frame\|pic\|prompt)[\s_\-.]*(\d+)$` con `re.I` (`escena_047`, `Escena 47`, `img-47`, `imagen47`); `^.*\((\d+)\)$` (`img (47)`); `^(\d+)[\s_\-.].*$` (`047_v2`, `047 - caballo`); y como último recurso el **último** grupo de dígitos del nombre (`Flow_2026-03-01_047` → 47). 5. Si el número es 0 o no hay dígitos → `None`. |
| **Por qué el último grupo y no el primero, en el fallback** | Los nombres que generan las herramientas llevan su basura **adelante** (prefijo de la app, fecha, hash) y lo que el usuario agrega o lo que identifica la pieza queda **atrás**. Por eso el fallback mira el final — pero el patrón "número al inicio seguido de separador" va **antes** del fallback, porque `047_v2.png` (el usuario regeneró la escena 47) tiene que leerse 47 y no 2. |
| **Limitación conocida** | `2026-03-01_047.png` (fecha adelante, sin prefijo de herramienta) matchea "número al inicio" y se lee **2026**. Es el precio de soportar `047_v2`. No se intenta arreglar con más heurística porque el costo del error está **acotado por diseño** (D4): ese archivo aparece en `imagenes_sin_escena`, la escena 47 aparece en `escenas_sin_imagen`, y el resto del video no se mueve ni un frame. Un nombre mal leído cuesta una imagen, nunca el 75% del video. |

### D6 — Faltantes y sobrantes: advertencia, nunca excepción

| | |
|---|---|
| **Decisión** | Que falte la imagen de una escena **MUST NOT** levantar excepción. `emparejar_por_numero` siempre devuelve un `Emparejamiento` y, además, loguea un `warning` por cada categoría no vacía (faltantes, sobrantes, duplicadas) con `obtener_logger(__name__)`. |
| **Por qué loguear desde una función pura** | Porque un campo del resultado se puede ignorar y un log no. La función sigue siendo pura en lo que importa (mismo input → mismo output, no toca disco ni estado), y el `warning` garantiza que el problema deja rastro aunque el primer caller que se escriba sea descuidado. Es lo mismo que ya hace `proyecto.listar()` al omitir una carpeta corrupta. |
| **Por qué no `ErrorDeUsuario`** | Porque el escenario normal del usuario **es** tener faltantes: baja 200 imágenes a mano y alguna no se generó. Un error fatal ahí significa "no podés ver tu video hasta que esté perfecto", cuando lo correcto es "mirá el video y fijate que falta la 150". El único error duro de este change es operar sobre un proyecto **sin escenas** (`ErrorDeUsuario`, `codigo="sin_escenas"`): ahí no hay nada que emparejar ni que pedir. |
| **Listar la carpeta** | `listar_imagenes(carpeta) -> list[Path]` (filtra por extensión, ordena con `orden_natural`) es la **única** función de `imagenes.py` que toca el sistema de archivos, y está separada del emparejamiento justamente para que el emparejamiento se pueda testear con nombres inventados. Carpeta inexistente → `[]`, no error. |

### D7 — El reparto proporcional sobrevive como modo explícito, nunca default

| | |
|---|---|
| **Decisión** | `repartir_proporcional(cantidad_de_escenas, imagenes) -> list[list[Path]]` se porta **tal cual** del boceto, con el bug incluido, y queda en `imagenes.py` con un aviso en el docstring. Ninguna ruta de Kota la llama. |
| **Por qué conservarla** | Tiene un caso de uso legítimo que el emparejamiento por número no cubre: "tengo 500 imágenes sueltas sin numerar y 100 escenas, repartilas parejo". Ese caso no tiene desfase posible porque no hay una correspondencia esperada que romper — el bug solo existe cuando hay **menos** imágenes que escenas y alguien espera 1:1. |
| **Por qué nunca como default ni como fallback automático** | Un fallback automático ("si faltan imágenes, reparto proporcional") reintroduce el bug exacto que este change arregla, y encima lo esconde detrás de una recuperación que parece prolija. La única forma de usarla es llamarla por su nombre. |

### D8 — División congelada: `pedido_generado_en` + `forzar=True`

| | |
|---|---|
| **Decisión** | `Proyecto.pedido_generado_en: datetime \| None`. Generar el pedido de prompts lo setea. Con el pedido ya generado, `aplicar_division()` compara la división nueva con la guardada: si **cambiaría** (distinta cantidad de escenas, o distinto texto en alguna), levanta `ErrorDeUsuario(codigo="division_congelada")`; con `forzar=True` aplica igual. |
| **Por qué un timestamp y no un booleano** | Cuesta lo mismo y responde una pregunta más ("¿esto lo pedí antes o después de editar el guion?"), que es justo la que el usuario se va a hacer cuando las imágenes no le cierren. `None` es inequívoco como "todavía no". |
| **Por qué un error con `forzar=` y no solo un aviso** | Las tres opciones eran: aplicar siempre y devolver un aviso, bloquear, o pedir confirmación. Aplicar-y-avisar es inaceptable porque el daño ya está hecho cuando el aviso se lee: el usuario ya bajó 200 imágenes numeradas contra la división vieja y la renumeración silenciosa las desalinea a todas — el mismo tipo de desastre que D4 arregla, por otra puerta. Bloquear está prohibido por requisito explícito del usuario ("no lo bloquees"). Pedir confirmación es la única que muestra el aviso **antes** de perder la correspondencia y deja siempre un camino para seguir: el segundo click. |
| **El error no lleva el diff adentro** | `ErrorDeUsuario` tiene `mensaje` y `codigo`, y así se queda (`errores.py` argumenta explícitamente contra multiplicar subclases). El mensaje en español incluye los números ("la división pasaría de 200 a 187 escenas"); si una UI quiere el detalle completo llama a `comparar_division(escenas_guardadas, escenas_nuevas) -> CambioDeDivision`, que es pura y no tiene efectos. |
| **`forzar=True` resetea el estado** | Si la división cambió, el pedido viejo y las imágenes bajadas contra él ya no corresponden: `pedido_generado_en` vuelve a `None` (la división vuelve a estar "caliente") y se loguea un `warning`. Dejarlo seteado mentiría: diría que existe un pedido que matchea estas escenas, y no existe. |
| **Re-dividir idéntico es un no-op** | Si la división nueva es **igual** a la guardada (misma cantidad y mismos textos), no hay error ni cambio de estado, aunque el proyecto esté congelado. Re-dividir tiene que ser idempotente: si no, un botón "Dividir" tocado dos veces asusta al usuario sin razón. |

### D9 — Pedido de prompts: numerado con el número de escena, estilo como texto suelto

| | |
|---|---|
| **Decisión** | `texto_del_pedido(escenas, *, estilo, formato="16:9") -> str`. El `estilo` es un `str` libre (el fragmento en inglés que se pega al final de cada prompt); si viene vacío o en blanco se usa `ESTILO_POR_DEFECTO = "simple clean illustration"` (el fallback del modo `libre` del boceto). |
| **Por qué sin catálogo** | `pedido_para_ia` del boceto hacía `ESTILOS.get(estilo_id)` adentro: para generar un pedido había que pasar por un `dict` hardcodeado de 6 entradas, y un estilo nuevo significaba editar el módulo que arma el texto. Con el estilo como parámetro, `estilos-como-presets` puede definir los presets que quiera (y leerlos de archivos declarativos, como dice el plan) sin volver a tocar este módulo. |
| **Numeración** | Cada línea de la sección `ESCENAS:` se numera con `escena.numero`, **sin ceros a la izquierda** (`1.`, `2.`, …, `147.`). Ese es el mismo número que después `numero_de_escena_en_nombre` busca en el nombre del archivo, y el emparejamiento ignora el padding (`int("047") == 47`), así que el usuario puede guardar `47.png` o `047.png` indistintamente. Sin padding porque es lo que un LLM reproduce de forma fiable cuando se le piden 200 líneas numeradas; pedirle `047.` invita a que se lo invente distinto a mitad de camino. |
| **Reglas del texto** | Se portan las del boceto (exactamente N prompts, uno por línea empezando con el número de escena, prompts en inglés, carteles cortos en español, mismo personaje y estilo, terminar con `"{estilo}, {formato}"`, nada más que la lista, y el "si no alcanzás, detente y te escribo «continúa»" para guiones largos) y se agrega una: **no renumerar** — los números de escena son los dados, no un `1..N` propio del modelo. Sin esa regla, un LLM que omite una escena corre toda la numeración y rompe la correspondencia antes de que exista un archivo. |
| **Qué no devuelve** | Solo el texto para el LLM. La instrucción al **humano** ("guardá cada imagen con el número de su escena en el nombre") es texto de UI y vive en la capa que muestre el pedido, no acá (`errores.py`/`esquema.py` ya establecieron que el dominio no contiene texto de wizard). |

### D10 — Esquema v2

```json
{
  "schema_version": 2,
  "id": "a1b2c3d4",
  "nombre": "Mi video",
  "creado": "2026-09-10T19:42:07.512000Z",
  "guion": "# Introducción\nHoy vamos a ver tres trucos. El primero es el más simple.",
  "segundos_por_imagen": 3.0,
  "escenas": [
    { "numero": 1, "texto": "Hoy vamos a ver tres trucos.", "capitulo": "Introducción" },
    { "numero": 2, "texto": "El primero es el más simple.", "capitulo": null }
  ],
  "pedido_generado_en": "2026-09-10T20:01:33.004000Z"
}
```

| Campo nuevo | Tipo | Default | Nota |
|---|---|---|---|
| `guion` | `str` | `""` | El texto **original**, crudo, con títulos, negritas e indicaciones. Es la fuente de verdad: las escenas son derivadas y se pueden recalcular; el guion no se puede reconstruir desde las escenas (la limpieza es destructiva). |
| `segundos_por_imagen` | `float` | `3.0` | `0 < x <= 60`, si no `ErrorDeUsuario(codigo="segundos_por_imagen_invalido")`. Se persiste porque es lo que hace comparables dos divisiones (D8) y es el primer campo que un preset va a fijar. |
| `escenas` | `list[Escena]` | `[]` (`default_factory`) | `Escena` es un modelo aparte con `extra="forbid"`: `numero: int ≥ 1`, `texto: str` no vacío tras `strip()`, `capitulo: str \| None = None`. |
| `pedido_generado_en` | `datetime \| None` | `None` | Marca de división congelada (D8). UTC, ISO 8601, igual que `creado`. |

Invariante de `Proyecto` (validador de modelo): `[e.numero for e in escenas]` **MUST** ser
exactamente `[1, 2, …, n]`. Un hueco o un desorden rompe silenciosamente el
emparejamiento por número, así que se rechaza con
`ErrorDeUsuario(codigo="escenas_mal_numeradas")` en el borde del modelo, no más adentro.

**Migración `1 → 2`** con el `@registrar_migracion(desde=1)` que ya existe: un
proyecto v1 no tiene guion todavía, así que todos los campos nuevos van a su
default (`guion=""`, `segundos_por_imagen=3.0`, `escenas=[]`,
`pedido_generado_en=None`) y `schema_version` pasa a 2. Es la migración más
aburrida posible y eso es exactamente lo que se quería probar del mecanismo.

`kota.core.proyecto` **no se toca**: todos los campos nuevos tienen default, así
que `crear()` sigue construyendo un `Proyecto` válido sin mencionarlos, y
`cargar()` ya hace backup (`proyecto.v1.bak`) antes de escribir el migrado. Que
la primera migración real no requiera ni una línea en `proyecto.py` es el
rendimiento de la inversión que hizo `core-proyecto-y-esquema`.

| | |
|---|---|
| **Gotcha de import** | `SEGUNDOS_POR_IMAGEN_POR_DEFECTO = 3.0` vive en **`esquema.py`**, no en `guion.py`, y `guion.py` la importa desde ahí. Es la única constante de la heurística fuera de `guion.py`, y el motivo es un ciclo: `guion.py` necesita `Escena` de `esquema.py`, así que si el default del campo viviera en `guion.py`, `esquema.py` tendría que importarlo de vuelta. |
| **Gotcha de `extra="forbid"`** | Un `proyecto.json` v1 **no** se puede construir como `Proyecto` v2 sin pasar por `migrar()`: faltarían campos (que tienen default, así que eso pasa) pero sobre todo un v2 cargado en una Kota v1 se rechaza por el guard de versión futura. El camino válido es siempre `leer_json` → `migrar` → `Proyecto(**datos)`, que es lo que `cargar()` ya hace. |

---

## Especificación

### Requisito 1 — División del guion en escenas numeradas
El sistema **MUST** convertir un texto de guion en una lista de escenas
numeradas consecutivamente desde 1, con una función pura.

- **Given** un guion con dos párrafos separados por una línea en blanco,
  **when** se divide en modo `parrafos`, **then** devuelve dos escenas con
  `numero` 1 y 2 y el texto de cada párrafo limpio.
- **Given** una oración larga sin puntuación, **when** se divide en modo `auto`,
  **then** se parte en escenas de aproximadamente
  `segundos_por_imagen × PALABRAS_POR_SEGUNDO` palabras, y **MUST NOT** cortar
  inmediatamente después de una palabra de `PALABRAS_DEBILES` cuando existe un
  corte alternativo dentro de `DESPLAZAMIENTOS_DE_CORTE`.
- **Given** un texto con `**negrita**`, `__subrayado__`, `[indicaciones]`,
  viñetas (`- `, `> `, `• `) y prefijos tipo `Escena 3:`, **when** se divide,
  **then** el texto de las escenas **MUST NOT** contener ninguno de esos
  marcadores, y los espacios quedan colapsados.
- **Given** un guion vacío o solo con espacios, **when** se divide, **then**
  devuelve una lista vacía y **MUST NOT** levantar excepción.
- La función **MUST NOT** leer el proyecto, escribir en disco ni usar el reloj.
- Ninguna escena **MUST** tener texto vacío tras `strip()`.
- Los umbrales de la heurística **MUST** estar expresados como constantes de
  módulo con nombre; **MUST NOT** aparecer literales numéricos de ajuste
  (`1.6`, `0.5`, `1.5`, `0.35`, `2`, `3`) dentro de las funciones de corte.

### Requisito 2 — Títulos `#` como marca de capítulo
- **Given** `"# Introducción\nHoy vamos a ver tres trucos."`, **when** se divide,
  **then** la escena 1 **MUST** tener `capitulo == "Introducción"` y su `texto`
  **MUST NOT** contener el título.
- **Given** un guion con un título en el medio, **when** se divide, **then**
  ninguna escena **MUST** contener texto de ambos lados del título (el título
  corta), y la primera escena posterior al título lleva el `capitulo`.
- **Given** un guion sin títulos, **when** se divide, **then** todas las escenas
  tienen `capitulo is None`.
- **Given** dos títulos consecutivos sin narración entre ellos, **when** se
  divide, **then** se conserva el último como `capitulo` de la escena siguiente
  y se loguea un `warning`; **MUST NOT** levantar excepción.
- **Given** un título al final del guion sin texto después, **when** se divide,
  **then** se descarta logueando un `warning` y el resto de las escenas
  **MUST** quedar intacto.

### Requisito 3 — Número de escena en el nombre de archivo
El sistema **MUST** extraer el número de escena del nombre de un archivo de
imagen, o `None` si no puede.

- **When** el nombre es `047.png`, `47.png`, `escena_047.png`, `Escena 47.jpg`,
  `img-47.webp`, `imagen47.png`, `img (47).png`, `047_v2.png`,
  `047 - caballo.png`, `047 (1).png` o `Flow_2026-03-01_047.png`, **then**
  devuelve `47`.
- **When** el nombre no tiene dígitos (`portada.png`) o el número es `0`
  (`000.png`), **then** devuelve `None`.
- **When** la extensión no está en `EXTENSIONES_DE_IMAGEN` (`notas.txt`,
  `Thumbs.db`), **then** devuelve `None`.
- **Given** un nombre con sufijo de duplicado del navegador y sin otros dígitos
  (`img (1).png`), **when** se extrae el número, **then** devuelve `1` (el
  sufijo de duplicado **MUST** ignorarse solo si el resto del nombre ya tiene
  dígitos).
- La función **MUST** ser pura y **MUST NOT** tocar el sistema de archivos.

### Requisito 4 — Emparejamiento 1:1 (el arreglo del bug de sincronía)
- **Given** 10 escenas y 10 imágenes numeradas 1 a 10, **when** se empareja,
  **then** cada escena recibe la imagen de su número, `escenas_sin_imagen` e
  `imagenes_sin_escena` están vacías.
- **Given** 200 escenas y las 200 imágenes **menos la 150**, **when** se
  empareja, **then** `escenas_sin_imagen == [150]`, y todas las demás escenas
  **MUST** tener exactamente la imagen de su propio número — en particular la
  escena 151 **MUST** tener la imagen 151 y **MUST NOT** tener la 150 (este es
  el escenario que el boceto rompía y el que define el change).
- **Given** imágenes con números que no corresponden a ninguna escena, **when**
  se empareja, **then** van a `imagenes_sin_escena` y el emparejamiento del
  resto **MUST NOT** cambiar.
- **Given** dos archivos que reclaman el mismo número, **when** se empareja,
  **then** gana el primero en orden natural, el otro va a
  `imagenes_duplicadas`, y el resultado **MUST** ser el mismo en corridas
  sucesivas.
- Faltantes, sobrantes y duplicadas **MUST** loguear un `warning` y
  **MUST NOT** levantar excepción.
- **Given** cero imágenes, **when** se empareja, **then** `por_escena` está
  vacío, `escenas_sin_imagen` tiene todos los números, y no hay excepción.
- **Given** una carpeta inexistente, **when** se listan las imágenes, **then**
  devuelve `[]` y **MUST NOT** levantar excepción.

### Requisito 5 — Reparto proporcional disponible, nunca automático
- **When** se llama a `repartir_proporcional`, **then** devuelve exactamente lo
  mismo que `videofacil.motor.escenas.repartir_imagenes` para los mismos
  argumentos (incluido el desfase con imágenes faltantes).
- Ninguna función de `kota.core.escenas`, `kota.core.imagenes` ni
  `kota.core.pedido` **MUST** llamarla, ni como default ni como fallback ante
  imágenes faltantes.

### Requisito 6 — Pedido de prompts numerado
- **Given** 3 escenas y un estilo, **when** se genera el pedido, **then** el
  texto **MUST** contener una línea por escena que empieza con
  `"{numero}. "` usando el `numero` de la escena, **MUST** contener la cantidad
  exacta de escenas en las reglas, y **MUST** terminar cada instrucción de
  estilo con `"{estilo}, {formato}"`.
- **Given** un estilo vacío o en blanco, **when** se genera el pedido, **then**
  se usa `ESTILO_POR_DEFECTO` y **MUST NOT** levantar excepción.
- El pedido **MUST** incluir la instrucción de no renumerar las escenas.
- El módulo **MUST NOT** importar ningún catálogo de estilos ni contener
  fragmentos de estilo hardcodeados más allá de `ESTILO_POR_DEFECTO`.
- **Given** un proyecto sin escenas, **when** se pide generar el pedido,
  **then** **MUST** levantar `ErrorDeUsuario` con `codigo="sin_escenas"`.

### Requisito 7 — División congelada al generar el pedido
- **Given** un proyecto con escenas, **when** se genera el pedido, **then**
  `pedido_generado_en` **MUST** quedar seteado con un `datetime` UTC y el texto
  del pedido se devuelve junto al proyecto actualizado.
- **Given** un proyecto con `pedido_generado_en` seteado, **when** se aplica una
  división que produce **distinta cantidad de escenas o distinto texto** en
  alguna, **then** **MUST** levantar `ErrorDeUsuario` con
  `codigo="division_congelada"`, el mensaje **MUST** incluir la cantidad de
  escenas antes y después, y el proyecto **MUST NOT** quedar modificado.
- **Given** el mismo caso con `forzar=True`, **when** se aplica, **then** la
  división nueva se aplica, `pedido_generado_en` **MUST** volver a `None`, y
  **MUST** loguearse un `warning`.
- **Given** un proyecto congelado, **when** se aplica una división **idéntica**
  a la guardada, **then** **MUST NOT** levantar excepción y
  `pedido_generado_en` **MUST** conservarse.
- **Given** un proyecto sin pedido generado, **when** se aplica cualquier
  división, **then** se aplica sin error.
- `comparar_division` **MUST** ser pura y **MUST NOT** modificar nada.
- Ninguna función de `kota.core.escenas` **MUST** escribir en disco; todas
  devuelven un `Proyecto` nuevo.

### Requisito 8 — Esquema v2 y migración v1 → v2
- `SCHEMA_VERSION` **MUST** ser 2, y **MUST** existir una migración registrada
  con `@registrar_migracion(desde=1)`.
- **Given** un `proyecto.json` v1 real en disco, **when** se carga, **then**
  devuelve un `Proyecto` v2 con `guion == ""`, `escenas == []`,
  `segundos_por_imagen == 3.0` y `pedido_generado_en is None`, **MUST** dejar un
  backup `proyecto.v1.bak` idéntico al original, y el `proyecto.json` en disco
  **MUST** quedar en v2.
- **Given** una lista de escenas con numeración no consecutiva (`[1, 3]`, `[2]`,
  `[1, 1]`), **when** se construye el `Proyecto`, **then** **MUST** levantar
  `ErrorDeUsuario` con `codigo="escenas_mal_numeradas"`.
- **Given** `segundos_por_imagen` `0`, negativo o mayor a 60, **when** se
  construye el `Proyecto`, **then** **MUST** levantar `ErrorDeUsuario` con
  `codigo="segundos_por_imagen_invalido"`.
- **Given** una `Escena` con `numero` menor a 1 o `texto` vacío tras `strip()`,
  **when** se construye, **then** **MUST** levantar `ErrorDeUsuario`.
- **When** se crea un proyecto nuevo, **then** **MUST** nacer en v2 con los
  campos nuevos en su default, **sin** requerir cambios en
  `kota.core.proyecto`.

---

## Affected Areas

| Área | Impacto | Descripción |
|---|---|---|
| `src/kota/core/esquema.py` | Modified | `SCHEMA_VERSION = 2`, modelo `Escena`, campos `guion`/`segundos_por_imagen`/`escenas`/`pedido_generado_en`, invariante de numeración, migración `1 → 2`, `SEGUNDOS_POR_IMAGEN_POR_DEFECTO` |
| `src/kota/core/guion.py` | New | `dividir_guion`, constantes con nombre, captura de capítulos, limpieza |
| `src/kota/core/imagenes.py` | New | `numero_de_escena_en_nombre`, `emparejar_por_numero`, `Emparejamiento`, `listar_imagenes`, `orden_natural`, `repartir_proporcional` |
| `src/kota/core/pedido.py` | New | `texto_del_pedido`, `ESTILO_POR_DEFECTO` |
| `src/kota/core/escenas.py` | New | `aplicar_division`, `generar_pedido`, `comparar_division`, `CambioDeDivision` |
| `src/kota/core/proyecto.py` | Untouched | No requiere cambios: los campos v2 tienen default y `cargar()` ya migra con backup |
| `tests/test_guion.py` | New | Requisitos 1 y 2 |
| `tests/test_imagenes.py` | New | Requisitos 3, 4 y 5 |
| `tests/test_pedido.py` | New | Requisito 6 |
| `tests/test_escenas_de_proyecto.py` | New | Requisito 7 (nombre distinto de `test_escenas.py` por la colisión de basename con `caracterizacion_boceto/`) |
| `tests/test_esquema.py` | Modified | Se agregan los casos del Requisito 8 (modelo `Escena`, invariantes, migración v1 → v2) |
| `tests/test_nucleo_proyecto.py` | Modified | Se agrega la carga de un `proyecto.json` v1 real; se confirma que los tests de migración existentes siguen verdes con la cadena v0 → v1 → v2 |
| `tests/fixtures/proyecto_v1.json` | New | `proyecto.json` v1 real como fixture de migración |
| `tests/caracterizacion_boceto/`, `~/videofacil` | Untouched | Referencia congelada, no dependencia |

## Risks

| Riesgo | Prob. | Mitigación |
|---|---|---|
| La convención de nombre de archivo no matchea lo que baja Google Flow | **Alta** | Es una apuesta declarada (D5), no un hecho. Todo el conocimiento del formato está en una sola tupla (`_PATRONES_DE_NUMERO`); un nombre real nuevo se soporta agregando un patrón y un caso al test parametrizado, sin tocar esquema ni emparejamiento. El costo de un nombre mal leído está acotado a una escena (D4) |
| Un nombre ambiguo se lee mal y el usuario no entiende por qué falta una imagen | Med | El `warning` nombra el archivo y el número que se le leyó; faltante y sobrante aparecen juntos en el mismo reporte, que es la pista obvia |
| Cortar la división por título cambia la cantidad de escenas respecto del boceto | Med | Intencional y documentado (D3). Los tests de Kota son propios; los de caracterización siguen congelando el boceto sin cambios |
| `forzar=True` usado por reflejo desalinea imágenes ya bajadas | Med | El error trae los números antes/después en el mensaje, y `forzar=True` resetea `pedido_generado_en` para que quede explícito que hay que volver a pedir los prompts |
| La heurística portada difiere del boceto en un caso borde no cubierto | Low | Los casos que los tests de caracterización ya congelan se replican como tests propios de Kota (menos los que cambian a propósito por D3) |
| Escenas mal numeradas escritas a mano en el JSON | Low | Invariante en el modelo (`escenas_mal_numeradas`): se rechaza en el borde, no a mitad de un render |

## Rollback Plan

Los cuatro módulos nuevos (`guion.py`, `imagenes.py`, `pedido.py`,
`escenas.py`) y sus tests se borran sin dejar rastro. El único cambio
persistente es el esquema: un proyecto cargado con esta versión queda escrito en
**v2** en disco, y una Kota revertida a `SCHEMA_VERSION = 1` lo rechazaría con
`proyecto_de_version_futura`. La recuperación es renombrar
`proyecto.v1.bak` → `proyecto.json`, que existe para cada proyecto migrado
justamente por esto y nunca se borra (D5 del change anterior). Un `git revert`
del commit más ese rename deja todo en el estado de `core-proyecto-y-esquema`.

## Dependencies

- `core-proyecto-y-esquema` (ya hecho): `Proyecto`, `SCHEMA_VERSION`,
  `registrar_migracion` / `migrar` con backup, `crear`/`cargar`/`guardar`,
  escritura atómica.
- `logging-y-errores-tipados` (ya hecho): `ErrorDeUsuario`/`ErrorDeSistema` con
  `codigo`, `obtener_logger`.
- Sin dependencias nuevas de runtime (solo `re`, `pathlib`, `datetime`,
  `dataclasses` y Pydantic, que ya está).
- Habilita: `estilos-como-presets` (consume `texto_del_pedido` y
  `segundos_por_imagen`), `core-voz-enchufable` (consume `escenas`),
  `render-ffmpeg` (consume el `Emparejamiento`), y los capítulos/timestamps de
  YouTube (consumen `Escena.capitulo`).

## Success Criteria

- [ ] `dividir_guion` es pura, devuelve escenas numeradas desde 1 y no tiene
      literales de ajuste dentro de las funciones de corte
- [ ] Los títulos `#` no se narran, se persisten como `Escena.capitulo` y cortan
      la división
- [ ] `numero_de_escena_en_nombre` resuelve las 11 variantes del Requisito 3, y
      la apuesta sin evidencia está declarada en el código y en la propuesta
- [ ] 200 escenas / 199 imágenes deja exactamente **una** escena sin imagen y
      ninguna otra desplazada (el bug del boceto, con test explícito)
- [ ] Faltantes, sobrantes y duplicadas son `warning`, nunca excepción
- [ ] `repartir_proporcional` existe, replica el boceto y no la llama nadie
- [ ] `pedido_generado_en` congela la división; re-dividir distinto falla con
      `division_congelada` y `forzar=True` avanza reseteando el estado
- [ ] `texto_del_pedido` numera con el número de escena y recibe el estilo como
      `str`, sin catálogo
- [ ] `SCHEMA_VERSION = 2` con migración `1 → 2` registrada y un test que carga
      un `proyecto.json` v1 real, verificando el backup `proyecto.v1.bak`
- [ ] `kota.core.proyecto` sin cambios
- [ ] `ruff check .`, `ruff format --check .`, `pytest` en verde
- [ ] `tests/caracterizacion_boceto/` y `videofacil` sin tocar
