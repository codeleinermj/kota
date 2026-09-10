# Proposal: Bootstrap del repositorio Kota

## Intent

`Desktop\kota` solo tiene `PLAN.md` y `vd.md`: sin git, paquete, lint ni tests, ningún change posterior se puede verificar ni revertir. Crítico: el `.gitignore` va **antes** del primer commit — `config.json` guardará una clave de Azure y no debe entrar nunca a la historia de git.

## Scope

### In Scope
- `git init` → `.gitignore` → primer commit (ese orden)
- `pyproject.toml`: metadata `kota`, `requires-python=">=3.12"`, src-layout, `[tool.ruff]`, `[tool.pytest.ini_options]`
- ruff y pytest como dev deps con tope superior; `dependencies = []`
- Esqueleto `src/kota/{core,estilos,providers,api,web}/__init__.py` + `tests/` con smoke de importación
- `LICENSE` MIT, `README.md` de una pantalla
- `vd.md` → `docs/boceto-v0.1.md`

### Out of Scope
- Flask, Pydantic, imageio-ffmpeg, toda dep de runtime
- `ci-minima`, `logging-y-errores-tipados`, `arnes-de-tests`
- Lógica de dominio, remoto en GitHub, NOTICE (Fase 5)
- Tocar `~/videofacil` (solo lectura)

## Capabilities

### New Capabilities
- `repo-andamiaje`: estructura del repo, higiene de git, configuración de ruff/pytest, licencia y docs base.

### Modified Capabilities
- None (no hay specs previas)

## Approach

Decisiones abiertas, resueltas acá:

| Tema | Decisión | Por qué |
|---|---|---|
| `PLAN.md` | En la raíz | Mapa vivo que consulta cada change; `docs/` guarda lo congelado |
| `.gitignore` | Python (`__pycache__/`, `.venv/`, `*.egg-info/`, `build/`, `dist/`, `.pytest_cache/`, `.ruff_cache/`) + datos (`proyectos/`, media de salida) + secretos (`config.json`, `.env`, `*.key`) + OS/editor | §9 del plan: `config.json` y `proyectos/` nunca en la historia |
| `pyproject.toml` | Solo metadata + ruff + pytest | No declarar lo que todavía no se usa |
| `README.md` | Sí, ahora | Evita un repo ilegible; el público llega en Fase 5 |

Secuencia: `.gitignore` → `git status` sin secretos ni datos → `git add` → un commit inicial.

## Affected Areas

| Área | Impacto | Descripción |
|---|---|---|
| `.gitignore`, `.git/` | New | Repo e higiene de versionado |
| `pyproject.toml` | New | Paquete, ruff, pytest |
| `src/kota/**`, `tests/` | New | Esqueleto de paquetes |
| `LICENSE`, `README.md` | New | MIT + entrada mínima |
| `vd.md` → `docs/boceto-v0.1.md` | Moved | Boceto congelado |

## Risks

| Riesgo | Prob. | Mitigación |
|---|---|---|
| Secreto o dato de usuario en el primer commit | Med | `.gitignore` antes de `git add`; revisar `git status` y `git ls-files` |
| La carpeta de datos cambia de nombre en `core-proyecto-y-esquema` | Med | Raíz de datos configurable fuera del repo; ampliar el ignore ahí |
| ruff/pytest rompen con una versión nueva | Low | Tope superior de versión |

## Rollback Plan

Es el primer commit: borrar `.git/` y los archivos nuevos, y renombrar `docs/boceto-v0.1.md` a `vd.md`, deja el directorio como estaba. Contenido de `PLAN.md` y `vd.md` intacto; nada instalado global.

## Dependencies

Python 3.13 y git en la máquina; `uv` recomendado. `grabar-fricciones-reales` no bloquea.

## Success Criteria

- [ ] Un solo commit y `git ls-files` sin `config.json`, `proyectos/` ni claves
- [ ] `uv sync` (o `pip install -e .`) y `python -c "import kota"` pasan
- [ ] `ruff check .` y `ruff format --check .` en verde
- [ ] `pytest` recoge y pasa al menos un test
- [ ] `docs/boceto-v0.1.md` existe, `vd.md` no, `PLAN.md` en la raíz
- [ ] `LICENSE` MIT y `README.md` presentes
