# Tasks: Guion, escenas y correspondencia 1:1 con las imágenes

> La propuesta (`proposal.md`) ya está escrita y aprobada — decisiones D1-D10 y
> Requisitos 1-8. Este checklist no las repite ni las rediscute: solo las
> implementa. Ante cualquier duda de nombre de función, nombre de campo o
> formato de dato, la propuesta manda.
>
> Restricciones duras: **no** tocar `tests/caracterizacion_boceto/`, **no** tocar
> nada bajo `~/videofacil` (solo lectura), **no** modificar
> `src/kota/core/proyecto.py`.

## Phase 1: Esquema v2 (Requisito 8, D10)

- [x] 1.1 En `src/kota/core/esquema.py`: constante `SEGUNDOS_POR_IMAGEN_POR_DEFECTO = 3.0`
      (vive acá, no en `guion.py`, para evitar el ciclo de imports — D10)
- [x] 1.2 Modelo `Escena` (Pydantic `BaseModel`, `extra="forbid"`): `numero: int`
      (≥ 1, si no `ErrorDeUsuario(codigo="numero_de_escena_invalido")`),
      `texto: str` (no vacío tras `strip()`, `ErrorDeUsuario(codigo="texto_de_escena_invalido")`),
      `capitulo: str | None = None`
- [x] 1.3 Validadores de `Escena` en `mode="before"` y levantando `ErrorDeUsuario`
      directo, siguiendo el patrón ya documentado en el docstring de `esquema.py`
      (Pydantic solo envuelve `ValueError`/`TypeError`/`AssertionError`)
- [x] 1.4 Campos nuevos en `Proyecto`: `guion: str = ""`,
      `segundos_por_imagen: float = SEGUNDOS_POR_IMAGEN_POR_DEFECTO`,
      `escenas: list[Escena] = Field(default_factory=list)`,
      `pedido_generado_en: datetime | None = None` — **todos con default**, para que
      `crear()` siga funcionando sin tocar `proyecto.py` (D10)
- [x] 1.5 Validación de `segundos_por_imagen`: `0 < x <= 60`, si no
      `ErrorDeUsuario(codigo="segundos_por_imagen_invalido")`
- [x] 1.6 Invariante de numeración (`model_validator(mode="after")`):
      `[e.numero for e in escenas]` debe ser `[1, 2, …, n]`, si no
      `ErrorDeUsuario(codigo="escenas_mal_numeradas")` (D10)
- [x] 1.7 `SCHEMA_VERSION = 1` → `2`
- [x] 1.8 Migración `@registrar_migracion(desde=1)`: copia el dict, setea
      `schema_version=2` y los cuatro campos nuevos en su default; no toca los
      campos de v1
- [x] 1.9 Actualizar el docstring de módulo de `esquema.py`: qué agrega v2 y por
      qué `SEGUNDOS_POR_IMAGEN_POR_DEFECTO` vive ahí (gotcha del ciclo, D10)
- [x] 1.10 `tests/fixtures/proyecto_v1.json`: un `proyecto.json` v1 real
      (`schema_version: 1`, `id`, `nombre`, `creado` ISO 8601), sin los campos de v2
- [x] 1.11 `tests/test_esquema.py` (agregar, no reescribir): `Escena` válida;
      `numero` 0 y negativo; `texto` vacío y solo espacios; `capitulo` presente y
      `None`; `Escena` con campo desconocido rechazada
- [x] 1.12 `tests/test_esquema.py`: `Proyecto` v2 con escenas válidas;
      numeración `[1, 3]`, `[2]`, `[1, 1]`, `[2, 1]` → `escenas_mal_numeradas`;
      `segundos_por_imagen` `0`, `-1`, `61` → `segundos_por_imagen_invalido`;
      `3.0` y `60` aceptados
- [x] 1.13 `tests/test_esquema.py`: `Proyecto` construido solo con los campos de
      v1 (como hace `crear()`) obtiene los defaults de v2
- [x] 1.14 `tests/test_esquema.py`: la migración registrada `1 → 2` aplicada a
      los datos del fixture devuelve `schema_version == 2` y los cuatro defaults
