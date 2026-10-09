/**
 * Estado y flujo del asistente de Kota: lista de proyectos + wizard de 3
 * pasos (guion, imágenes, crear). Módulo ES nativo, sin build ni framework
 * (decisión ya tomada en `PLAN.md`).
 *
 * El paso 3 deja elegir, además del botón de crear: un preset de estilo
 * (`<select>` de `GET /api/estilos`, guardado con `POST /preset` — change
 * `conectar-presets`; "Sin preset" es el comportamiento de siempre, zoom
 * suave) y una voz de narración (`<select>` agrupado por idioma, de
 * `GET /api/voces`, guardado con `POST /voz` — change
 * `selector-de-voz-en-wizard`, plan de pulido; "Voz por defecto" es la voz
 * de siempre de cada proveedor). Ver el docstring de `change ui-asistente`.
 */

import { api, ApiError } from "./api.js";

const TANDA_DE_SUBIDA = 20;
/** Cuántos archivos van por request de `/imagenes`, portado del boceto:
 * subir cientos de imágenes en un solo `multipart/form-data` es un request
 * gigante y frágil ante cualquier corte; en tandas, una tanda que falla no
 * tira abajo las que ya se subieron. */

const estado = {
  proyecto: null,
  pasoActual: 1,
  imagenesGuardadas: [],
  escenasSinImagen: [],
  presets: [],
};

let fuenteDeProgreso = null;

// --- Elementos ----------------------------------------------------------

const el = (id) => document.getElementById(id);

const avisoEl = el("aviso");
const vistaProyectosEl = el("vista-proyectos");
const vistaAsistenteEl = el("vista-asistente");
const listaProyectosEl = el("lista-proyectos");
const proyectosVacioEl = el("proyectos-vacio");
const tituloProyectoEl = el("titulo-proyecto");

// --- Avisos de error ------------------------------------------------------

function mostrarAviso(mensaje) {
  avisoEl.textContent = mensaje;
  avisoEl.hidden = false;
}

function ocultarAviso() {
  avisoEl.hidden = true;
  avisoEl.textContent = "";
}

/** Envuelve una acción async: corre `accion`, y si tira un `ApiError` (o
 * cualquier otro error) lo muestra en el banner en vez de dejar la consola
 * en blanco y la página sin reaccionar — el bug real del boceto. */
async function conAviso(accion) {
  try {
    ocultarAviso();
    return await accion();
  } catch (error) {
    const mensaje = error instanceof ApiError ? error.message : "Ocurrió un error inesperado.";
    mostrarAviso(mensaje);
    console.error(error);
    return undefined;
  }
}

// --- Pantalla: Mis proyectos ----------------------------------------------

async function cargarListaProyectos() {
  const proyectos = await conAviso(() => api.listarProyectos());
  if (proyectos === undefined) return;

  listaProyectosEl.innerHTML = "";
  proyectosVacioEl.hidden = proyectos.length > 0;

  for (const proyecto of proyectos) {
    const item = document.createElement("li");
    const boton = document.createElement("button");
    boton.type = "button";
    boton.className = "tarjeta-proyecto";
    const fecha = new Date(proyecto.creado).toLocaleString();
    boton.innerHTML = `<b>${escaparHtml(proyecto.nombre)}</b><span class="suave">${fecha} · ${proyecto.escenas.length} escena(s)</span>`;
    boton.addEventListener("click", () => abrirProyecto(proyecto.id));
    item.appendChild(boton);
    listaProyectosEl.appendChild(item);
  }
}

function escaparHtml(texto) {
  const div = document.createElement("div");
  div.textContent = texto;
  return div.innerHTML;
}

el("form-nuevo-proyecto").addEventListener("submit", async (evento) => {
  evento.preventDefault();
  const campo = el("nombre-nuevo-proyecto");
  const nombre = campo.value.trim();
  if (!nombre) return;

  const proyecto = await conAviso(() => api.crearProyecto(nombre));
  if (proyecto === undefined) return;
  campo.value = "";
  entrarAlAsistente(proyecto);
});

