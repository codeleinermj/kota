# VideoFácil — Documento del prototipo (v0.1)

> Arma videos largos automáticamente a partir de un **guion** y tus **imágenes**: pone la voz, sincroniza cada imagen con su frase, le da movimiento, agrega subtítulos, música y logo, y entrega el MP4 listo para YouTube. Sin editar a mano.

- **Estado:** prototipo funcional, probado de punta a punta.
- **Fecha:** 2026-09-10
- **Ubicación del prototipo:** `~/videofacil`
- **Tamaño:** ~2.500 líneas en 15 archivos

---

## 1. Cómo nació

1. **Investigación de canales faceless virales.** Se armó una biblioteca con 5 referencias de estilo en `~/referencias-estilos-video/`: cinco canales faceless de distintos estilos. Patrones que se repiten: videos de 10–20 min, personajes simples, rojo como color de alerta, segunda persona ("tú").
2. **El problema.** Generar imágenes es fácil, pero **armar** un video de 10–15 min con 150–250 imágenes a mano lleva horas, y el usuario no quiere editar.
3. **Herramientas evaluadas:** CapCut, Fliki, Descript, Pictory, InVideo, Crreo, Higgsfield y Picsart. Las que usan tus imágenes obligan a editar a mano; las que generan todo solas no respetan tu estilo o son caras. Por ejemplo, Higgsfield Ultra da unos 2–4 videos largos por mes por US$99–129.
4. **Referencia clave.** Varios creadores muestran pipelines parecidos: guion con IA, imágenes generadas y un editor local que arma el video. Conclusión: un editor automático propio es viable, y ese es el objetivo de este proyecto.

---

## 2. Qué hace hoy (funcionalidades)

**Asistente de 4 pasos en el navegador, en español:**

| Paso | Qué hace |
|---|---|
| 1. Guion | Pegas el guion → se divide en escenas: cada ~2/3/4/6 s o un párrafo por escena. Quita títulos `#`, `**`, "Escena 1:" y `[indicaciones]`. Muestra la cantidad de escenas, la duración estimada y cuántas imágenes necesitas. |
| 1b. Pedido de imágenes | Botón **"Copiar pedido para ChatGPT/Claude"**: arma el texto para que la IA devuelva un prompt por escena, en el estilo elegido de la biblioteca (6 estilos + uno propio). También se descarga como .txt. |
| 2. Imágenes | Arrastrar y soltar o clic. Sube de a 20 por tanda. Ordena por el número del nombre (`img (2)` antes que `img (10)`) o por orden de descarga. Convierte WEBP, AVIF, GIF, TIFF y JFIF a PNG. Avisa si faltan o sobran imágenes y las reparte solo. |
| 3. Voz y estilo | **Voz gratis** (voces neuronales de Microsoft vía edge-tts, con acentos de AR, MX, US, CO, ES…), velocidad y "Escuchar muestra". **ElevenLabs** opcional, con API key. **Audio propio** (MP3/WAV) con recorte de silencios. Subtítulos: palabra clave resaltada, clásicos, caja negra o sin subtítulos; 4 colores; mayúsculas. Formato 16:9 o 9:16. Movimiento variado, solo acercar o fijo, en 3 intensidades. Encuadre automático (fondo borroso si la imagen no encaja). Música con volumen y logo. |
| 4. Crear | Resumen y avisos de lo que falta. Editor por escena: cambiar texto, cambiar imagen o borrar la escena. **Vista previa de 30 s** y **video completo**. Barra de progreso con tiempo restante, botón para cancelar, reproductor, "Abrir carpeta", descarga del MP4 y del **.srt** para YouTube, e historial de videos. |

**Otros:** los proyectos se guardan solos y se pueden retomar ("Mis videos"), hay caché de voces (corregir una escena solo regenera esa) y se abre con doble clic en `Iniciar.bat`.

---

## 3. Pruebas realizadas y resultados

