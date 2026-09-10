# Tasks: Bootstrap del repositorio Kota

## Phase 1: Git Init & Gitignore (debe preceder cualquier staging)

- [x] 1.1 Correr `git init` en `~/Desktop/kota`
- [x] 1.2 Crear `.gitignore` en la raíz con las 4 familias: Python (`__pycache__/`, `.venv/`, `*.egg-info/`, `build/`, `dist/`, `.pytest_cache/`, `.ruff_cache/`), datos de usuario (`proyectos/`, media de salida), secretos (`config.json`, `.env`, `*.key`), SO/editor (`.DS_Store`, `Thumbs.db`, `.vscode/`, `.idea/`)

## Phase 2: Esqueleto de paquete (`src/kota`)

- [x] 2.1 Crear `src/kota/__init__.py` (vacío o con docstring)
- [x] 2.2 Crear `src/kota/core/__init__.py` (solo docstring, sin lógica de dominio)
- [x] 2.3 Crear `src/kota/estilos/__init__.py`
- [x] 2.4 Crear `src/kota/providers/__init__.py`
- [x] 2.5 Crear `src/kota/api/__init__.py`
- [x] 2.6 Crear `src/kota/web/__init__.py`
- [x] 2.7 Crear `tests/test_import_smoke.py` con un test que haga `import kota` y no falle

## Phase 3: `pyproject.toml`

- [x] 3.1 Agregar `[project]`: `name = "kota"`, `requires-python = ">=3.12"`, `dependencies = []`
- [x] 3.2 Agregar `[build-system]` + config de src-layout (setuptools o hatchling, paquete en `src/kota`)
- [x] 3.3 Agregar grupo dev en `[project.optional-dependencies]`: `ruff` y `pytest` con tope superior de versión
- [x] 3.4 Agregar sección `[tool.ruff]`
- [x] 3.5 Agregar sección `[tool.pytest.ini_options]` (`testpaths = ["tests"]`)

## Phase 4: Docs y licencia

- [x] 4.1 Crear `LICENSE` en la raíz con el texto MIT canónico completo, año 2026, titular Leiner
- [x] 4.2 Crear `README.md` de una pantalla: nombre, una línea de descripción, sección de instalación/uso (puede remitir a `PLAN.md`)
- [x] 4.3 Crear `docs/boceto-v0.1.md` con el contenido exacto de `vd.md` (copia íntegra, sin editar)
- [x] 4.4 Diff `vd.md` vs `docs/boceto-v0.1.md` para confirmar contenido idéntico, luego borrar `vd.md` de la raíz

## Phase 5: Verificación de tooling (pre-commit)

- [x] 5.1 Correr `uv sync` (o `pip install -e .`) y confirmar que termina sin error
- [x] 5.2 Correr `python -c "import kota"` y confirmar que no falla
- [x] 5.3 Correr `ruff check .` y confirmar código de salida 0
- [x] 5.4 Correr `ruff format --check .` y confirmar código de salida 0
- [x] 5.5 Correr `pytest` y confirmar que el smoke test pasa (sin traceback de configuración)

## Phase 6: Stage, verificar sin fugas, commit

- [x] 6.1 Correr `git status` y confirmar que no aparecen `config.json`, `.env`, `*.key` ni `proyectos/` entre lo no trackeado a agregar
- [x] 6.2 Correr `git add -A`
- [x] 6.3 Correr `git ls-files` y confirmar que ningún path coincide con las 4 familias ignoradas; cruzar con `git check-ignore -v` sobre un path de muestra por familia
- [x] 6.4 Crear el commit inicial (único commit) con mensaje que describa el bootstrap
- [x] 6.5 Correr `git status` tras el commit y confirmar working tree limpio

## Notas de implementación

- **Orden en Phase 1**: se creó `.gitignore` (1.2) *antes* de `git init` (1.1). Invariante
  de la spec (`.gitignore` en disco antes de cualquier staging) se cumple con margen extra.
- **Backend de build**: hatchling (`>=1.27`, por PEP 639 `license`/`license-files`).
- **Entorno**: `uv venv --python 3.13` (CPython 3.13.13) + `uv pip install -e ".[dev]"`;
  instalados ruff 0.16.7 y pytest 8.4.2. Nada global, nada de runtime.
- **`*.ass` / `*.srt` NO se ignoran globalmente**: pueden ser plantillas de estilo o fixtures
  versionables; los subtítulos generados caen bajo `proyectos/`, ya ignorado.
- **Smoke test**: 2 tests (import de `kota` + import de los 5 subpaquetes), ambos en verde.