- [x] 1.15 `tests/test_nucleo_proyecto.py` (agregar): escribir el fixture v1 en
      `carpeta_de_proyectos()/<id>/proyecto.json`, `cargar()`, y verificar
      `schema_version == 2`, defaults de v2, `proyecto.v1.bak` idéntico al
      original y `proyecto.json` reescrito en v2 (Requisito 8)
- [x] 1.16 Confirmar que los tests de migración que ya existen en
      `tests/test_nucleo_proyecto.py` siguen verdes: la cadena ahora es
      v0 → v1 (ficticia, inyectada) → v2 (real, registrada), y el backup sigue
      siendo `proyecto.v0.bak`

## Phase 2: `kota.core.guion` — división pura (Requisitos 1 y 2, D1/D2/D3)

- [x] 2.1 Crear `src/kota/core/guion.py` con docstring de módulo: qué se porta
      del boceto, qué cambia (títulos como capítulo y corte por título) y por qué
- [x] 2.2 Constantes con nombre (D2): `PALABRAS_POR_SEGUNDO`,
      `MINIMO_PALABRAS_POR_ESCENA`, `FACTOR_ORACION_LARGA`,
      `FACTOR_CIERRE_TEMPRANO`, `FACTOR_DESBORDE`, `FACTOR_ESCENA_HUERFANA`,
      `MINIMO_PALABRAS_HUERFANA`, `DESPLAZAMIENTOS_DE_CORTE`,
      `PENALIDAD_NO_CONECTOR`, `PENALIDAD_TRAS_PALABRA_DEBIL`, `CONECTORES`,
      `PALABRAS_DEBILES` — cada una con un comentario de una línea sobre el
      efecto de subirla o bajarla
- [x] 2.3 Regexes con nombre: título markdown (`^\s*#{1,6}\s*(.+)$`), prefijo de
      escena (`_PREFIJO` del boceto), viñetas/citas, `[indicaciones]`
- [x] 2.4 Limpieza de línea: viñetas, prefijo de escena, `**`/`__`,
      `[indicaciones]`, colapso de espacios — mismo resultado que el boceto
      (los títulos ya no se descartan acá: se manejan en la segmentación)
- [x] 2.5 Segmentación por título: el texto se parte en segmentos, cada uno con
      su título (o `None`); el modo de párrafos (línea en blanco vs. salto
      simple) se decide **una vez sobre el texto completo** y se aplica a todos
      los segmentos (gotcha de D3)
- [x] 2.6 Títulos consecutivos sin narración: se conserva el último, `warning`
      logueado; segmento sin escenas: se descarta con `warning` (D3)
- [x] 2.7 Portar `_oraciones`, `_partir_palabras`, `_partir_larga`, `_agrupar`
      usando las constantes de 2.2 en vez de los literales del boceto
- [x] 2.8 Absorción de escena huérfana (texto más corto que
      `max(MINIMO_PALABRAS_HUERFANA, objetivo * FACTOR_ESCENA_HUERFANA)`) **dentro
      del segmento**, nunca cruzando un límite de capítulo (D3)
- [x] 2.9 `dividir_guion(texto, *, segundos_por_imagen=SEGUNDOS_POR_IMAGEN_POR_DEFECTO, modo="auto") -> list[Escena]`:
      numera globalmente desde 1 y pone `capitulo` en la primera escena de cada
      segmento con título; `modo="parrafos"` (un párrafo = una escena) se conserva
- [x] 2.10 Texto vacío / solo espacios / solo títulos → `[]`, sin excepción
- [x] 2.11 `tests/test_guion.py` — división (Requisito 1): dos párrafos en modo
      `parrafos`; oración larga en modo `auto` partida en escenas del tamaño
      esperado; corte que no cae después de una palabra débil; limpieza de
      `**negrita**`/`__`/`[indicaciones]`/viñeta/`Escena 3:`; espacios colapsados;
      numeración consecutiva desde 1; `segundos_por_imagen` más chico da más
      escenas y más grande da menos; texto vacío y solo espacios → `[]`; ninguna
      escena con texto vacío
