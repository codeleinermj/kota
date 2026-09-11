# Tasks: Voz enchufable (proveedores de TTS detrás de una interfaz propia)

> La propuesta (`proposal.md`) ya está escrita — decisiones D1-D11 y Requisitos
> 1-8. Este checklist no las repite ni las rediscute: solo las implementa. Ante
> cualquier duda de nombre de función, nombre de campo o forma de dato, la
> propuesta manda.
>
> Restricciones duras: **no** tocar `tests/caracterizacion_boceto/`, **no** tocar
> nada bajo `~/videofacil` (solo lectura), **no** modificar ningún
> módulo de `src/kota/core/` salvo agregar una función a `rutas.py` (D11).

## Phase 1: Contrato (Requisito 1, D1-D3)

- [x] 1.1 `src/kota/providers/base.py`: docstring de módulo con D1 completo (la
      interfaz es agnóstica de la granularidad de síntesis; la capa orquestadora
      es `core-plan-de-render`, todavía no existe)
- [x] 1.2 `PalabraConTiempo` (Pydantic `BaseModel`, `extra="forbid"`): `texto`
      no vacío tras `strip()`, `inicio >= 0`, `fin >= inicio`; rechazo con
      `ErrorDeSistema` (`palabra_sin_texto`, `tiempos_de_palabra_invalidos`)
- [x] 1.3 `ResultadoSintesis` (`extra="forbid"`): `ruta: Path`,
      `duracion > 0` (`duracion_de_audio_invalida`),
      `palabras: list[PalabraConTiempo] | None = None` con `[]` rechazado
      (`palabras_vacias`)
- [x] 1.4 `ProveedorDeVoz(ABC)`: `sintetizar(texto, destino) -> ResultadoSintesis`
      abstracto, `identificador` propiedad abstracta, `extension_de_audio`
      propiedad concreta con default `".wav"`
- [x] 1.5 `validar_texto(texto)` compartido: vacío o en blanco →
      `ErrorDeUsuario(codigo="texto_de_voz_vacio")`
- [x] 1.6 Documentar en el docstring de `base.py` el mapeo de errores (D9) y por
      qué ABC y no `Protocol` (D3)

## Phase 2: Tiempos aproximados (Requisito 7, D8)

- [x] 2.1 `src/kota/providers/tiempos.py`: conjuntos de vocales
      (fuertes / débiles / acentuadas) y constantes
      `PAUSA_TRAS_PUNTUACION_FUERTE` / `_SUAVE` como constantes con nombre
- [x] 2.2 `contar_silabas(palabra)`: grupos vocálicos maximales + 1 por hiato
      interno (vocales iguales, débil acentuada, dos fuertes); `y` es vocal solo
      si no la sigue una vocal; mínimo 1
- [x] 2.3 Docstring de `contar_silabas` con los límites conocidos de la
      heurística (hiato de prefijo `reunir`, préstamos con `y`, `h`
      intervocálica, tokens sin vocales)
- [x] 2.4 `repartir_palabras_por_silabas(texto, inicio, fin)`: peso
      `silabas + pausa`, palabras contiguas, última anclada exactamente en `fin`
- [x] 2.5 `duracion_estimada(texto, palabras_por_segundo=...)` reutilizando
      `PALABRAS_POR_SEGUNDO` de `kota.core.guion` (D4)

## Phase 3: Proveedor falso (Requisito 2, D4)

- [x] 3.1 `src/kota/providers/falso.py`: `ProveedorDeVozFalso(con_tiempos=True,
      palabras_por_segundo=PALABRAS_POR_SEGUNDO)`
- [x] 3.2 WAV real de silencio con el módulo `wave` (mono, 16 bits, 22050 Hz),
      creando la carpeta de `destino`; `OSError` →
      `ErrorDeSistema(codigo="escritura_de_audio_fallida")`
- [x] 3.3 `identificador` que incluye ritmo y modo de tiempos
- [x] 3.4 `palabras` repartidas por sílabas o `None` según `con_tiempos`
- [x] 3.5 Contador público `llamadas` (test seam para los tests de caché)

## Phase 4: Proveedor edge-tts (Requisitos 3, 4 y 8, D5/D6/D10)

- [x] 4.1 `pyproject.toml`: extra `voz-edge = ["edge-tts>=6.1,<8"]` en
      `[project.optional-dependencies]`, con comentario de por qué no va en
      `dependencies` ni en `dev`
- [x] 4.2 `src/kota/providers/edge_tts.py`: `formato_de_velocidad(porcentaje)`
      (`"+0%"`), `VOZ_POR_DEFECTO`, constantes de unidades de tiempo y tamaño
      mínimo de audio
- [x] 4.3 `restaurar_puntuacion(palabras, texto)` portada de
      `_restaurar_puntuacion` del boceto, con el guard de palabra vacía
      explicado (D6)
- [x] 4.4 `ProveedorDeVozEdge(voz=..., velocidad=0, modulo=None)`: import
      perezoso de `edge_tts`, inyección del módulo para tests, ausencia de la
      librería → `ErrorDeUsuario(codigo="edge_tts_no_instalado")`
