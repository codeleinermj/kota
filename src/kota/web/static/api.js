/**
 * Cliente HTTP del asistente de Kota: un `fetch` fino por ruta de la API
 * (`src/kota/api/app.py`), sin ningún framework.
 *
 * Toda request pasa por `solicitar()`, que es el único lugar que sabe
 * traducir dos cosas a un mensaje entendible:
 *  - el servidor no respondió en absoluto (no está corriendo, cambió de
 *    puerto, cortó la red) → éste era justo el bug real del boceto
 *    ("no suben las imágenes" cuando el servidor estaba apagado, sin ningún
 *    aviso en pantalla);
 *  - el servidor respondió pero con un error (`{error, codigo}`, la forma que
 *    arma `_registrar_manejadores_de_error` en `app.py`).
 * Ambos casos se levantan como `ApiError`, que el resto de la UI atrapa en un
 * solo lugar (ver `app.js`, `mostrarAviso`).
 */

export class ApiError extends Error {
  constructor(mensaje, codigo = null, status = 0) {
    super(mensaje);
    this.name = "ApiError";
    this.codigo = codigo;
    this.status = status;
  }
}

async function solicitar(ruta, opciones = {}) {
  let respuesta;
  try {
    respuesta = await fetch(ruta, opciones);
  } catch {
    // `fetch` rechaza (TypeError) cuando no hay forma de conectar: servidor
    // apagado, puerto equivocado, sin red. Nunca deja pasar esto en silencio.
    throw new ApiError(
      "No se pudo conectar con el servidor de Kota. ¿Está corriendo?",
      "sin_conexion"
    );
  }

  if (!respuesta.ok) {
    let cuerpo = null;
    try {
      cuerpo = await respuesta.json();
    } catch {
      // Un error que ni siquiera trae JSON (por ejemplo, un 502 de un proxy
      // delante de Flask): igual se informa, con lo poco que hay.
    }
    const mensaje = cuerpo?.error || `El servidor respondió con un error (${respuesta.status}).`;
    throw new ApiError(mensaje, cuerpo?.codigo ?? null, respuesta.status);
  }

  return respuesta;
}

function json(ruta, opciones) {
  return solicitar(ruta, opciones).then((respuesta) => respuesta.json());
}

function cuerpoJson(datos) {
  return {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(datos),
  };
}

/** Convención de carpeta de salida del render, compartida por `cli.py` y
 * `trabajos.py` — no hay ninguna ruta HTTP que la devuelva, así que se
 * repite acá (mismo criterio que `NOMBRE_CARPETA_DE_IMAGENES` en `app.py`). */
const RUTA_VIDEO_DE_SALIDA = "salida/video.mp4";

export const api = {
  estado: () => json("/api/estado"),

  listarProyectos: () => json("/api/proyectos"),

  crearProyecto: (nombre) => json("/api/proyectos", cuerpoJson({ nombre })),

  obtenerProyecto: (idProyecto) => json(`/api/proyectos/${idProyecto}`),

  guardarGuion: (idProyecto, texto, segundosPorImagen) =>
    json(
      `/api/proyectos/${idProyecto}/guion`,
      cuerpoJson({ texto, segundos_por_imagen: segundosPorImagen })
    ),

  /** `cantidadDeVideo` (change `pedido-de-escenas-de-video`): cuántas escenas
   * marcar `[VIDEO]` en el pedido, repartidas a lo largo de todo el video. */
  obtenerPedido: (idProyecto, cantidadDeVideo = 0) =>
    json(`/api/proyectos/${idProyecto}/pedido?cantidad_de_video=${cantidadDeVideo}`),

  listarEstilos: () => json("/api/estilos"),

  establecerPreset: (idProyecto, presetId) =>
    json(`/api/proyectos/${idProyecto}/preset`, cuerpoJson({ preset_id: presetId })),

  /** `GET /api/voces` (change `catalogo-de-voces-edge`): el catálogo completo,
   * ya cacheado por el servidor — acá no hace falta ningún TTL, solo pedirlo. */
  listarVoces: () => json("/api/voces"),

  establecerVoz: (idProyecto, vozId) =>
    json(`/api/proyectos/${idProyecto}/voz`, cuerpoJson({ voz_id: vozId })),

  urlDescargaPedido: (idProyecto, cantidadDeVideo = 0) =>
    `/api/proyectos/${idProyecto}/pedido?descargar=1&cantidad_de_video=${cantidadDeVideo}`,

  subirImagenes: (idProyecto, archivos) => {
    const formulario = new FormData();
    for (const archivo of archivos) formulario.append("imagenes", archivo);
    return json(`/api/proyectos/${idProyecto}/imagenes`, { method: "POST", body: formulario });
  },

  /** `GET /imagenes` (change `listar-imagenes-de-proyecto`): lo ya subido de
   * un proyecto. Reemplaza el gotcha de arriba — se llama al abrir/retomar
   * un proyecto, no solo tras subir. */
  listarImagenes: (idProyecto) => json(`/api/proyectos/${idProyecto}/imagenes`),

  borrarImagen: (idProyecto, nombre) =>
    solicitar(`/api/proyectos/${idProyecto}/imagenes/${encodeURIComponent(nombre)}`, {
      method: "DELETE",
    }).then((respuesta) => respuesta.json()),

  borrarTodasLasImagenes: (idProyecto) =>
    solicitar(`/api/proyectos/${idProyecto}/imagenes`, { method: "DELETE" }).then((respuesta) =>
      respuesta.json()
    ),

  /** `POST /imagenes/orden` (change `reordenar-imagenes-drag-and-drop`):
   * `orden` es la lista de nombres actuales, en el orden final deseado. */
  reordenarImagenes: (idProyecto, orden) =>
    json(`/api/proyectos/${idProyecto}/imagenes/orden`, cuerpoJson({ orden })),

  crearRender: (idProyecto) => json(`/api/proyectos/${idProyecto}/crear`, cuerpoJson({})),

  cancelarRender: (idProyecto) =>
    json(`/api/proyectos/${idProyecto}/cancelar`, { method: "POST" }),

  /** SSE de progreso. No pasa por `solicitar()`: `EventSource` no usa
   * `fetch` y maneja sus propios reintentos/errores de conexión (ver
   * `onerror` en `app.js`). */
  progreso: (idProyecto) => new EventSource(`/api/proyectos/${idProyecto}/progreso`),

  urlArchivo: (idProyecto, ruta) => `/p/${idProyecto}/${ruta}`,

  urlImagen: (idProyecto, nombreDeArchivo) => `/p/${idProyecto}/imagenes/${nombreDeArchivo}`,

  urlVideoFinal: (idProyecto) => `/p/${idProyecto}/${RUTA_VIDEO_DE_SALIDA}`,
};
