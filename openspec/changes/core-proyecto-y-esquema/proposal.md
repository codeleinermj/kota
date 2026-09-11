# Proposal: Núcleo de proyecto y esquema versionado

> Documento único: propuesta + especificación + decisiones de arquitectura.
> Este change define el **modelo de datos que hereda todo lo que sigue** (guion,
> escenas, voz, plan de render, API HTTP), así que las decisiones de acá se
> documentan con su rationale, no solo con su resultado.

## Intent

Kota necesita poder **crear, guardar, cargar y listar proyectos** antes de que
exista cualquier lógica de dominio. El boceto (`videofacil/motor/proyecto.py`)
ya resolvía esto con "una carpeta por video + `proyecto.json`", y ese modelo
es correcto: transparente, sin base de datos, inspeccionable a mano. Lo que el
boceto no resolvía son cuatro cosas que, si no se arreglan **ahora**, se
arrastran a cada change posterior:

1. `RAIZ = Path(__file__).resolve().parent.parent` — los datos del usuario
   vivían al lado del código. Un reinstalar/mover el repo se lleva los
   proyectos; un PyInstaller los mete en una carpeta de solo lectura.
2. `proyecto.json` sin `schema_version` ni migración — agregar un campo rompía
   proyectos viejos en silencio, con un `KeyError` a mitad de un render.
3. Sin modelo: `datos` era un `dict` crudo y cada módulo asumía su propia
   forma (`datos["escenas"]`, `datos.get("ajustes", {})`).
4. La API key de ElevenLabs en un `config.json` al lado de `app.py` — un
   secreto a un `git add .` de distancia de la historia pública.

## Scope

### In Scope
- `kota.core.rutas`: raíz de datos **configurable** (`KOTA_DATOS`) con default
  por sistema operativo, carpeta de proyectos y ruta del archivo de secretos.
- `kota.core.archivos`: escritura atómica de JSON (`.tmp` + `os.replace`) y
  lectura de JSON con errores tipados.
- `kota.core.esquema`: modelo Pydantic `Proyecto` v1, validación del id y el
  mecanismo de **migración registrada por versión** (`migrar`).
- `kota.core.proyecto`: `crear` / `cargar` / `guardar` / `listar` /
  `carpeta_de_proyecto`, con **backup previo a migrar**.
- Pydantic como primera dependencia de runtime de Kota.
- Tests de todo lo anterior, sin tocar nunca la raíz real del usuario.

### Out of Scope
- `guion`, `escenas`, `imagenes`, `ajustes`, `videos` en el esquema — llegan en
  `core-guion-y-escenas` y siguientes, **como schema v2** usando el mecanismo
  que este change construye. v1 es el esqueleto, a propósito.
- Leer o escribir secretos de verdad (solo se define **dónde** viven);
  el proveedor Azure llega en `voz-azure-f0`.
- Flask, imageio-ffmpeg, cualquier otra dep de runtime.
- Tocar `tests/caracterizacion_boceto/` — esos tests congelan el boceto y
  quedan como están; los tests de Kota son propios.

## Capabilities

### New Capabilities
- `core-almacenamiento`: dónde viven los datos del usuario, cómo se escriben
  sin corromperse y cómo evoluciona su forma entre versiones de Kota.

### Modified Capabilities
- None.

---

## Decisiones de arquitectura

### D1 — Raíz de datos: `KOTA_DATOS` + carpeta de datos del SO