el("btn-mis-proyectos").addEventListener("click", () => mostrarVistaProyectos());

async function abrirProyecto(idProyecto) {
  const proyecto = await conAviso(() => api.obtenerProyecto(idProyecto));
  if (proyecto === undefined) return;
  entrarAlAsistente(proyecto);
}

function mostrarVistaProyectos() {
  detenerProgreso();
  vistaAsistenteEl.hidden = true;
  vistaProyectosEl.hidden = false;
  cargarListaProyectos();
}

// --- Wizard: entrar / navegar entre pasos ---------------------------------

async function entrarAlAsistente(proyecto) {
  estado.proyecto = proyecto;
  estado.imagenesGuardadas = [];
  estado.escenasSinImagen = [];

  vistaProyectosEl.hidden = true;
  vistaAsistenteEl.hidden = false;
  tituloProyectoEl.textContent = proyecto.nombre;

  el("campo-guion").value = proyecto.guion ?? "";
  el("campo-segundos-por-imagen").value = proyecto.segundos_por_imagen ?? 3;
  el("campo-preset").value = proyecto.preset_id ?? "";
  el("campo-voz").value = proyecto.voz_id ?? "";
  actualizarResumenEscenas();
  actualizarBloquePedido();
  el("miniaturas").innerHTML = "";
  el("estado-subida").textContent = "";
  el("escenas-sin-imagen").hidden = true;
  el("caja-progreso").hidden = true;
  el("caja-resultado").hidden = true;

  irAPaso(1);
  await cargarImagenesDelProyecto();
}

/** `GET /imagenes` (change `listar-imagenes-de-proyecto`): trae lo ya
 * subido al abrir/retomar un proyecto — antes de este change, un proyecto
 * retomado no mostraba ninguna miniatura vieja (gotcha ya documentado). */
async function cargarImagenesDelProyecto() {
  const respuesta = await conAviso(() => api.listarImagenes(estado.proyecto.id));
  if (respuesta === undefined) return;

  estado.imagenesGuardadas = respuesta.imagenes.map((imagen) => imagen.nombre);
  const numerosConImagen = new Set(
    respuesta.imagenes.map((imagen) => imagen.numero_de_escena).filter((n) => n !== null)
  );
  estado.escenasSinImagen = estado.proyecto.escenas
    .map((escena) => escena.numero)
    .filter((numero) => !numerosConImagen.has(numero));

  actualizarMiniaturas();
  actualizarAvisoDeFaltantes();
}

document.querySelectorAll("[data-ir]").forEach((boton) => {
  boton.addEventListener("click", () => irAPaso(Number(boton.dataset.ir)));
});
document.querySelectorAll(".pasos .paso").forEach((boton) => {
  boton.addEventListener("click", () => irAPaso(Number(boton.dataset.paso)));
});

function irAPaso(numero) {
  estado.pasoActual = numero;
  for (let paso = 1; paso <= 3; paso += 1) {
    el(`paso-${paso}`).hidden = paso !== numero;
  }
  document.querySelectorAll(".pasos .paso").forEach((boton) => {
    boton.classList.toggle("activo", Number(boton.dataset.paso) === numero);
  });
  if (numero === 3) actualizarResumenFinal();
}

// --- Paso 1: Guion ---------------------------------------------------------

el("btn-dividir").addEventListener("click", async () => {
  const texto = el("campo-guion").value;
  const segundosPorImagen = Number(el("campo-segundos-por-imagen").value) || 3;

  const proyecto = await conAviso(() =>
    api.guardarGuion(estado.proyecto.id, texto, segundosPorImagen)
  );
  if (proyecto === undefined) return;

  estado.proyecto = proyecto;
  actualizarResumenEscenas();
  actualizarBloquePedido();
});

function actualizarResumenEscenas() {
  const cantidad = estado.proyecto.escenas.length;
  el("resumen-escenas").textContent =
    cantidad > 0
      ? `El guion se dividió en ${cantidad} escena(s). Necesitás una imagen por escena.`
      : "Todavía no se dividió el guion.";
}