- [x] 2.12 `tests/test_guion.py` — capítulos (Requisito 2): título al inicio →
      `capitulo` en la escena 1 y el título no narrado; título en el medio →
      ninguna escena cruza el límite y la siguiente lleva el `capitulo`; guion sin
      títulos → todos `capitulo is None`; dos títulos seguidos → gana el último +
      `warning` (`caplog`); título al final sin texto → descartado + `warning`, el
      resto intacto; `###` y `#` tratados igual
- [x] 2.13 `tests/test_guion.py` — pureza: la función no escribe nada (verificar
      que no se crea ningún archivo en `tmp_path` al dividir) y no necesita
      `kota_datos_tmp`

## Phase 3: `kota.core.imagenes` — emparejamiento 1:1 (Requisitos 3, 4 y 5, D4/D5/D6/D7)

- [x] 3.1 Crear `src/kota/core/imagenes.py` con docstring de módulo que declare
      **explícitamente** que la convención de nombre es una apuesta sin evidencia
      de cómo nombra Google Flow las descargas, y que el único lugar a cambiar
      cuando haya un nombre real es `_PATRONES_DE_NUMERO` (D5)
- [x] 3.2 `EXTENSIONES_DE_IMAGEN` (portada del boceto) y `orden_natural(nombre)`
      (portada del boceto, ordena `img (2)` antes que `img (10)`)
- [x] 3.3 `_SUFIJO_DUPLICADO = re.compile(r"^(?P<base>.*\d.*?)\s*\(\s*\d+\s*\)$")`
      con comentario: solo se quita si el resto ya tiene dígitos, para no romper
      `img (47)` (D5)
- [x] 3.4 `_PATRONES_DE_NUMERO` en orden de prioridad (D5): `^(\d+)$`;
      `^(?:escena|scene|toma|shot|img|imagen|image|frame|pic|prompt)[\s_\-.]*(\d+)$`
      con `re.I`; `^.*\((\d+)\)$`; `^(\d+)[\s_\-.].*$`; y el fallback del último
      grupo de dígitos
- [x] 3.5 `numero_de_escena_en_nombre(nombre: str) -> int | None`: filtro de
      extensión, `stem.strip()`, sufijo de duplicado, primer patrón que matchea,
      `int()` (se come los ceros a la izquierda), `0` → `None`
- [x] 3.6 `Emparejamiento` (dataclass frozen): `por_escena: dict[int, Path]`,
      `escenas_sin_imagen: list[int]`, `imagenes_sin_escena: list[Path]`,
      `imagenes_duplicadas: dict[int, list[Path]]`
- [x] 3.7 `emparejar_por_numero(escenas: Sequence[Escena], archivos: Iterable[Path]) -> Emparejamiento`:
      por número, nunca por posición; orden natural para resolver duplicados
      (gana el primero); listas ordenadas para que el resultado sea reproducible
- [x] 3.8 Loguear un `warning` por categoría no vacía, nombrando archivo y número
      leído; **nunca** levantar excepción (D6)
- [x] 3.9 `listar_imagenes(carpeta: Path) -> list[Path]`: única función del módulo
      que toca el filesystem; filtra por extensión, ordena con `orden_natural`,
      carpeta inexistente → `[]`
- [x] 3.10 `repartir_proporcional(cantidad_de_escenas, imagenes) -> list[list[Path]]`:
      portada tal cual del boceto, con aviso en el docstring de que arrastra el
      desfase y que no la llama ninguna ruta de Kota (D7)
- [x] 3.11 `tests/test_imagenes.py` — nombres (Requisito 3), test parametrizado
      con las 11 variantes que dan `47`: `047.png`, `47.png`, `escena_047.png`,
      `Escena 47.jpg`, `img-47.webp`, `imagen47.png`, `img (47).png`,
      `047_v2.png`, `047 - caballo.png`, `047 (1).png`,
      `Flow_2026-03-01_047.png`
- [x] 3.12 `tests/test_imagenes.py` — nombres que dan `None`: `portada.png`,
      `000.png`, `notas.txt`, `Thumbs.db`, `""`; y `img (1).png` → `1`
      (sufijo de duplicado ignorado solo si el resto tiene dígitos)