| Prueba | Resultado |
|---|---|
| Render completo 16:9 (8 escenas, voz, subtítulos, música, logo) | ✅ MP4 1920×1080, 30 fps, H.264 + AAC, 29,9 s |
| Vista previa | ✅ 1280×720, generada en 6,3 s |
| Audio propio, formato 9:16, subtítulos en caja, recorte de silencios | ✅ 1080×1920; audio de 29,9 s → 28,4 s |
| Zoom / paneo | ✅ verificado comparando fotogramas |
| Imagen cuadrada en video 16:9 | ✅ se muestra completa con fondo borroso |
| Muestra de voz | ✅ ~2 s |
| Subida de 45 imágenes (incluye WEBP y un .txt) | ✅ 3 tandas en 1,5 s; WEBP → PNG; el .txt se descarta |
| Interfaz completa en el navegador | ✅ sin errores de consola ni del servidor |

**Rendimiento medido:** ~1 s de render por imagen (tomas de ~3,6 s en 1080p) → **un video de 10 min con ~200 imágenes sale en ~4–5 min**, más ~1 min de voz.

---

## 4. Cómo instalar y ejecutar

```bat
:: Primera vez (crea .venv e instala dependencias)
Instalar.bat

:: Siempre (abre el navegador en http://127.0.0.1:8765)
Iniciar.bat
```

No cerrar la ventana negra mientras se usa: es el servidor.

**Sin los .bat:**

```bash
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
.venv\Scripts\python.exe app.py            # abre el navegador
.venv\Scripts\python.exe app.py --no-abrir # sin abrir el navegador
```

Puerto configurable con la variable de entorno `VIDEOFACIL_PUERTO` (por defecto 8765).

---

## 5. Stack y lenguajes

| Lenguaje / herramienta | Dónde | Rol |
|---|---|---|
| **Python 3.14** | `app.py`, `motor/` | Servidor, API y todo el motor |
| **JavaScript** (vanilla, sin frameworks) | `static/app.js` | Lógica de la interfaz |
| **HTML** | `templates/index.html` | Estructura |
| **CSS** | `static/style.css` | Diseño |
| **Batch (.bat)** | `Instalar.bat`, `Iniciar.bat` | Lanzadores de Windows |
| **JSON** | `proyecto.json`, `config.json` | Datos y comunicación entre el navegador y el servidor |
| **Filtros de FFmpeg** | dentro de `render.py` | Zoom, overlays y mezcla de audio |

**Dependencias** (`requirements.txt`, versiones instaladas):

| Paquete | Versión | Para qué |
|---|---|---|
| flask | 3.1.3 | Servidor web y API |
| edge-tts | 7.2.8 | Voz gratis (Microsoft) con tiempos por palabra |
| pillow | 12.3.0 | Miniaturas, subtítulos como PNG, conversión de formatos |
| imageio-ffmpeg | 0.6.0 | Trae **FFmpeg 7.1** listo para usar |

**Servicios externos:** voces de Microsoft (edge-tts, por internet) y ElevenLabs (opcional). El render es 100 % local.

---

## 6. Arquitectura

```
NAVEGADOR (index.html + style.css + app.js)
        │  HTTP + JSON (23 rutas)
        ▼
app.py (Flask) ── hilos en segundo plano + progreso por polling (cada 1 s)
        │
        ▼
motor/
  escenas.py    divide el guion y reparte las imágenes
  voz.py        edge-tts / ElevenLabs → WAV + tiempos por palabra (caché)
  subtitulos.py frases de 3 palabras → PNG transparentes + .srt
  render.py     orquesta todo y le da órdenes a FFmpeg
  proyecto.py   guarda y carga proyectos (carpeta + JSON)
  estilos.py    estilos de la biblioteca + pedido de prompts
  ffmpeg_util.py encuentra y ejecuta FFmpeg
        │
        ▼
FFmpeg (binario externo) → MP4
```

Arquitectura **cliente-servidor local**: un monolito pequeño, de un solo usuario, que solo escucha en `127.0.0.1`.

### Mapa de archivos