function actualizarBloquePedido() {
  el("bloque-pedido").hidden = estado.proyecto.escenas.length === 0;
  el("campo-cantidad-de-video").max = String(estado.proyecto.escenas.length);
  actualizarEnlaceDeDescarga();
}

function cantidadDeVideoElegida() {
  const cantidad = Number(el("campo-cantidad-de-video").value);
  return Number.isFinite(cantidad) && cantidad > 0 ? Math.trunc(cantidad) : 0;
}

el("btn-copiar-pedido").addEventListener("click", async () => {
  const respuesta = await conAviso(() =>
    api.obtenerPedido(estado.proyecto.id, cantidadDeVideoElegida())
  );
  if (respuesta === undefined) return;
  try {
    await navigator.clipboard.writeText(respuesta.pedido);
    el("btn-copiar-pedido").textContent = "Copiado ✓";
    setTimeout(() => {
      el("btn-copiar-pedido").textContent = "Copiar pedido";
    }, 2000);
  } catch {
    mostrarAviso(
      "No se pudo copiar automáticamente. Usá «Descargar .txt» y copiá el texto de ahí."
    );
  }
});

el("campo-cantidad-de-video").addEventListener("input", actualizarEnlaceDeDescarga);

function actualizarEnlaceDeDescarga() {
  if (!estado.proyecto) return;
  el("lnk-descargar-pedido").href = api.urlDescargaPedido(
    estado.proyecto.id,
    cantidadDeVideoElegida()
  );
}

// --- Paso 2: Imágenes -------------------------------------------------------

const zonaArrastrarEl = el("zona-arrastrar");
const campoImagenesEl = el("campo-imagenes");

zonaArrastrarEl.addEventListener("click", () => campoImagenesEl.click());
zonaArrastrarEl.addEventListener("keydown", (evento) => {
  if (evento.key === "Enter" || evento.key === " ") campoImagenesEl.click();
});
zonaArrastrarEl.addEventListener("dragover", (evento) => {
  evento.preventDefault();
  zonaArrastrarEl.classList.add("sobre");
});
zonaArrastrarEl.addEventListener("dragleave", () => {
  zonaArrastrarEl.classList.remove("sobre");
});
zonaArrastrarEl.addEventListener("drop", (evento) => {
  evento.preventDefault();
  zonaArrastrarEl.classList.remove("sobre");
  subirArchivos(Array.from(evento.dataTransfer.files));
});
campoImagenesEl.addEventListener("change", () => {
  subirArchivos(Array.from(campoImagenesEl.files));
  campoImagenesEl.value = "";
});

/** Orden natural (``"2.png"`` antes que ``"10.png"``), no alfabético. El
 * navegador NO garantiza que `input.files`/`dataTransfer.files` respete el
 * orden en el que el usuario seleccionó los archivos en el explorador — en la
 * práctica, con 10 o más archivos numerados, suele devolverlos en orden
 * alfabético de texto ("1", "10", "11", ..., "2", "20", ...), no numérico
 * (bug real reportado por el usuario: subía los archivos ya numerados en
 * orden y Kota los recibía desordenados). Se ordenan acá, del lado del
 * cliente, antes de mandarlos — el servidor después los numera 1:1 según el
 * orden en que le llegan (`subir_imagenes` en `app.py`), así que si acá ya
 * llegan en el orden correcto, terminan en la escena correcta. */
function compararOrdenNatural(a, b) {
  const partesA = a.split(/(\d+)/);
  const partesB = b.split(/(\d+)/);
  const longitud = Math.max(partesA.length, partesB.length);
  for (let i = 0; i < longitud; i++) {
    const parteA = partesA[i] ?? "";
    const parteB = partesB[i] ?? "";
    if (parteA === parteB) continue;
    const numeroA = Number(parteA);
    const numeroB = Number(parteB);
    const esNumeroA = parteA !== "" && !Number.isNaN(numeroA);
    const esNumeroB = parteB !== "" && !Number.isNaN(numeroB);
    if (esNumeroA && esNumeroB) return numeroA - numeroB;
    return parteA < parteB ? -1 : 1;
  }
  return 0;
}

