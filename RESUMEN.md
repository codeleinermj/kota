# Kota — Resumen del proyecto (estado actual)

Snapshot corto para orientarse rápido. El plan de desarrollo detallado (roadmap por fases, riesgos, veredictos de stack) vive en `PLAN.md`; esto es "qué es Kota hoy y cómo funciona", no el plan.

## Qué es

Kota convierte un **guion** (escrito por el usuario en GPT) + **imágenes/videos** (generados por el usuario en Google Flow) en un **video de YouTube editado y sincronizado automáticamente**, estilo doodle. Reemplazo desde cero de un prototipo funcional ("VideoFácil"), construido para arreglar su bug central: la sincronía imagen↔narración.

**Kota nunca genera contenido** (ni guion, ni imágenes, ni el estilo visual de las imágenes) — solo edita y sincroniza lo que el usuario ya generó en otras herramientas.

## Flujo de trabajo

```mermaid
flowchart TD
    A[Usuario escribe el guion en GPT] --> B[Pega el guion en Kota]
    B --> C["Kota divide en escenas\n(según segundos por imagen)"]
    C --> D["Kota genera el pedido de prompts\n(uno por escena, en tandas de 20)"]
    D --> E[Usuario pega el pedido en Google Flow]
    E --> F["Usuario genera imágenes y/o videos cortos\n(numerados, en orden)"]
    F --> G[Usuario sube los archivos a Kota]
    G --> H["Kota sintetiza la voz\n(continua por párrafo, timestamps reales)"]
    H --> I["Kota arma el plan de render\n(qué imagen/video y qué subtítulo va en cada cuadro)"]
    I --> J["Kota renderiza con FFmpeg\n(zoom, subtítulos, textura, transiciones)"]
    J --> K[Video final .mp4]
```

## Stack

| Capa | Elección |
|---|---|
| Backend | Python + Flask (API web) + `argparse` (CLI) |
| Frontend | JS vanilla, módulos ES nativos — sin framework, sin build |
| Datos | Carpeta + JSON (Pydantic, esquema versionado con migraciones) — **sin base de datos** |
| Video/audio | FFmpeg vía `subprocess` (binario del sistema o `imageio-ffmpeg`) |
| Voz | `edge-tts` (gratis, endpoint no oficial de Microsoft) + Azure Speech (oficial, de pago) — intercambiables |
| Tests / lint | `pytest` / `ruff` |
| Entorno | `uv` |

## Decisiones de arquitectura que sostienen todo lo demás

- **Imagen↔escena es 1:1 por número en el nombre del archivo**, nunca por posición o reparto proporcional — es el bug real que tenía el boceto (una imagen faltante desincronizaba el resto del video) y la razón de ser de Kota.
- **La narración es el reloj maestro**: la duración real del audio sintetizado decide cuándo cambia cada imagen, no al revés.
- **La voz se sintetiza continua por párrafo** (no una llamada de TTS por escena) y se corta con los tiempos reales de palabra que devuelve el motor de voz — narración fluida sin perder precisión de sincronía.
- **"Estilo" = solo edición** (movimiento de cámara, subtítulos, textura, sonido). El estilo visual de las imágenes lo decide el usuario en Flow/GPT, fuera de Kota — separación deliberada, no negociable.
- **`kota.core` nunca importa `kota.providers` ni `kota.estilos`** — el núcleo es puro y se testea sin red ni FFmpeg (verificado por un test de humo).
- **Cancelar un render mata el proceso de FFmpeg de verdad**, no solo dice "cancelado" y sigue corriendo atrás.

## Qué funciona hoy (probado de punta a punta con contenido real)

- Flujo completo GPT → Flow → Kota → video, validado por el usuario con guiones e imágenes reales.
- Mezcla de **imágenes y clips de video** en las mismas escenas (video más corto se congela en el último cuadro; más largo se recorta; sin zoom agregado; sin su audio propio).
- Narración con pausas naturales (no las de ~1s que deja el motor de voz de por sí, recortadas a algo más parecido a un narrador humano).
- **Zoom alternado** (acercando/alejando) y **continuo entre escenas** (sin salto en el corte).
- Presets de edición (doodle stickman: pop + cadencia + sacudida en énfasis), subtítulos con fuente manuscrita y palabra clave resaltada, textura de papel, SFX de pop.
- Subida de imágenes robusta: se numeran por orden real (no por nombre de archivo ni por el orden que da el navegador, que puede venir alfabético y desordenado), reordenamiento manual por arrastre.
- El pedido de prompts guía al usuario a generar y nombrar las imágenes correctamente (tandas de 20, numeradas, agrupadas), para que no haya que adivinar qué imagen va con qué escena.
- Cancelación real de un render en curso, progreso en vivo, selector de voz (todos los idiomas de edge-tts/Azure).

## Qué falta / ideas para después

- Transiciones "horneadas" entre tomas de verdad (el dato ya existe en el plan de render, el efecto todavía no se implementó).
- Que Kota sugiera automáticamente qué escenas conviene generar como video (repartidas a lo largo del video) y arme el prompt de movimiento para esas — **idea discutida y aprobada en concepto, sin construir todavía**.
- Fases 4 y 5 del roadmap (más estilos, abrir el producto al público) — ver `PLAN.md`.
- Explícitamente descartado por ahora: que Kota mismo genere imágenes/video (por costo y pérdida de control creativo) y automatizar la interacción con Google Flow (viola sus términos de servicio, poco confiable).

---
*Última actualización: 2026-09-15. Para el detalle de cada decisión (con su porqué) usar la memoria de Engram del proyecto `kota`.*