| Archivo | Líneas | Responsabilidad |
|---|---|---|
| `app.py` | ~450 | API Flask, subida de archivos, trabajos en hilos, progreso, cancelación |
| `motor/render.py` | ~310 | Pipeline de armado del video |
| `motor/voz.py` | ~222 | Voz por escena, en paralelo (4), con reintentos y caché |
| `motor/escenas.py` | ~160 | División del guion (oraciones, conectores) y reparto de imágenes |
| `motor/subtitulos.py` | ~116 | Agrupa palabras, elige la palabra clave, dibuja PNG y exporta .srt |
| `motor/proyecto.py` | ~104 | Crear, cargar, guardar y listar proyectos; orden de imágenes |
| `motor/estilos.py` | ~64 | Estilos y pedido para ChatGPT/Claude |
| `motor/ffmpeg_util.py` | ~57 | Ubicar y ejecutar FFmpeg, convertir audio y medir duración |
| `static/app.js` | ~640 | Interfaz: pasos, subida por tandas, ajustes, progreso |
| `templates/index.html` | ~291 | Estructura de la interfaz |
| `static/style.css` | ~131 | Estilos |

---

## 7. Pipeline de creación del video (`render.crear_video`)

```
[1] VOZ         guion → escena por escena → edge-tts → WAV + tiempo de cada palabra
[2] TIEMPOS     duración de cada escena = su audio + 0,2 s de pausa → narracion.wav
[3] TOMAS       una toma por imagen (si una escena tiene 2 imágenes, se reparten su tiempo)
                cuadros exactos con redondeo acumulado a 30 fps (sin desfase)
[4] SUBTÍTULOS  palabras → frases de hasta 3 → PNG por frase (Pillow)
[5] RENDER      FFmpeg por toma: escalar al 2x → zoompan (zoom/paneo) → overlay de subtítulos y logo
                2–4 tomas en paralelo (ThreadPoolExecutor)
[6] UNIR        concat demuxer con -c copy (sin recomprimir)
[7] MEZCLA      video + narración + música en loop (volumen, fundido final, amix normalize=0) → MP4 + .srt
```

---

## 8. API (Flask)

| Método | Ruta | Qué hace |
|---|---|---|
| GET | `/` | Interfaz |
| GET | `/api/estado` | FFmpeg disponible, voces, estilos, ElevenLabs configurado |
| POST | `/api/config` | Guarda la API key de ElevenLabs (config.json local) |
| POST | `/api/muestra-voz` | Devuelve un MP3 de muestra de la voz |
| GET / POST | `/api/proyectos` | Listar / crear proyectos |
| GET | `/api/proyecto/<pid>` | Datos del proyecto |
| POST | `/api/proyecto/<pid>/datos` | Nombre y orden de imágenes |
| POST | `/api/proyecto/<pid>/guion` | Guardar el guion (y dividirlo si `dividir: true`) |
| GET | `/api/proyecto/<pid>/pedido` | Pedido de prompts (JSON o .txt con `?descargar=1`) |
| POST / DELETE | `/api/proyecto/<pid>/imagenes` | Subir (multipart, por tandas) / borrar todas |
| POST | `/api/proyecto/<pid>/escenas` | Guardar textos editados |
| POST | `/api/proyecto/<pid>/escena/<n>/borrar` | Borrar una escena |
| POST | `/api/proyecto/<pid>/escena/<n>/imagen` | Reemplazar la imagen de una escena |
| POST | `/api/proyecto/<pid>/ajustes` | Guardar ajustes |
| POST | `/api/proyecto/<pid>/subir/<tipo>` | Subir audio propio, música o logo |
| POST | `/api/proyecto/<pid>/quitar/<tipo>` | Quitar audio, música o logo |
| GET | `/p/<pid>/<ruta>` | Servir archivos del proyecto (miniaturas, videos) |
| POST | `/api/proyecto/<pid>/abrir-carpeta` | Abrir la carpeta de salida en el Explorador |
| POST | `/api/proyecto/<pid>/crear` | Lanzar el render (`vista_previa: true/false`) |
| GET | `/api/proyecto/<pid>/progreso` | Porcentaje, mensaje, error y resultado |
| POST | `/api/proyecto/<pid>/cancelar` | Cancelar el render |

---

## 9. Modelo de datos

Cada proyecto es una carpeta (sin base de datos):

```
proyectos/<id de 8 caracteres hexadecimales>/
├── proyecto.json   guion, escenas, imágenes, ajustes, historial de videos
├── imagenes/       originales (convertidos a PNG si hacía falta)
├── miniaturas/     JPG de 420 px para la interfaz
├── voz/            caché de audios por escena (<hash>.mp3/.wav/.json)
├── audio/          audio propio
├── extras/         música y logo
├── trabajo/        temporales (tomas, subtítulos; se limpian solos)
└── salida/         videos .mp4 y .srt
```