async function subirArchivos(archivosSinOrdenar) {
  if (archivosSinOrdenar.length === 0) return;
  const archivos = [...archivosSinOrdenar].sort((a, b) => compararOrdenNatural(a.name, b.name));

  const progresoEl = el("progreso-subida");
  const barraEl = el("barra-subida");
  progresoEl.hidden = false;

  const tandas = [];
  for (let inicio = 0; inicio < archivos.length; inicio += TANDA_DE_SUBIDA) {
    tandas.push(archivos.slice(inicio, inicio + TANDA_DE_SUBIDA));
  }

  let subidas = 0;
  let rechazadas = 0;
  for (const [indice, tanda] of tandas.entries()) {
    el("estado-subida").textContent = `Subiendo tanda ${indice + 1}/${tandas.length}...`;
    const resultado = await conAviso(() => api.subirImagenes(estado.proyecto.id, tanda));
    if (resultado === undefined) break;

    subidas += resultado.guardadas.length;
    rechazadas += resultado.rechazadas.length;
    estado.imagenesGuardadas.push(...resultado.guardadas);
    estado.escenasSinImagen = resultado.escenas_sin_imagen;
    barraEl.style.width = `${Math.round(((indice + 1) / tandas.length) * 100)}%`;
    actualizarMiniaturas();
    actualizarAvisoDeFaltantes();
  }

  progresoEl.hidden = true;
  barraEl.style.width = "0%";
  el("estado-subida").textContent =
    rechazadas > 0
      ? `${subidas} imagen(es) subida(s), ${rechazadas} rechazada(s) (no eran una imagen válida).`
      : `${subidas} imagen(es) subida(s).`;
}

let indiceArrastrado = null;
/** Índice (en `estado.imagenesGuardadas`) de la miniatura que se está
 * arrastrando. Variable de módulo, no `dataTransfer`: reordenar es dentro
 * de la misma página, así que no hace falta serializar nada — más simple
 * y sin los casos borde de parsear `dataTransfer` en `dragover`. */

const EXTENSIONES_DE_VIDEO = new Set([".mp4", ".mov", ".webm", ".m4v"]);
/** Mismo criterio que `EXTENSIONES_DE_VIDEO` en `kota.core.imagenes` — acá
 * solo decide qué elemento de HTML mostrar en la miniatura, no cambia el
 * emparejamiento (eso lo sigue decidiendo el backend). */
function esNombreDeVideo(nombre) {
  const punto = nombre.lastIndexOf(".");
  return punto !== -1 && EXTENSIONES_DE_VIDEO.has(nombre.slice(punto).toLowerCase());
}

function actualizarMiniaturas() {
  const contenedor = el("miniaturas");
  contenedor.innerHTML = "";
  el("btn-borrar-todas-imagenes").hidden = estado.imagenesGuardadas.length === 0;

  estado.imagenesGuardadas.forEach((nombre, indice) => {
    const figura = document.createElement("figure");
    figura.draggable = true;
    figura.dataset.indice = String(indice);

    if (esNombreDeVideo(nombre)) {
      const video = document.createElement("video");
      video.src = api.urlImagen(estado.proyecto.id, nombre);
      video.muted = true;
      video.playsInline = true;
      video.preload = "metadata";
      figura.appendChild(video);
    } else {
      const img = document.createElement("img");
      img.src = api.urlImagen(estado.proyecto.id, nombre);
      img.alt = nombre;
      img.loading = "lazy";
      figura.appendChild(img);
    }

    const numero = numeroDeEscenaEnNombre(nombre);
    if (numero !== null) {
      const etiqueta = document.createElement("span");
      etiqueta.className = "numero-de-escena";
      etiqueta.textContent = numero;
      figura.appendChild(etiqueta);
    }

    const btnBorrar = document.createElement("button");
    btnBorrar.type = "button";
    btnBorrar.className = "btn-borrar-imagen";
    btnBorrar.title = "Borrar esta imagen";
    btnBorrar.setAttribute("aria-label", `Borrar ${nombre}`);
    btnBorrar.textContent = "✕";
    btnBorrar.addEventListener("click", (evento) => {
      evento.stopPropagation();
      borrarUnaImagen(nombre);
    });
    figura.appendChild(btnBorrar);

    registrarArrastreDeMiniatura(figura, indice);
    contenedor.appendChild(figura);
  });
}