- [x] 3.13 `tests/test_imagenes.py` — **el test del bug** (Requisito 4): 200
      escenas y las 200 imágenes menos la 150 → `escenas_sin_imagen == [150]`, la
      escena 151 tiene la imagen 151, la 2 tiene la 2, y `por_escena` tiene 199
      entradas todas con su propio número (referenciar en el docstring el caso
      que `caracterizacion_boceto/test_escenas.py` congela para el boceto)
- [x] 3.14 `tests/test_imagenes.py` — emparejamiento: caso exacto 1:1 sin
      faltantes ni sobrantes; imágenes con números fuera de rango → sobrantes sin
      afectar al resto; cero imágenes → todas las escenas faltantes sin excepción;
      sin escenas → todo sobrante; duplicadas → gana el primero en orden natural
      y el resultado es estable en dos corridas
- [x] 3.15 `tests/test_imagenes.py` — avisos: faltantes, sobrantes y duplicadas
      loguean `warning` (`caplog`) y no levantan excepción (Requisito 4/D6)
- [x] 3.16 `tests/test_imagenes.py` — `listar_imagenes`: filtra extensiones,
      ordena `img (2)` antes de `img (10)`, carpeta inexistente → `[]`
- [x] 3.17 `tests/test_imagenes.py` — `repartir_proporcional` (Requisito 5):
      replica los casos de `caracterizacion_boceto/test_escenas.py` (exacto 1:1,
      más imágenes que escenas agrupadas, 10 escenas / 9 imágenes con el desfase,
      0 escenas, 0 imágenes) y un test que verifica que ningún módulo de Kota la
      importa

## Phase 4: `kota.core.pedido` — pedido de prompts (Requisito 6, D9)

- [x] 4.1 Crear `src/kota/core/pedido.py` con docstring: por qué el estilo entra
      como `str` y no desde un catálogo (D9), y que el catálogo es el change
      `estilos-como-presets`
- [x] 4.2 `ESTILO_POR_DEFECTO = "simple clean illustration"` (fallback del modo
      `libre` del boceto) y `FORMATO_POR_DEFECTO = "16:9"`