`proyecto.json` (campos principales): `id`, `nombre`, `guion`, `division`, `escenas[{texto, imagenes[], fija}]`, `imagenes[{archivo, fecha}]`, `orden` (nombre|fecha), `audio_propio`, `ajustes{...}`, `videos[{video, srt, duracion, fecha}]`.

Ajustes por defecto (`AJUSTES_BASE` en `motor/proyecto.py`): voz_fuente=gratis, voz=es-AR-TomasNeural, velocidad=+5 %, pausa=0,2 s, subtitulos=resaltado, color=#FFD400, mayusculas=true, movimiento=variado, intensidad=normal, formato=16:9, encuadre=auto, volumen_musica=0,12, estilo_imagen=stickman_doodle.

---

## 10. Decisiones técnicas clave (y por qué)

1. **Voz por escena** en vez de un audio único → sincronía exacta imagen-frase sin IA. Otros autoeditores necesitan un editor de escenas porque parten de un audio largo.
2. **Subtítulos como PNG (Pillow)** en vez de libass/drawtext → evita los problemas de fuentes y rutas en Windows y permite colorear una sola palabra.
3. **Zoom al doble de resolución** → movimiento suave, sin temblor.
4. **Render por tomas en paralelo + concat sin recomprimir** → rápido y con la memoria controlada.
5. **Caché de voces por hash** (texto + voz + velocidad) → re-render rápido después de corregir.
6. **Local-first** → gratis, sin límites y los archivos no salen de la PC.
7. **Flask + JS vanilla** → simple de leer mientras se aprende; no necesita compilación.
8. **edge-tts** necesita `boundary="WordBoundary"` (v7) para dar tiempos por palabra, y los devuelve sin puntuación → se restaura alineando con el texto.

---

## 11. Bugs encontrados y arreglados

| Bug | Causa | Arreglo |
|---|---|---|
| Un título con `#` quedaba como escena | No se filtraban los encabezados markdown | Se ignoran las líneas que empiezan con `#` |
| "Img 3" se ordenaba antes que "img (1)" | Los espacios y paréntesis contaban en el orden | El orden natural ignora signos |
| Cortes feos ("millones de \| años") | Se partía por cantidad de palabras | Trozos parejos, cortes antes de conectores y nunca después de "de", "la", "en"… |
| El nombre del proyecto era invisible | Una regla CSS más específica le ponía fondo blanco | `.barra .nombre` |
| **No subían las imágenes** | El servidor estaba apagado y la página no avisaba | Subida por tandas de 20, mensajes claros ("abre Iniciar.bat"), aviso al arrastrar desde una web, conversión de formatos, guarda en el clic de la zona |

---

## 12. Limitaciones y riesgos conocidos

- Un solo usuario, sin cuentas; pensado solo para uso local (escucha en 127.0.0.1).
- **edge-tts:** apto para uso personal. **No usarlo en un servicio online comercial** (Microsoft no lo autoriza claramente; lo recomendado es Azure TTS). Alternativas legales: Piper (MIT) y Kokoro (Apache 2.0), ambas con español.
- Audio propio sin guion → sin subtítulos (falta Whisper).
- Render solo con CPU (no usa la placa de video).
- Sin tests automáticos, sin git, sin logging a archivo, sin i18n.
- Un GET 400 en la consola al abrir, si el proyecto guardado en localStorage fue borrado (inofensivo).

---

## 13. Comparación con MoneyPrinterTurbo (MPT)

