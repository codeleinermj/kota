# Kota — Plan de arquitectura, diseño y desarrollo (v4)

## Contexto

Existe un **boceto funcional** en `~/videofacil` (2.511 líneas, Python + Flask + JS vanilla + FFmpeg) que convierte guion + imágenes en un MP4 largo. Funciona de punta a punta; no tiene git, tests ni logging.

**Decisión tomada:** el proyecto real se llama **Kota** y nace en `~/Desktop/kota`. El boceto queda intacto como referencia de solo lectura y como herramienta para seguir haciendo videos mientras se construye Kota. Greenfield en **estructura**, no en lógica: el conocimiento de dominio del boceto (división de guion, cuadros exactos, supersampling 2×) se porta módulo por módulo con tests.

**Objetivo:** que la edición de un video doodle de 10 min, a partir del guion y las imágenes, sea **lo más automática y rápida posible**. Primero el estilo doodle; después, estilos parecidos.

## Flujo de trabajo del usuario

```
FUERA DE KOTA (por ahora)          KOTA
─────────────────────────          ─────────────────────────────────────────────
GPT  → guion ─────────────────────► 1. Pegar guion → escenas + cuántas imágenes
                                       + pedido de prompts doodle NUMERADOS
Google Flow ◄── prompts ────────────┘
Google Flow → imágenes ───────────► 2. Soltar imágenes → orden + reparto por escena
                                    3. Elegir estilo (doodle) → vista previa 30 s
                                    4. Auto-edición completa → MP4 + .srt
```

Kota no genera el guion ni las imágenes: **edita**. Su trabajo es (a) ser el puente GPT → Flow para que la cantidad y el orden de las imágenes coincidan con las escenas, y (b) convertir guion + imágenes en un video doodle terminado sin tocar nada a mano.

## Sincronía voz ↔ guion ↔ imágenes (requisito primordial)

**Cómo funciona (verificado en el boceto):** la voz se genera **escena por escena** (`render.py:44-45`). Cada escena dura exactamente lo que dura su audio más una pausa de 0,2 s (`render.py:164-184`), y su imagen ocupa esa ventana justa, con cuadros redondeados sin acumular desfase. Así, la imagen N aparece mientras se narra la frase N. **La narración es el reloj maestro**: el video se adapta al audio, nunca al revés.

**Dónde se rompe con el flujo real (bug verificado):** si la cantidad de imágenes no coincide con la de escenas, `repartir_imagenes` (`escenas.py:119-131`) reparte **proporcionalmente**. Con 200 escenas y 199 imágenes (una que Flow no generó o que no se descargó), la escena *i* recibe la imagen `i·199//200`, que para toda *i* ≥ 1 es la anterior a la que le corresponde. Si falta la imagen 150, **las escenas 2 a 150 muestran la imagen de la escena anterior**: tres cuartos del video atrasados una imagen (3–5 s) respecto de la voz. El error no se queda en la escena que falta: se desparrama por todo el video.

**Cómo lo resuelve Kota:**
1. **Correspondencia 1:1 por número:** escena 047 ↔ imagen 047. Si falta una, Kota avisa "falta la imagen 047" y solo esa escena queda afectada (mantiene la imagen anterior o muestra un aviso); el resto sigue exacto. El reparto proporcional queda solo como opción explícita ("tengo menos imágenes a propósito").
2. **División congelada:** al generar el pedido de prompts, la división en escenas se fija. Corregir el texto de una escena no cambia la cantidad; si se vuelve a dividir, Kota avisa que el pedido anterior deja de coincidir.
3. **Test automático de sincronía** sobre el plan de render (función pura): la imagen N empieza en el cuadro donde empieza la frase N (±1 cuadro). Las transiciones se hornean en la toma entrante y nunca corren el audio.
4. **Pendiente de verificar en la Fase 0:** cómo nombra Google Flow los archivos descargados y si genera varias variantes por prompt. De eso depende que el número llegue solo al nombre del archivo o que haga falta una grilla para emparejar imágenes y escenas.