- [x] 4.3 `texto_del_pedido(escenas, *, estilo, formato=FORMATO_POR_DEFECTO) -> str`:
      plantilla portada del boceto con la cantidad exacta de escenas, las reglas
      (inglés, carteles cortos en español, mismo personaje/estilo, terminar con
      `"{estilo}, {formato}"`, nada más que la lista, el "detenete y te escribo
      «continúa»") **más** la regla nueva de **no renumerar**
- [x] 4.4 Numeración de la sección `ESCENAS:` con `escena.numero`, sin ceros a la
      izquierda (`1.`, `2.`, …) — el mismo número que busca
      `numero_de_escena_en_nombre` (D9)
- [x] 4.5 `estilo` vacío o en blanco → `ESTILO_POR_DEFECTO`, sin excepción
- [x] 4.6 `tests/test_pedido.py`: una línea por escena empezando con su número;
      numera con `escena.numero` y no con la posición (probar con escenas 1..3 y
      verificar el texto exacto de las líneas); la cantidad de escenas aparece en
      las reglas; el estilo y el formato aparecen juntos; estilo vacío/blanco usa
      `ESTILO_POR_DEFECTO`; la regla de no renumerar está presente; el módulo no
      importa ningún catálogo de estilos

## Phase 5: `kota.core.escenas` — estado del proyecto (Requisito 7, D1/D8)

- [x] 5.1 Crear `src/kota/core/escenas.py` con docstring: esta es la única capa
      que toca el `Proyecto`, y **no** escribe a disco — devuelve un `Proyecto`
      nuevo y el llamador decide cuándo `proyecto.guardar()` (D1)
- [x] 5.2 `CambioDeDivision` (dataclass frozen): `escenas_antes: int`,
      `escenas_despues: int`, `numeros_con_texto_distinto: list[int]`,
      `rompe_correspondencia: bool`
- [x] 5.3 `comparar_division(escenas_guardadas, escenas_nuevas) -> CambioDeDivision`:
      pura, sin efectos; `rompe_correspondencia` es `True` si cambia la cantidad
      o el texto de alguna escena ya numerada
- [x] 5.4 `aplicar_division(proyecto, texto, *, segundos_por_imagen=None, forzar=False) -> Proyecto`:
      divide con `kota.core.guion`, guarda `guion`, `escenas` y
      `segundos_por_imagen` en un `Proyecto` nuevo (`model_copy(update=...)`);
      `segundos_por_imagen=None` usa el que ya tiene el proyecto
- [x] 5.5 Guard de división congelada (D8): si `pedido_generado_en` no es `None`
      y `rompe_correspondencia`, `ErrorDeUsuario(codigo="division_congelada")`
      con la cantidad antes/después en el mensaje, **sin** modificar el proyecto
- [x] 5.6 `forzar=True`: aplica, setea `pedido_generado_en=None` y loguea un
      `warning` avisando que las imágenes ya descargadas pueden no corresponder
- [x] 5.7 División idéntica sobre un proyecto congelado: no-op sin error,
      `pedido_generado_en` se conserva (idempotencia, D8)
- [x] 5.8 `generar_pedido(proyecto, *, estilo, formato=...) -> tuple[Proyecto, str]`:
      `ErrorDeUsuario(codigo="sin_escenas")` si no hay escenas; si hay, devuelve
      el proyecto con `pedido_generado_en=datetime.now(UTC)` y el texto de
      `kota.core.pedido`
- [x] 5.9 `tests/test_escenas_de_proyecto.py` (nombre elegido así por la colisión
      de basename con `caracterizacion_boceto/test_escenas.py`, ver D1):
      `aplicar_division` sobre un proyecto nuevo guarda guion + escenas +
      `segundos_por_imagen`; `segundos_por_imagen=None` reutiliza el del proyecto
- [x] 5.10 `tests/test_escenas_de_proyecto.py`: `generar_pedido` setea
      `pedido_generado_en` y devuelve el texto; proyecto sin escenas →
      `sin_escenas`
- [x] 5.11 `tests/test_escenas_de_proyecto.py` — congelada (Requisito 7):
      re-dividir con otro `segundos_por_imagen` tras generar el pedido →
      `division_congelada` con los números en el mensaje y el proyecto intacto;
      con `forzar=True` aplica, resetea `pedido_generado_en` y loguea `warning`;
      re-dividir idéntico no falla y conserva `pedido_generado_en`; un proyecto
      sin pedido generado se re-divide sin error
- [x] 5.12 `tests/test_escenas_de_proyecto.py`: `comparar_division` detecta
      cantidad distinta, texto distinto con misma cantidad, e igualdad; y ninguna
      función del módulo escribe archivos (el `proyecto.json` en disco no cambia
      hasta que el test llame a `proyecto.guardar()`)
- [x] 5.13 Test de integración corto: `crear()` → `aplicar_division()` →
      `guardar()` → `cargar()` devuelve las mismas escenas y capítulos
      (round-trip por JSON, con `kota_datos_tmp`)

## Phase 6: Verificación transversal

- [x] 6.1 Ningún test nuevo toca la raíz de datos real: los de `guion`,
      `imagenes` y `pedido` no la necesitan (son puros); los de `escenas` y
      `proyecto` usan la fixture `kota_datos_tmp`
- [x] 6.2 `tests/caracterizacion_boceto/` sin modificar (confirmar con
      `git status`) y ningún archivo bajo `~/videofacil` tocado
- [x] 6.3 `src/kota/core/proyecto.py` sin modificar (D10)
- [x] 6.4 Sin imports circulares: `esquema` no importa `guion`/`imagenes`/
      `pedido`/`escenas`; `guion`, `imagenes` y `pedido` importan solo `esquema`,
      `errores` y `registro`
- [x] 6.5 `ruff check .` en verde
- [x] 6.6 `ruff format --check .` en verde
- [x] 6.7 `pytest` en verde (incluida la suite de caracterización, sin tocarla)

## Phase 7: Cierre

- [x] 7.1 Commit con mensaje descriptivo que mencione el arreglo del desfase
      imagen/voz y la migración v1 → v2 — **pendiente a propósito**: el autor
      pidió quedarse con los cambios en el working tree y commitear él mismo
- [x] 7.2 Marcar este checklist como completo