/** Lectura aproximada, solo para la etiqueta visual — el número real que
 * cuenta al renderizar lo calcula el backend (`numero_de_escena_en_nombre`
 * en `kota.core.imagenes`); acá alcanza con no romper si el patrón no
 * matchea nada (`null`, y la etiqueta simplemente no se muestra). */
function numeroDeEscenaEnNombre(nombre) {
  const coincidencia = nombre.match(/(\d+)/);
  if (!coincidencia) return null;
  const numero = Number(coincidencia[1]);
  return numero > 0 ? numero : null;
}

function registrarArrastreDeMiniatura(figura, indice) {
  figura.addEventListener("dragstart", () => {
    indiceArrastrado = indice;
    figura.classList.add("arrastrando");
  });
  figura.addEventListener("dragend", () => {
    figura.classList.remove("arrastrando");
    document
      .querySelectorAll(".grid-miniaturas .destino-de-arrastre")
      .forEach((el) => el.classList.remove("destino-de-arrastre"));
  });
  figura.addEventListener("dragover", (evento) => {
    evento.preventDefault(); // necesario para que `drop` dispare
    if (indiceArrastrado === null || indiceArrastrado === indice) return;
    figura.classList.add("destino-de-arrastre");
  });
  figura.addEventListener("dragleave", () => {
    figura.classList.remove("destino-de-arrastre");
  });
  figura.addEventListener("drop", async (evento) => {
    evento.preventDefault();
    figura.classList.remove("destino-de-arrastre");
    if (indiceArrastrado === null || indiceArrastrado === indice) return;
    await moverImagen(indiceArrastrado, indice);
    indiceArrastrado = null;
  });
}

/** Mueve la imagen de `desde` a `hasta` en memoria, repinta al toque
 * (respuesta visual inmediata) y recién después le pide al servidor que
 * renombre los archivos — si falla, se resincroniza con lo que hay de
 * verdad en el servidor en vez de confiar en el estado optimista. */
async function moverImagen(desde, hasta) {
  const copia = [...estado.imagenesGuardadas];
  const [movida] = copia.splice(desde, 1);
  copia.splice(hasta, 0, movida);
  estado.imagenesGuardadas = copia;
  actualizarMiniaturas();

  const resultado = await conAviso(() => api.reordenarImagenes(estado.proyecto.id, copia));
  if (resultado === undefined) {
    await cargarImagenesDelProyecto(); // resincronizar con el servidor
    return;
  }
  estado.imagenesGuardadas = resultado.orden;
  actualizarMiniaturas();
}

async function borrarUnaImagen(nombre) {
  const resultado = await conAviso(() => api.borrarImagen(estado.proyecto.id, nombre));
  if (resultado === undefined) return;
  await cargarImagenesDelProyecto();
}

el("btn-borrar-todas-imagenes").addEventListener("click", async () => {
  const cantidad = estado.imagenesGuardadas.length;
  if (!confirm(`¿Borrar las ${cantidad} imagen(es) de este proyecto? No se puede deshacer.`)) {
    return;
  }
  const resultado = await conAviso(() => api.borrarTodasLasImagenes(estado.proyecto.id));
  if (resultado === undefined) return;
  await cargarImagenesDelProyecto();
});

function actualizarAvisoDeFaltantes() {
  const avisoFaltantesEl = el("escenas-sin-imagen");
  if (estado.escenasSinImagen.length === 0) {
    avisoFaltantesEl.hidden = true;
    return;
  }
  avisoFaltantesEl.hidden = false;
  avisoFaltantesEl.textContent = `Faltan imágenes para ${estado.escenasSinImagen.length} escena(s): ${estado.escenasSinImagen.join(", ")}. Esas escenas van a salir con fondo liso.`;
}

// --- Paso 3: Crear -----------------------------------------------------------