**Contra del diseño "voz por escena" (a comprobar escuchando):** el boceto parte las oraciones largas en trozos de 2–4 s (`escenas.py:47-76`) y sintetiza cada trozo por separado. Cada llamada al TTS le da al trozo entonación de final de oración, así que una oración partida en tres puede sonar como tres frases cortadas. **Mejor diseño si se confirma:** sintetizar por oración o párrafo completo (entonación natural) y cortar las escenas con los tiempos por palabra, que Azure y edge-tts dan de forma nativa. La sincronía sigue exacta porque el corte cae en la palabra justa. Para proveedores sin tiempos por palabra (Piper), se vuelve a la síntesis por escena.

---

## 1. Hechos verificados que condicionan el plan

1. **La sincronía imagen↔frase usa la duración del WAV, no los tiempos por palabra** (`render.py:48,176`). Las palabras solo se usan para los subtítulos (`render.py:65`). Cualquier TTS que devuelva un WAV sirve; el alineador (Whisper) es opcional.
2. **El FFmpeg empaquetado trae** `libass`, `fontconfig`, `libfreetype`, `libharfbuzz`, `loudnorm`, `sidechaincompress`, `displace`, `zoompan` y los encoders `nvenc`/`amf`/`qsv`. Comprobado corriendo el binario. Subtítulos ASS, audio normalizado y "boil" de línea usan filtros que ya existen.
3. **Ese binario es GPL-3.0.** No se empaqueta en el instalador; se descarga en la primera corrida.
4. **El cuello del render es el paralelismo:** 4 workers en una máquina de 16 hilos (`render.py:99`), con `zoompan` que corre en un solo hilo por proceso.
5. **Piper ya no es MIT** (el mantenido es GPL-3.0). Si se usa, se usa como ejecutable externo.

---

## 2. Qué significa "doodle" en Kota