| | |
|---|---|
| **Decisión** | `raiz_de_datos()` devuelve `$KOTA_DATOS` si está seteada y no vacía; si no, la carpeta de datos de usuario del SO: Windows `%LOCALAPPDATA%\Kota`, macOS `~/Library/Application Support/Kota`, resto (Linux/CI) `$XDG_DATA_HOME/kota` o `~/.local/share/kota`. |
| **Por qué** | Los datos del usuario nunca pueden depender de dónde está instalado el código (error #1 del boceto). Una variable de entorno cubre los tres casos que importan: tests (`tmp_path`), usuario que quiere los proyectos en otro disco (la carpeta pesa GB de media), y CI. |
| **Por qué `%LOCALAPPDATA%` y no `%APPDATA%`** | `PLAN.md` decía `%APPDATA%`, pero ese es el perfil *roaming*: en una máquina de dominio, Windows intentaría sincronizar gigabytes de imágenes y MP4 contra el servidor. `%LOCALAPPDATA%` es local a la máquina, que es exactamente lo que son los renders. El archivo de secretos vive en la misma raíz por simplicidad (una sola carpeta que el usuario puede respaldar o borrar). |
| **Sin cachear en import** | La raíz se resuelve **en cada llamada**, no en una constante de módulo. Una constante a nivel módulo es lo que hacía imposible testear el boceto sin tocar la carpeta real: con resolución por llamada, `monkeypatch.setenv("KOTA_DATOS", tmp_path)` alcanza y no hace falta recargar módulos. |
| **Gotcha** | `KOTA_DATOS=""` (o solo espacios) se trata como **no seteada**, no como "la raíz es el directorio actual" — un `set KOTA_DATOS=` en un `.bat` no debe escribir proyectos en `C:\`. Se aplica `expanduser()` para aceptar `~/kota`. |

### D2 — Sin `platformdirs`: ~15 líneas propias

| | |
|---|---|
| **Decisión** | Resolver la carpeta por SO con `sys.platform` + `os.environ`, sin agregar `platformdirs`. |
| **Trade-off** | `platformdirs` es el estándar de facto, puro Python, sin deps transitivas, y cubre casos raros (Windows con `%LOCALAPPDATA%` ausente, XDG completo, macOS sandbox). A cambio: una dep más en un proyecto que apunta a `uv sync` rápido y a PyInstaller, para resolver tres `if` de los que solo usaríamos **una** función de las ~20 que expone. Kota necesita *un* directorio de datos, no el set completo (config/cache/state/log) por plataforma. |
| **Cuándo revisarlo** | Si aparece la necesidad de un directorio de **caché** separado (probable en `core-voz-enchufable`, caché de TTS por bloque) o de **config**, la balanza se da vuelta: ahí `platformdirs` pasa a valer la pena y se reemplaza la función interna sin cambiar la API pública (`raiz_de_datos()` sigue siendo el único punto de entrada). |

### D3 — Pydantic para el modelo (primera dependencia de runtime)

| | |
|---|---|
| **Decisión** | `Proyecto` es un `pydantic.BaseModel`. Se agrega `pydantic>=2.12,<3` a `dependencies`. |
| **Por qué (una línea)** | Valida y serializa en el mismo lugar donde se define la forma, y el esquema del JSON en disco pasa a ser el **mismo** objeto que va a validar los request de la API HTTP en Fase 2 (`api-http-y-validacion` ya lo tenía planeado en `PLAN.md` §3): una definición, no dos que se desincronizan. |
| **Alternativa descartada** | `dataclass` + validación a mano: gratis en deps, pero obliga a escribir a mano `__init__` validante, serialización JSON de `datetime`, y coerción de tipos al leer un JSON editado a mano — y después a duplicarlo todo en los modelos de request de Flask. |
| **Por qué `>=2.12`** | CI corre Python **3.14** y 2.12 es la primera serie con wheels para cp314. Tope `<3` por la misma política que ruff/pytest: ninguna mayor nueva entra sin revisión. |
| **`extra="forbid"`** | Un campo desconocido es un error, no algo a ignorar en silencio. Es seguro justamente porque existe el guard de versión futura (D5): un JSON de una Kota más nueva se rechaza por `schema_version`, con un mensaje útil, antes de que Pydantic se queje de un campo que no conoce. |

### D4 — Esquema v1: el esqueleto mínimo

```json
{
  "schema_version": 1,
  "id": "a1b2c3d4",
  "nombre": "Mi video",
  "creado": "2026-09-10T19:42:07.512000Z"
}
```

| Campo | Tipo | Nota |
|---|---|---|
| `schema_version` | `int` ≥ 1 | **Primero en el archivo**, siempre. Es lo único que se lee antes de validar el resto. |
| `id` | `str` | `[0-9a-f]{8}`, ver D6. |
| `nombre` | `str` | No vacío después de `strip()`. Es el único texto libre del usuario en v1. |
| `creado` | `datetime` UTC | ISO 8601, **no** el `time.time()` float del boceto: el JSON se lee a mano (es la decisión "transparente y sin base de datos" de `PLAN.md`), y `1757533327.512` no le dice nada a nadie. Ordena lexicográficamente igual que cronológicamente. |

Extensibilidad: agregar `guion`/`escenas` en el próximo change es subir
`SCHEMA_VERSION` a 2 y registrar `1 → 2`. No hay nada que rediseñar acá porque
v1 no asume que es la forma final — asume que hay migración.

### D5 — Migración: registro por versión de origen + backup que no se borra

- `migrar(datos)` lee `datos["schema_version"]` y aplica **en cadena** las
  funciones registradas (`1 → 2`, `2 → 3`, …) hasta `SCHEMA_VERSION`.
- Se registran con `@registrar_migracion(desde=N)`. Cada una recibe y devuelve
  un `dict` crudo, **nunca** un modelo: el modelo es siempre la versión actual,
  así que una migración no puede expresarse en términos de él sin romperse la
  próxima vez que el modelo cambie. Ese es el error clásico de migraciones
  tipadas y la razón de que acá se trabaje con `dict`.
- Versión **futura** (`> SCHEMA_VERSION`) → `ErrorDeUsuario`
  (`proyecto_de_version_futura`): es accionable, "actualizá Kota".
- Versión vieja **sin migración registrada** → `ErrorDeSistema`
  (`migracion_faltante`): es un hueco del código, el usuario no puede hacer nada.
- Una migración que no sube la versión → `ErrorDeSistema`
  (`migracion_sin_avance`), en vez de un bucle infinito.
- **Antes** de escribir el JSON migrado se copia el original a
  `proyecto.v{n}.bak`. Nunca se borra y **nunca se sobreescribe**: si ya existe
  un `.bak` de esa versión, el que vale es el primero (el original de verdad) y
  se loguea un warning. La migración se aplica en memoria y solo después se
  escribe, así que un fallo a mitad de camino deja el `proyecto.json` intacto.
- `migrar()` acepta `migraciones=` y `version_objetivo=` inyectables: así el
  test de v0→v1 prueba el mecanismo **real** con un registro ficticio, sin
  mutar el registro global del proceso ni inventar un proyecto v0 que no existe.

### D6 — Id de proyecto: `[0-9a-f]{8}` sigue siendo la barrera

Se porta el patrón del boceto (`uuid4().hex[:8]`, validado con
`re.fullmatch(r"[0-9a-f]{8}")`). No es solo un formato: es **la** defensa
contra path traversal, porque un id que no matchea nunca llega a concatenarse
en un `Path` (ver `tests/caracterizacion_boceto/test_proyecto.py`, que congela
ese comportamiento en el boceto). En Kota la validación vive en el modelo y en
`carpeta_de_proyecto()`, y levanta `ErrorDeUsuario`
(`id_de_proyecto_invalido`) en vez de `ValueError` pelado. Se acepta/rechaza
exactamente lo mismo que el boceto — con tests propios de Kota, no prestados.

Colisiones: 8 hex = 4.300 millones; con cientos de proyectos locales el riesgo
es despreciable, pero `crear()` igual reintenta si la carpeta ya existe
(`mkdir(exist_ok=False)`), porque "despreciable" no es "imposible".

### D7 — Escritura atómica (patrón portado del boceto, mejorado)

`escribir_json_atomico` escribe a un temporal **en la misma carpeta** (tiene que
ser el mismo volumen para que el reemplazo sea atómico) y hace `os.replace`.
Mejoras sobre el boceto: `flush()` + `os.fsync()` antes del reemplazo (si no, un
corte de luz puede dejar un archivo de tamaño correcto y contenido vacío), temporal
oculto `.proyecto.json.tmp` con limpieza en `finally`, y `OSError` → `ErrorDeSistema`
(`escritura_fallida`) en vez de propagarse crudo. `os.replace` y no
`Path.replace` para dejar explícito que la atomicidad la da el SO.

### D8 — Secretos fuera del repo, por construcción

`archivo_de_secretos()` → `{raiz_de_datos()}/secretos.json`. Siempre dentro de
la raíz de datos, que por default está en `%LOCALAPPDATA%` — es decir **fuera
del árbol del repositorio**, con lo cual ningún `git add .` puede alcanzarlo
(error #4 del boceto). El `.gitignore` ya cubre `secrets.json`/`*.key`/`.env`
como segunda red, pero la defensa real es que el archivo no vive en el repo.
Este change solo define la ruta; no lee ni escribe secretos todavía.

---

## Especificación

### Requisito 1 — Raíz de datos configurable
El sistema **MUST** resolver la raíz de datos en cada llamada, sin cachearla en
import.

- **Given** `KOTA_DATOS=D:\kota-datos`, **when** se pide la raíz, **then**
  devuelve `D:\kota-datos`.
- **Given** `KOTA_DATOS` no seteada, **when** se pide la raíz, **then** devuelve
  la carpeta de datos de usuario del SO (`%LOCALAPPDATA%\Kota` en Windows,
  `~/.local/share/kota` en Linux sin `XDG_DATA_HOME`).
- **Given** `KOTA_DATOS=""`, **when** se pide la raíz, **then** se ignora la
  variable y se usa el default del SO.
- La raíz **MUST NOT** derivarse de `__file__` ni de ninguna ruta del código.

### Requisito 2 — Escritura atómica
- **Given** un `proyecto.json` válido existente, **when** una escritura falla a
  mitad, **then** el archivo original **MUST** quedar intacto y **MUST NOT**
  quedar ningún `.tmp` en la carpeta.
- **When** el disco rechaza la escritura, **then** el sistema **MUST** levantar
  `ErrorDeSistema` con `codigo="escritura_fallida"`.

### Requisito 3 — Esquema versionado y migración
- **Given** un JSON con `schema_version` igual a la actual, **when** se carga,
  **then** se valida y devuelve sin migrar ni crear backup.
- **Given** un JSON con una `schema_version` vieja, **when** se carga, **then**
  el sistema **MUST** crear `proyecto.v{n}.bak` antes de escribir el migrado, y
  **MUST NOT** borrarlo nunca.
- **Given** un `.bak` ya existente para esa versión, **when** se migra, **then**
  **MUST NOT** sobreescribirlo.
- **Given** un JSON con `schema_version` mayor a la actual, **when** se carga,
  **then** **MUST** levantar `ErrorDeUsuario`
  (`proyecto_de_version_futura`).
- **Given** una versión vieja sin migración registrada, **when** se carga,
  **then** **MUST** levantar `ErrorDeSistema` (`migracion_faltante`).

### Requisito 4 — Validación del id
- **When** el id matchea `[0-9a-f]{8}`, **then** se acepta.
- **When** no matchea (`../etc`, 7 u 9 caracteres, mayúsculas, no-hex, vacío,
  `None`), **then** **MUST** levantar `ErrorDeUsuario`
  (`id_de_proyecto_invalido`) y **MUST NOT** construirse ninguna ruta.

### Requisito 5 — Crear / cargar / listar
- **When** se crea un proyecto, **then** se genera un id nuevo, se crea la
  carpeta con sus subcarpetas y se escribe el `proyecto.json` inicial con la
  `schema_version` actual.
- **When** se carga un id inexistente, **then** **MUST** levantar
  `ErrorDeUsuario` (`proyecto_inexistente`).
- **When** se lista la raíz, **then** devuelve los proyectos válidos ordenados
  por `creado` descendente, y **MUST** omitir (logueando un warning) las
  carpetas con JSON corrupto o nombre de id inválido, sin fallar la operación.
- **Given** una raíz inexistente, **when** se lista, **then** devuelve lista
  vacía (no error).

---

## Affected Areas

| Área | Impacto | Descripción |
|---|---|---|
| `src/kota/core/rutas.py` | New | Raíz de datos, carpeta de proyectos, ruta de secretos |
| `src/kota/core/archivos.py` | New | JSON atómico + lectura con errores tipados |
| `src/kota/core/esquema.py` | New | Modelo `Proyecto` v1, validación de id, `migrar()` |
| `src/kota/core/proyecto.py` | New | `crear` / `cargar` / `guardar` / `listar` |
| `pyproject.toml` | Modified | `dependencies = ["pydantic>=2.12,<3"]` |
| `tests/test_rutas.py`, `test_archivos.py`, `test_esquema.py`, `test_proyecto.py` | New | Cobertura de los 5 requisitos |
| `tests/caracterizacion_boceto/` | Untouched | Congela el boceto; referencia, no dependencia |

## Risks

| Riesgo | Prob. | Mitigación |
|---|---|---|
| Un test toca la carpeta real del usuario | Med | Ningún test llama a `raiz_de_datos()` sin `monkeypatch.setenv("KOTA_DATOS", tmp_path)`; un test verifica explícitamente el default **sin** crear nada |
| Pydantic sin wheel en 3.14 (CI) | Low | `>=2.12` (primera serie con cp314); CI en 6 combinaciones lo detecta al instante |
| v1 demasiado pobre y el próximo change lo rediseña | Low | Es deliberado: el valor está en el mecanismo de migración, no en los campos |
| `%LOCALAPPDATA%` ausente (entorno raro de Windows) | Low | Fallback a `~/AppData/Local/Kota` |

## Rollback Plan

Los cuatro módulos y sus tests son nuevos: borrarlos y revertir la línea
`dependencies` de `pyproject.toml` deja el repo en el estado de `ci-minima`.
Un `git revert` del commit alcanza. No hay datos de usuario migrados todavía
(v1 es la primera versión), así que no hay nada que deshacer en disco.

## Dependencies

`logging-y-errores-tipados` (ya hecho: `KotaError`/`ErrorDeUsuario`/
`ErrorDeSistema` + `obtener_logger`). Habilita `core-guion-y-escenas`, que va a
ser la primera migración real (v1 → v2).

## Success Criteria

- [ ] `KOTA_DATOS` respetada; default por SO; nunca derivada de `__file__`
- [ ] Escritura atómica con `os.replace` + `fsync`, sin `.tmp` huérfanos
- [ ] `Proyecto` v1 Pydantic con `schema_version`, `id`, `nombre`, `creado`
- [ ] `migrar()` existe y hay un test de v0→v1 ficticia que lo ejercita
- [ ] Backup `proyecto.v{n}.bak` antes de migrar, nunca borrado ni sobreescrito
- [ ] Id validado con `[0-9a-f]{8}` → `ErrorDeUsuario`, con tests propios
- [ ] `crear` / `cargar` / `listar` funcionando, sin tocar la raíz real en tests
- [ ] `ruff check .`, `ruff format --check .`, `pytest` en verde
- [ ] Secretos: ruta dentro de la raíz de datos, fuera del repo