MPT (https://github.com/harry0703/MoneyPrinterTurbo): licencia MIT, ~122K estrellas, ~2,2 MB de Python y 2,5 años de desarrollo.

| | MPT | VideoFácil |
|---|---|---|
| Entrada | Un tema → la IA escribe todo | **Tu guion y tus imágenes** |
| Fuerte en | Shorts con clips de stock (Pexels/Pixabay) o IA de video | **Videos largos ilustrados/doodle** |
| Sincronía | Clips de 5 s, a menudo al azar | **Cada imagen = su frase** |
| Interfaz | Streamlit con muchos ajustes técnicos | Asistente de 4 pasos |
| Instalación | API keys, config.toml, uv/Docker | Doble clic, gratis sin API keys |
| Extras de MPT | 25+ LLM, 9 TTS, Whisper, 8 transiciones, lotes, publicación en TikTok/IG/YT, API, CLI, Docker, 13 idiomas (incluye español) | — |

**Esfuerzo estimado para igualar sus funciones principales:** ~4–7 semanas a ritmo parcial. Versión online multiusuario: +3–6 semanas. **Diferenciarse en el nicho** (videos largos ilustrados, en español, fácil): ~2 semanas.

---

## 14. Roadmap propuesto

**Fase 1: pulir (uso propio)**
- [ ] Hacer 2–3 videos reales y anotar las fricciones.
- [ ] Animaciones doodle como presets: boil de línea, trazo que se dibuja, pop-in, sacudida, transiciones. (El usuario aporta reels de referencia.)
- [ ] Edición por escena: animación, duración, transición y vista previa de la escena.

**Fase 2: listo para abrir (open source)**
- [ ] Guion con IA (Claude, OpenAI, Gemini, Ollama).
- [ ] Whisper para audio propio.
- [ ] Voces locales legales (Kokoro/Piper).
- [ ] Transiciones, subtítulos palabra por palabra, formato 1:1.
- [ ] Instalador .exe (PyInstaller) y Docker.
- [ ] README en español, video tutorial, licencia MIT.

**Fase 3: crecer**
- [ ] Generación de imágenes integrada (Picsart/Flow/Higgsfield) → guion → video en un clic.
- [ ] Versión online: cuentas, cola de trabajos, almacenamiento, o render en el navegador (ffmpeg.wasm).
- [ ] Modelo open-core: gratis local + online pago.

---

## 15. Recomendaciones para el proyecto formal (VS Code)

### Estructura sugerida

```
videofacil/
├── .vscode/
│   ├── settings.json        intérprete de .venv, formateo al guardar
│   ├── launch.json          depurar app.py con F5
│   └── extensions.json      extensiones recomendadas
├── src/videofacil/
│   ├── __init__.py
│   ├── __main__.py          python -m videofacil
│   ├── config.py            puerto, rutas, variables de entorno
│   ├── api/                 rutas Flask (una por área: proyectos, imagenes, render…)
│   ├── core/                escenas, voz, subtitulos, render, proyecto, estilos, ffmpeg_util
│   └── web/                 templates/ y static/
├── tests/                   pytest: escenas, subtitulos, reparto de imágenes, render corto
├── docs/                    este documento, arquitectura, decisiones (ADRs)
├── scripts/                 Instalar.bat, Iniciar.bat
├── pyproject.toml           dependencias + configuración de ruff/pytest
├── .gitignore               .venv/, proyectos/, config.json, __pycache__/
├── .env.example
├── README.md  LICENSE  CHANGELOG.md  CONTRIBUTING.md
```

### Buenas prácticas para arrancar
1. **Git desde el día 1:** `git init`, commits chicos con mensajes claros y un repo en GitHub (privado hasta que esté listo).
2. **Ramas:** `main` estable y `feature/<nombre>` para cada mejora, integradas con pull requests.
3. **`.gitignore`:** nunca subir `.venv/`, `proyectos/` ni `config.json` (API keys).
4. **Calidad:** `ruff` (linter y formateador), `pytest` y, más adelante, GitHub Actions para correr los tests en cada push.
5. **Configuración con variables de entorno** (`.env`) en vez de valores fijos.
6. **Logging** a archivo (`logs/videofacil.log`) para diagnosticar errores de usuarios.
7. **Issues y milestones en GitHub** para organizar el roadmap.
8. **Extensiones de VS Code:** Python, Pylance, Ruff, GitLens, Error Lens.

### Cómo continuar con Claude
- Abrir la carpeta del proyecto nuevo en VS Code y usar Claude Code ahí.
- Para cambios grandes, trabajar por fases: explorar → proponer → diseñar → tareas → implementar → verificar.
- Este documento sirve como contexto inicial.