/** Trae los presets del catálogo (`GET /api/estilos`) y llena el `<select>`.
 * Se llama una sola vez al arrancar (los presets son fijos, definidos por
 * Kota — ver `kota.estilos.catalogo` — no cambian durante la sesión). */
async function cargarPresets() {
  const presets = await conAviso(() => api.listarEstilos());
  if (presets === undefined) return;

  estado.presets = presets;
  const selectEl = el("campo-preset");
  for (const preset of presets) {
    const opcion = document.createElement("option");
    opcion.value = preset.id;
    opcion.textContent = preset.nombre;
    selectEl.appendChild(opcion);
  }
}

el("campo-preset").addEventListener("change", async (evento) => {
  const presetId = evento.target.value;
  // El "" de "Sin preset" no tiene ruta para "deselegir": este change no
  // agrega un endpoint para volver a `preset_id=null` (decisión mínima,
  // ver `apply-progress`). Elegir un preset real sí se guarda al toque.
  if (!presetId) return;

  const proyecto = await conAviso(() => api.establecerPreset(estado.proyecto.id, presetId));
  if (proyecto === undefined) return;
  estado.proyecto = proyecto;
});

/** Catálogo de voces (`GET /api/voces`, change `catalogo-de-voces-edge`):
 * ya viene ordenado por idioma del servidor, así que alcanza con abrir un
 * `<optgroup>` nuevo cada vez que cambia el `locale`. Se llama una sola vez
 * al arrancar — el catálogo no cambia durante la sesión (está cacheado en
 * el servidor con su propio TTL). */
async function cargarVoces() {
  const voces = await conAviso(() => api.listarVoces());
  const ayudaEl = el("ayuda-voz");
  if (voces === undefined || voces.length === 0) {
    ayudaEl.textContent =
      "No se pudo cargar el catálogo de voces (¿sin conexión?). Se va a usar la voz por defecto.";
    return;
  }

  ayudaEl.textContent =
    "La misma voz sirve tanto para la voz gratis como para Azure (son el mismo motor de Microsoft).";

  const selectEl = el("campo-voz");
  let localeActual = null;
  let grupoActual = null;
  for (const voz of voces) {
    if (voz.locale !== localeActual) {
      localeActual = voz.locale;
      grupoActual = document.createElement("optgroup");
      grupoActual.label = localeActual;
      selectEl.appendChild(grupoActual);
    }
    const genero = voz.genero === "Female" ? "F" : voz.genero === "Male" ? "M" : "?";
    const opcion = document.createElement("option");
    opcion.value = voz.id;
    opcion.textContent = `${voz.nombre} (${genero})`;
    grupoActual.appendChild(opcion);
  }
}

el("campo-voz").addEventListener("change", async (evento) => {
  // A diferencia del preset, acá sí se guarda "" (volver a la voz por
  // defecto): `EstablecerVozRequest.voz_id` acepta texto vacío y
  // `construir_proveedor` ya trata cualquier valor "falsy" como "sin voz
  // elegida" (`voz_id or VOZ_POR_DEFECTO`), así que no hace falta un
  // endpoint aparte para "deseleccionar" como sí le faltó al preset.
  const proyecto = await conAviso(() => api.establecerVoz(estado.proyecto.id, evento.target.value));
  if (proyecto === undefined) return;
  estado.proyecto = proyecto;
});

function actualizarResumenFinal() {
  const cantidad = estado.proyecto.escenas.length;
  const partes = [`<p>${cantidad} escena(s) para renderizar.</p>`];
  if (estado.escenasSinImagen.length > 0) {
    partes.push(
      `<p class="alerta">Faltan imágenes para ${estado.escenasSinImagen.length} escena(s): ${estado.escenasSinImagen.join(", ")}.</p>`
    );
  }
  el("resumen-final").innerHTML = partes.join("");
  el("btn-crear").disabled = cantidad === 0;
}