Sale de tus referencias (#1, #3), no de suposiciones: fondo plano, tinta negra fina a mano, rótulos manuscritos en mayúsculas, rojo como color de alerta, una imagen nueva cada 3–5 s (150–250 por video) y **escenas progresivas** (misma base, se suman elementos).

Las imágenes de Flow son **raster planas** (PNG/JPG sin capas). Eso define qué se puede animar y qué no:

| Efecto | Cómo se hace | Costo | Certeza |
|---|---|---|---|
| **Entrada "pop" con rebote** | escala 0,92 → 1,03 → 1,0 en ~8 cuadros | bajo | alta |
| **Movimiento "a dos" (12 fps)** | el zoom/paneo avanza cada 2–3 cuadros en vez de cada uno: se ve hecho a mano | bajo | alta |
| **Sacudida en énfasis** | desplazamiento chico de 4–6 cuadros en `!`, cifras o palabras clave del guion | bajo | alta |
| **Textura de papel + viñeta suave** | overlay con mezcla | bajo | alta |
| **Subtítulos manuscritos** | ASS con fuente manuscrita OFL, palabra clave en rojo | bajo (con ASS) | alta |
| **Efectos de sonido** | pop en cada entrada, whoosh en transiciones, lápiz en revelados; biblioteca CC0 incluida, mezclada con ducking | medio | alta; mucho valor percibido |
| **Transiciones doodle** | barrido de garabato, flash corto, papel | medio | alta, **pero con impacto de arquitectura** (ver abajo) |
| **Boil de línea** | `displace` con mapas de ruido que cambian cada 3 cuadros | medio | **incierta → spike** |
| **Escenas progresivas** | si la imagen N+1 comparte base con la N, no hay corte: el encuadre sigue y **solo aparece lo nuevo** (máscara por diferencia de píxeles + pop o barrido) | medio-alto | **incierta → spike**. Es el efecto más característico y el más diferenciador. |
| **Trazo que se dibuja** | máscara progresiva siguiendo la tinta (detección de bordes) o barrido con lápiz | alto | **baja → spike, puede descartarse** |

### Dos decisiones de arquitectura que salen de acá

**A. Los estilos de edición son datos, no código.** Un estilo es un **preset declarativo** (un archivo) que dice qué entrada, movimiento, cadencia, boil, transición, subtítulos, sonidos y textura usar, con cuánta variación. El motor es un intérprete de presets. Así, "probar otros estilos parecidos" significa copiar y ajustar un archivo, no programar. Cada render usa una **semilla fija**: el mismo proyecto da siempre el mismo video (la vista previa coincide con el final y el render se puede reanudar).

**B. Las transiciones rompen el "concat sin recomprimir".** El boceto une las tomas con `concat -c copy`: rápido, pero no permite que dos tomas se superpongan. La solución que conserva la velocidad es **hornear la transición en la toma entrante**: esa toma recibe también la imagen anterior y renderiza la transición en sus primeros cuadros. El concat sigue sin recomprimir. Esto se decide en el diseño de `core-plan-de-render`, antes de escribir el ejecutor.

**Automatización:** el preset incluye **reglas** que eligen los efectos a partir del guion y las imágenes: `!` o cifras → sacudida; imagen que comparte base con la anterior → revelado progresivo; cambio de bloque o capítulo → transición. Eso es lo que hace que Kota "adapte todo el video" sin que elijas escena por escena.

---

## 2b. Las 5 referencias y cómo las usa Kota

La biblioteca está en `~/referencias-estilos-video/` (índice `estilos.md` + 5 fichas) y también en la memoria. El boceto ya trae sus prompts de imagen en `motor/estilos.py`, más un sexto estilo "stickman doodle sobre blanco" (el de un reel de referencia) y uno libre.

Cada referencia tiene **dos mitades**, y Kota necesita las dos:
- **Estilo de imagen** → lo genera Flow. Kota lo cubre con el **pedido de prompts** (ya existe).
- **Estilo de edición** → lo hace Kota. Hoy **no existe**: el boceto aplica la misma edición a los 6 estilos. Cada referencia se convierte en un **preset de edición**.

| Ref. | Estilo de imagen | Qué tiene que hacer la edición | Ritmo | Viabilidad |
|---|---|---|---|---|
| — | Stickman doodle sobre blanco | pop, cadencia a dos, sacudida, subtítulos manuscritos, sonidos | ~3 s | **Alta — primer preset** |
| #1 | Doodle amarillo con mascota | escenas progresivas (misma base, se suman elementos), separador de capítulo con ícono circular | 3–5 s | **Alta — segundo preset** (las progresivas dependen del spike) |
| #3 | Stickman sobre fondo pintado | paneo lento sobre fondos detallados, casi sin texto, placas infográficas | 4–8 s | Alta |
| #2 | Figuras blancas minimalistas | **subtítulos palabra por palabra** con la clave en verde, tarjetas "Paso 2", viñeta B/N en flashbacks, brillo naranja en el momento clave | 4–5 s | Alta (necesita karaoke) |
| #5 | Cartoon cabezón sobre fotos reales | placas de capítulo estilo póster, cifras en rojo, capítulos con timestamps | ~5 s | Media |
| #4 | Webcómic animado a 24 fps | animación real con línea temblorosa; con imágenes fijas solo se aproxima como "animatic" | — | **Baja**: la más cara y la menos alcanzable con imágenes fijas |

**Qué sale de los patrones comunes para la edición:**
- Las 5 duran 10–20 min con 150–250 imágenes → la velocidad del render es un requisito, no un lujo.
- El **rojo** es el color de alarma en 4 de 5 → en el preset doodle, la palabra clave de los subtítulos va en rojo por defecto.
- **Capítulos** en #1 (14 bloques) y #5 (4 capítulos con timestamps) → Kota usa los títulos `#` del guion como marcas de capítulo (hoy el boceto los borra): transición o placa de capítulo en el video + **timestamps listos para pegar en la descripción de YouTube**.
- **Ritmo por estilo:** cada preset define su ritmo por defecto para dividir el guion.
- **Doblaje en 4 de 5** → como la voz va por escena, a futuro se puede sacar el mismo video en otro idioma cambiando solo el guion traducido y la voz, reutilizando las imágenes. Idea para después de la Fase 5.

## 3. Veredictos de stack

| Tema | Decisión | Por qué |
|---|---|---|
| Python | Desarrollo en **3.13**; `requires-python=">=3.12"`; CI 3.12/3.13/3.14 × Windows/Ubuntu | En greenfield elegir bien no cuesta nada. 3.13 tiene wheels de todo (`onnxruntime` todavía no tiene cp314 estable). |
| Web | **Flask + Pydantic + SSE**; no FastAPI | App local de un usuario con trabajo CPU-bound en subprocesos: el modelo de hilos de Flask calza exacto. Pydantic valida igual. SSE en Flask son ~25 líneas. |
| Subtítulos | **ASS/libass** como backend principal | libass ya viene. Elimina el overlay por grupo de subtítulos del boceto (costo casi cuadrático), las rutas de fuentes de Windows y los cientos de PNG temporales. Habilita fuentes manuscritas y karaoke. |
| Estilos | **Presets declarativos + intérprete** | Ver 2.A. |
| Audio | `loudnorm` (-16 LUFS) + ducking con `sidechaincompress` desde el día 1 | Dos líneas de filtro; sin esto los videos suenan más bajo que el resto de YouTube. |
| Rendimiento | Medir → subir paralelismo → recién ahí GPU (opcional, nunca por defecto). **No** bajar el supersampling 2× | Hecho 1.4. El 2× compensa que `zoompan` redondea a píxel entero. |
| Datos | Carpeta + JSON con `schema_version`, migración y backup; sin base de datos | Transparente y sin dependencias. |
| Frontend | Módulos ES, sin build; Preact + htm cuando llegue el editor de escenas | El repo clonado funciona con Python y nada más. |
| Voz | Interfaz enchufable; **Azure F0** (tu clave) como default legal; edge-tts como opt-in de uso personal | Mismas voces, mismos tiempos por palabra, gratis hasta ~55 videos de 10 min/mes, legal. |
| Distribución | `uv` primero; PyInstaller + Inno + pywebview al final | Un día contra dos semanas. |

---

## 4. Riesgos

1. **De producto: desincronía voz↔imagen.** Es lo primordial, y hoy una sola imagen faltante atrasa tres cuartos del video (ver la sección de sincronía). **Mitigación:** correspondencia 1:1 por número y test de sincronía en la Fase 1 (`core-guion-y-escenas` y `core-plan-de-render`).
2. **Técnico: edge-tts.** Es la voz de calidad y la fuente de tiempos por palabra, y es un endpoint no autorizado que ya se rompió varias veces. **Mitigación:** `voz-azure-f0` se adelantó al final de la Fase 1.
3. **De producto: que el doodle no se vea doodle.** Con imágenes raster planas, los efectos más característicos (boil, escenas progresivas, trazo) son inciertos. **Mitigación:** son spikes con criterio de salida explícito, juzgados mirando el video al lado de un fragmento de los videos de referencia. Si un spike falla se descarta sin culpa; los efectos baratos y seguros ya dan un look doodle reconocible.
4. **De proceso: ahogarse en la reconstrucción.** **Mitigación:** el boceto sigue siendo tu herramienta diaria; la Fase 1 termina en una rebanada vertical que ya produce un MP4; cada ~3 changes de infraestructura se hace un video real.

---

## 5. Roadmap por fases

Unidad: **sesión ≈ 3 h**. Los nombres en kebab-case son los changes de SDD.

### Fase 0 — Evidencia y cimientos (~7 sesiones)

| change | objetivo | esf. |
|---|---|---|
| `grabar-fricciones-reales` | Hacer 2–3 videos reales con el boceto siguiendo **tu flujo completo** (GPT → Flow → subir). Anotar cada fricción y, además, **qué efectos doodle faltan**, con el minuto exacto de un video de referencia que lo muestre. Revisar tres cosas puntuales: (1) cómo nombra Flow los archivos descargados y si genera varias variantes por prompt; (2) si la voz suena cortada entre escenas; (3) si alguna imagen quedó desfasada de su frase. Va antes de escribir código. | 2–3 |
| `bootstrap-repo-kota` | `git init` en `Desktop\kota`, `.gitignore` antes del primer commit, `pyproject.toml`, esqueleto `src/kota/{core,estilos,providers,api,web}`, ruff, pytest, licencia MIT, `vd.md` → `docs/boceto-v0.1.md`. | 1 |
| `ci-minima` | GitHub Actions: ruff + pytest en 3.12/3.13/3.14 × Windows/Ubuntu. | 1 |
| `logging-y-errores-tipados` | Logger por módulo; `ErrorDeUsuario` / `ErrorDeSistema`; los textos de la interfaz nunca viven en el núcleo. | 1–2 |
| `arnes-de-tests` | Tests de caracterización portados del boceto: división de guion, reparto de imágenes, orden natural, agrupado de subtítulos, .srt. | 2 |

### Fase 1 — Núcleo + `kota render` (~14 sesiones)

Meta: **una carpeta con `guion.txt` + `imagenes/` → MP4**, desde la terminal o arrastrando la carpeta sobre un `.bat`. Para tu flujo, esto ya es muy automático: guardás el guion de GPT, descargás las imágenes de Flow en la carpeta y soltás.

| change | objetivo | esf. |
|---|---|---|
| `core-proyecto-y-esquema` | ✅ Hecho. Carpeta + JSON atómico (con `fsync`), `schema_version` + migración registrada por versión + backup `.bak` que nunca se sobreescribe, raíz de datos configurable vía `KOTA_DATOS` con default en `%LOCALAPPDATA%\Kota` (corregido de `%APPDATA%`: ese es el perfil *roaming* y sincronizaría GB de video contra un servidor de dominio), Pydantic como primera dependencia de runtime, secretos fuera del repo por construcción. | 2 |
| `core-guion-y-escenas` | División de guion portada, con constantes con nombre y ritmo por estilo. **Correspondencia 1:1 imagen↔escena por número con aviso de faltantes** (reemplaza el reparto proporcional). División congelada al generar el pedido. **Pedido de prompts numerados** (001…N) para GPT/Flow. Títulos `#` como capítulos + timestamps para YouTube. | 2–3 |
| `core-voz-enchufable` | Interfaz `ProveedorDeVoz` + proveedor falso para tests + edge-tts. **Síntesis por oración o párrafo, con corte de escenas por tiempos de palabra**, si la Fase 0 confirma que la voz por escena suena cortada; si no, se mantiene por escena. Caché por bloque. Reparto aproximado de palabras por sílabas para proveedores sin tiempos. | 2–3 |
| `voz-azure-f0` | Proveedor Azure con tu clave. **Mitiga el riesgo #1.** | 2 |
| `core-guion-y-escenas` | ✅ Hecho. División de guion + emparejamiento imagen↔escena 1:1 por número (reemplaza el reparto proporcional del boceto), pedido de prompts numerado, títulos `#` como capítulos. | 2–3 |
| `core-voz-enchufable` | ✅ Hecho. Interfaz `ProveedorDeVoz` agnóstica de granularidad (por escena, oración o párrafo — lo decide quien la llama, no el proveedor), proveedor falso + edge-tts real, caché por bloque, reparto por sílabas. | 2–3 |
| `voz-azure-f0` | ✅ Hecho. **Riesgo #1 mitigado.** Proveedor Azure Speech F0 vía SDK (la REST de síntesis no da tiempos por palabra; el evento `SpeechSynthesisWordBoundary` del SDK sí), duración real medida por el SDK. | 2 |
| `core-plan-de-render` | ✅ Hecho. Funciones puras que producen el plan de tomas y subtítulos, con semilla (sin usar todavía) y campo para transición horneada (decisiones 2.A y 2.B), redondeo sin desfase acumulado. | 2 |
| `core-ejecutor-ffmpeg` | ✅ Hecho. Ejecuta el plan con FFmpeg real: `subprocess.run(timeout=...)`, log del comando, limpieza garantizada, subtítulos ASS (uno por toma), `loudnorm` + `sidechaincompress` (con piso de ruido para evitar NaN en silencio digital puro), concat sin recomprimir. | 3 |
| `cli-kota` | ✅ Hecho. **`kota render <carpeta>` funciona de punta a punta**, confirmado con una corrida real. `kota pedido <guion>`, `Crear video.bat`. Encontró y arregló un bug real: el demuxer de imagen de FFmpeg asume 25 fps, desincronizaba todo a 30 fps sin `-framerate` explícito. | 1 |
| `medir-y-paralelizar` | ✅ Hecho. **Medido en esta máquina (16 hilos, imágenes 1280×720, 25 tomas): secuencial 12,99 s de fase de render → 5,47 s con `max_workers=8` y `hilos_de_encoder=2` (2,4×).** La hipótesis de 2–3× se confirmó, pero con matiz: el techo aparece rápido (de 4 a 16 workers casi no mejora, y sin acotar `-threads` por proceso el promedio por toma empeora por sobresuscripción de CPU). `max_workers`/`hilos_de_encoder` quedan expuestos como parámetros sin default mágico — se eligen midiendo, no por fórmula. | 1 |

### Fase 2 — Interfaz web (~12 sesiones)

| change | objetivo | esf. |
|---|---|---|
| `api-http-y-validacion` | ✅ Hecho. Flask fino sobre `kota.core` (usa el sistema de proyectos global, no el modo carpeta-local del CLI), Pydantic, `MAX_CONTENT_LENGTH`, validación de imágenes por contenido real (Pillow, no extensión), errores tipados → HTTP sin filtrar detalles internos. | 3 |
| `trabajos-y-progreso` | ✅ Hecho. Estado de trabajo con snapshot inmutable bajo lock (arregla el `RuntimeError` real del boceto), progreso por SSE (reemplaza el polling), límite de trabajos concurrentes, purga por TTL. | 2–3 |
| `cancelacion-real` | ✅ Hecho, con un matiz documentado: la cancelación corta **entre tomas**, no mata un proceso de FFmpeg a mitad de camino (más simple y sigue siendo honesta: en segundos reales deja de consumir CPU). Matar el proceso en curso queda pendiente si hiciera falta más adelante. | 2 |
| `ui-asistente` | ✅ Hecho. Asistente de 3 pasos (Guion → Imágenes → Crear) en módulos ES sin build, progreso por `EventSource`, "Mis proyectos". Con el único preset genérico que existía en ese momento — la edición se ve simple hasta que avance la Fase 3, en la misma página. Arranca con `python -m kota.api`. | 4 |
| `arranque-con-uv` | ✅ Hecho. `Iniciar.bat` instala `uv` si falta, `uv sync`, abre el navegador y levanta el servidor. Nunca cierra la ventana sola ante un error. | 1 |
| `endurecer-bind-local` | ✅ Hecho. Verificación de `Origin`/`Referer` en mutaciones (rechaza si apunta a otro origen; permite si el header falta) en vez de token de sesión — cierra el mismo vector con menos superficie. Bind confirmado exclusivo a `127.0.0.1`. | 1 |

**Hito:** ✅ desde acá se puede probar todo en `localhost`, como con VideoFácil — arrastrando la carpeta ya alcanzaba en la Fase 1, pero desde acá hay navegador. 467 tests, todo verde.

### Fase 3 — Estilo doodle (~18 sesiones) · el diferencial

Se construye **con la interfaz ya puesta**: cada efecto que se suma se prueba de inmediato en `localhost`, sin pasar por la terminal.

| change | objetivo | esf. |
|---|---|---|
| `estilos-como-presets` | ✅ Hecho. Formato del preset (Pydantic en código, no YAML) + intérprete + los dos presets doodle: `stickman-doodle` y `doodle-amarillo` (#1). | 3 |
| `conectar-presets` *(no estaba en el plan original, agregado en la sesión)* | ✅ Hecho. `Proyecto.preset_id` (esquema v3) + rutas para elegir preset + selector en el asistente web — sin esto, los efectos de abajo quedaban invisibles para cualquiera que no fuera un test. | 2 |
| `doodle-movimiento` | ✅ Hecho. Pop con rebote, cadencia a dos (`floor(on/2)`), sacudida en énfasis (`!`/cifras), determinística por semilla. Verificado mirando frames reales extraídos del render. | 2 |
| `doodle-textura-y-subtitulos` | ✅ Hecho. Fuente manuscrita real vendorizada (Patrick Hand, OFL 1.1, `assets/fuentes/`), palabra clave en rojo, textura de papel (`noise`+`vignette`). Encontró un bug real solo visible al mirar el resultado: sin `fontsdir=` en el filtro `ass=`, libass caía en silencio a Arial. | 2 |
| `doodle-sonidos` | ✅ Hecho, con una decisión propia: **sonidos sintetizados con FFmpeg, no una biblioteca CC0 descargada** (URLs frágiles de verificar sin curar a mano; "qué sonido se siente bien" es gusto que el usuario debería aprobar, no algo para elegir a ciegas). Solo "pop" tiene disparador real hoy. Encontró y arregló **dos bugs reales de audio** verificando con RMS real: el `amix` final no tenía `normalize=0` (atenuaba la voz ~6dB con cualquier pista extra — afectaba también a la música, preexistente desde `core-ejecutor-ffmpeg`), y el envolvente del pop original era tan diluido que el efecto era indistinguible del ruido de medición. | 2 |
| `doodle-transiciones` | Barrido de garabato, flash y papel, horneados en la toma entrante. | 3 |
| `spike-escenas-progresivas` | Detectar imágenes que comparten base y revelar solo lo nuevo. **El efecto más doodle; spike prioritario.** | 2 |
| `spike-boil-de-linea` | `displace` + ruido; salida: se ve a mano o se descarta. | 1 |
| `spike-trazo-que-se-dibuja` | Revelado siguiendo la tinta; salida: se ve bien o se descarta. | 2 |
| `reglas-automaticas` | El preset elige los efectos solo, a partir del guion y las imágenes. | 2 |

Después de cada spike, un A/B mirando el resultado al lado de la referencia. Volver a medir la velocidad: los efectos cuestan render.

**Hito:** Kota reemplaza al boceto.

**Sobre el orden (decisión tuya, corregida en la sesión):** originalmente había puesto el doodle antes que la interfaz, para sacar el diferencial primero e iterar por terminal. Lo invertiste para tener `localhost` disponible desde antes, como con VideoFácil — el costo es que al entrar a la Fase 2 la edición todavía se ve genérica; se va viendo mejorar en la misma página durante la Fase 3.

**Pausa: plan de pulido (interludio, no estaba en el plan original)**

Después del primer video de prueba real (guion en GPT + imágenes en Flow + Kota), pediste evaluar y resolver 4 cosas antes de seguir con los spikes de arriba. Resumen:

| Punto | Estado |
|---|---|
| Pulido visual (tosco → paleta oscura + acento rosa/magenta en gradiente, de tu referencia) | ✅ Fundamentos hechos (`fundamentos-visuales`). Falta la pasada de detalle (barra de pasos visual, íconos SVG, transiciones) — pendiente de tu revisión visual primero. |
| Selector de voz, todas las voces en todos los idiomas | ✅ Hecho. `GET /api/voces` (catálogo real de edge-tts: 322 voces, 142 idiomas, cacheado 7 días), `Proyecto.voz_id` (esquema v4), `<select>` agrupado por idioma en el Paso 3. Confirmado con vos: edge-tts y Azure comparten el mismo catálogo (mismo motor de Microsoft), así que un solo selector sirve para los dos. |
| El "pitido" al cambiar de escena | ✅ Apagado (`pop_activado=False` en los 2 presets). Sin rediseño planificado — se retoma solo si lo pedís. |
| Reordenar (drag & drop) y borrar imágenes | ✅ Hecho. `GET`/`DELETE` de imágenes (resuelve también el gotcha de miniaturas al retomar un proyecto), reordenamiento por renombrado en dos fases (sin mapeo separado en el esquema), arrastrar y soltar nativo en el Paso 2. |

Dos bugs reales encontrados y arreglados en el camino (no relacionados a los 4 puntos, aparecieron probando): el `amix` final de audio sin `normalize=0` atenuaba la voz con cualquier pista extra (preexistente, afectaba también a la música), y `edge-tts` no se instalaba con `Iniciar.bat` (el primer video de cualquier usuario nuevo fallaba siempre). Ver el historial de commits para el detalle completo de cada uno.

### Fase 4 — Más estilos, más control (~20 sesiones)

Presets nuevos: `stickman-pintado` (#3), `minimal-gris` (#2, junto con `subtitulos-karaoke`), `cartoon-fotos` (#5, con placas de capítulo) y `webcomic` (#4) solo como animatic y solo si el spike de boil salió bien · `editor-de-escenas` (cambiar efecto y duración por escena) · `render-reanudable` · `voz-piper-externa` (modo offline) · `alineador-opcional` (subtítulos para audio propio) · `encoder-gpu-opcional` (solo si la medición lo justifica).

### Fase 5 — Abrir al público (~12 sesiones)

`cumplimiento-de-licencias` (primero: MIT + NOTICE + FFmpeg GPL sin empaquetar) → `documentacion-publica` (README + video tutorial) → `empaquetado-escritorio`.

---

## 6. Fuera de alcance por ahora

- **Generar el guion o las imágenes dentro de Kota.** Tu flujo con GPT y Flow ya funciona y es gratis. Integrarlos agrega costo y dependencia de terceros. Google Flow no tiene API pública; automatizarlo con extensiones es frágil y queda en zona gris con sus términos de uso. Se reevalúa cuando Kota esté completo.
- **Versión online, ffmpeg.wasm, Docker como canal para usuarios, cuatro proveedores de IA.** Motivos en la v1 del plan: otro producto, inviable, contradicción con "doble clic", mantenimiento sin diferencial.

## 7. Qué NO hacer

- No migrar a FastAPI. No poner NVENC antes de medir. No bajar el supersampling 2×. No empezar por PyInstaller. No adoptar Svelte ni React.
- No tratar los tres efectos inciertos (boil, progresivas, trazo) como features garantizadas: son spikes.
- No arrancar la Fase 1 sin cerrar la Fase 0. Cada ~3 changes de infraestructura, un video real.

---

## 8. Cómo lo ejecutamos (SDD)

Modo **interactivo**, artefactos **hybrid** (`openspec/` en el repo + engram).

1. `sdd-init` sobre `Desktop\kota` (obligatorio antes de cualquier comando SDD).
2. `grabar-fricciones-reales` lo hacés vos con el boceto; su lista alimenta los proposals.
3. `/sdd-new bootstrap-repo-kota`: proposal → specs → design → tasks, mostrando cada fase antes de seguir.
4. Después, un change por vez con `/sdd-continue`.

Cada change se planifica cuando le toca, con el código real en la mano. Este documento es el mapa, no un compromiso.

## 9. Verificación

- **Fase 0:** ruff + pytest en verde local y en las 6 combinaciones de CI; los tests de caracterización reproducen la salida del boceto; `config.json` y `proyectos/` nunca aparecen en la historia de git.
- **Fase 1:** arrastrar una carpeta real (guion de GPT + imágenes de Flow) sobre `Crear video.bat` produce el MP4 con cada imagen alineada a su frase (test automático: la imagen N empieza donde empieza la frase N, ±1 cuadro; y quitar una imagen afecta solo a su escena); el test e2e pasa en ~10 s; audio medido a ~-16 LUFS; el baseline muestra el antes y el después de subir el paralelismo.
- **Fase 2:** un video de 10+ min hecho solo con la interfaz de Kota en `localhost`; cancelar mata FFmpeg (Administrador de tareas) y no deja temporales.
- **Fase 3:** el mismo guion y las mismas imágenes con preset `doodle` vs. sin preset, probado desde `localhost`, lado a lado con un fragmento de un video de referencia; cada spike cierra con "se queda" o "se descarta"; velocidad re-medida.
- **Fase 4:** un preset nuevo creado sin tocar código Python.
- **Fase 5:** instalación desde cero en una máquina limpia siguiendo solo el README.