- [x] 4.5 Síntesis async: `Communicate(texto, voz, rate=..., boundary="WordBoundary")`
      con fallback a `TypeError` para versiones viejas; `stream()` escribiendo
      `audio` y acumulando `WordBoundary` (offset/duration en unidades de 100 ns)
- [x] 4.6 Duración desde el `fin` de la última palabra, o estimada si no hubo
      `WordBoundary` (D10); `palabras = None` cuando no hubo eventos
- [x] 4.7 Errores: red/librería → `ErrorDeSistema(codigo="voz_no_disponible")`
      encadenando la causa; audio sospechosamente chico →
      `voz_sin_audio`; `KotaError` interno re-levantado sin envolver (D9)
- [x] 4.8 Documentar el gotcha de `asyncio.run` dentro de un event loop y el de
      naming (`import edge_tts` es absoluto, no se sombrea)

## Phase 5: Caché por bloque de texto (Requisitos 5, 6 y 8, D7/D11)

- [x] 5.1 `src/kota/core/rutas.py`: `carpeta_de_cache_de_voz(carpeta_del_proyecto)`
      → `carpeta / "audio" / "voz"`, pura, documentando por qué recibe un `Path`
      y no un id (D11)
- [x] 5.2 `src/kota/providers/cache.py`: `clave_de_bloque(texto, identificador)`
      con SHA1 truncado a 16 y `usedforsecurity=False`
- [x] 5.3 `sintetizar_con_cache(proveedor, texto, *, carpeta_del_proyecto)`:
      audio `<clave><extension>` + metadatos `<clave>.json`, hit solo si existen
      los dos y el JSON valida
- [x] 5.4 Metadatos con `duracion` + `palabras` (y `texto` / `identificador` en
      claro, solo para inspección humana), escritos con
      `escribir_json_atomico`
- [x] 5.5 Metadatos corruptos o inválidos → `warning` + re-síntesis, nunca
      excepción
- [x] 5.6 Ningún nombre ni docstring del módulo menciona "escena" (Requisito 6)

## Phase 6: Tests

- [x] 6.1 `tests/test_proveedor_de_voz_base.py`: conformidad del falso con el
      ABC, subclase incompleta → `TypeError`, validación de los dos modelos,
      `palabras=[]` rechazado, texto vacío → `texto_de_voz_vacio`
- [x] 6.2 `tests/test_proveedor_de_voz_falso.py`: WAV abrible con `wave` y
      duración correcta, proporcionalidad, modo con y sin tiempos, determinismo,
      contador `llamadas`, `identificador` sensible a los parámetros
- [x] 6.3 `tests/test_proveedor_de_voz_edge.py`: doble del módulo; argumentos de
      `Communicate` incluido `boundary`; fallback por `TypeError`; bytes de audio
      escritos; tiempos desde offsets; sin `WordBoundary` → `palabras is None`;
      puntuación equivalente a los casos congelados del boceto; guard de palabra
      vacía; errores (`voz_no_disponible`, `voz_sin_audio`,
      `edge_tts_no_instalado`)
- [x] 6.4 `tests/test_cache_de_voz.py`: segunda llamada no sintetiza; texto
      distinto sí; parámetros distintos sí; `None` sobrevive el round-trip;
      metadatos corruptos → warning + re-síntesis; audio borrado → re-síntesis;
      ubicación bajo `audio/voz`; el módulo no dice "escena"
- [x] 6.5 `tests/test_tiempos_de_voz.py`: casos de sílabas del Requisito 7,
      tokens sin vocales, reparto contiguo y anclado, pausa por puntuación,
      `"guion"` vs `"área"`
- [x] 6.6 `tests/test_rutas.py`: `carpeta_de_cache_de_voz` devuelve
      `audio/voz` y no crea nada en disco
- [x] 6.7 `tests/test_import_smoke.py`: extender el guard de ciclos a
      `kota.providers` (qué módulos de `kota` puede importar cada proveedor)

## Phase 7: Verificación transversal

- [x] 7.1 Ningún test nuevo hace red ni necesita `edge-tts` instalada
- [x] 7.2 Ningún test nuevo toca la raíz de datos real (los que necesitan
      carpeta de proyecto usan `tmp_path` o `kota_datos_tmp`)
- [x] 7.3 `tests/caracterizacion_boceto/` sin modificar y nada bajo
      `~/videofacil` tocado (confirmar con `git status`)
- [x] 7.4 `src/kota/core/` sin cambios salvo la función nueva de `rutas.py`
- [x] 7.5 `ruff check .` en verde
- [x] 7.6 `ruff format --check .` en verde
- [x] 7.7 `pytest -q` en verde, con los 236 tests previos incluidos

## Phase 8: Cierre

- [x] 8.1 Commit con mensaje descriptivo (sin `PLAN.md`, que tiene cambios
      ajenos a este change)
- [x] 8.2 Persistir la decisión central (D1) y los gotchas del port en engram
- [x] 8.3 Marcar este checklist como completo