el("btn-crear").addEventListener("click", async () => {
  const resultado = await conAviso(() => api.crearRender(estado.proyecto.id));
  if (resultado === undefined) return;

  el("caja-resultado").hidden = true;
  el("caja-progreso").hidden = false;
  el("btn-crear").disabled = true;
  el("btn-cancelar").disabled = false; // por si quedó deshabilitado de un cancelar previo
  actualizarBarraDeProgreso(resultado);
  escucharProgreso();
});

el("btn-cancelar").addEventListener("click", async () => {
  // Aviso inmediato, antes de esperar la respuesta del servidor: matar el
  // proceso de FFmpeg tarda unos segundos (ver `render.py`, TIMEOUT_POR_TOMA),
  // y sin esto la pantalla se queda mostrando el mismo mensaje de progreso
  // de antes — como si el clic no hubiera hecho nada. El SSE (`escucharProgreso`)
  // va a pisar este texto en cuanto llegue la confirmación real.
  const btnCancelar = el("btn-cancelar");
  btnCancelar.disabled = true;
  el("texto-progreso").textContent = "Cancelando… deteniendo el proceso, esto tarda unos segundos.";

  const resultado = await conAviso(() => api.cancelarRender(estado.proyecto.id));
  if (resultado === undefined) {
    // Falló el pedido de cancelar (ej. ya no había nada que cancelar):
    // reactivar el botón, no dejarlo inutilizable para siempre.
    btnCancelar.disabled = false;
  }
});

function escucharProgreso() {
  detenerProgreso();
  fuenteDeProgreso = api.progreso(estado.proyecto.id);

  fuenteDeProgreso.onmessage = (evento) => {
    const snapshot = JSON.parse(evento.data);
    actualizarBarraDeProgreso(snapshot);
    if (["completado", "cancelado", "error"].includes(snapshot.fase)) {
      detenerProgreso();
      el("btn-crear").disabled = false;
      if (snapshot.fase === "completado") mostrarResultado();
      if (snapshot.fase === "cancelado") {
        // Sin esto la caja de progreso se queda mostrando "Cancelado." con el
        // botón Cancelar deshabilitado para siempre — se ve congelada, aunque
        // "Crear video" ya esté habilitado arriba (bug real reportado por el
        // usuario). Ocultarla vuelve el paso a su estado limpio, listo para
        // reintentar.
        el("caja-progreso").hidden = true;
      }
      if (snapshot.fase === "error") {
        // El aviso de arriba (`mostrarAviso`) ahora es sticky, pero además
        // se repite el detalle acá, en el mismo cuadro de progreso donde el
        // usuario ya está mirando — dos lugares en vez de confiar en uno
        // solo. Antes esto quedaba en "Error.", sin ningún detalle visible
        // (`snapshot.mensaje` es siempre ese texto genérico; el detalle
        // real viaja en `snapshot.error`).
        const detalle = snapshot.error ?? "El render terminó con un error.";
        mostrarAviso(detalle);
        el("texto-progreso").textContent = detalle;
      }
    }
  };

  fuenteDeProgreso.onerror = () => {
    // El navegador reintenta solo por defecto; acá se corta la conexión a
    // propósito y se avisa, en vez de reintentar contra un trabajo que ya
    // terminó (o un servidor que se cayó).
    detenerProgreso();
    el("btn-crear").disabled = false;
    mostrarAviso("Se perdió la conexión con el progreso del render.");
  };
}

function detenerProgreso() {
  if (fuenteDeProgreso) {
    fuenteDeProgreso.close();
    fuenteDeProgreso = null;
  }
}

function actualizarBarraDeProgreso(snapshot) {
  el("barra-progreso").style.width = `${snapshot.porcentaje}%`;
  el("texto-progreso").textContent = snapshot.mensaje ?? "";
}

function mostrarResultado() {
  const url = api.urlVideoFinal(estado.proyecto.id);
  el("video-resultado").src = url;
  el("lnk-descargar-video").href = url;
  el("caja-resultado").hidden = false;
}

// --- Arranque ----------------------------------------------------------------

async function iniciar() {
  await conAviso(() => api.estado());
  cargarListaProyectos();
  cargarPresets();
  cargarVoces();
}

document.addEventListener("DOMContentLoaded", () => {
  iniciar();
});
