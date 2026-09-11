# Kota

Editor automático de video doodle: a partir de un guion y unas imágenes, produce un MP4.

> **Estado: en construcción.** Ya hay un asistente web funcional (Fase 2) y un
> `kota render` por CLI (Fase 1); falta el estilo doodle final (Fase 3) y el
> empaquetado para distribución (Fase 5). El roadmap completo está en
> [`PLAN.md`](PLAN.md) y el boceto original en [`docs/boceto-v0.1.md`](docs/boceto-v0.1.md).

## Instalación

Requiere Python >= 3.12 (se desarrolla con 3.13).

```bash
# con uv (recomendado)
uv venv --python 3.13
uv pip install -e ".[dev]"

# o con pip
python -m venv .venv
.venv\Scripts\activate        # Windows;  source .venv/bin/activate en Linux/macOS
pip install -e ".[dev]"
```

## Uso

### Usuario final (Windows, sin Python instalado)

Descargá el repo y hacé doble clic en **`Iniciar.bat`**: instala `uv` si hace
falta, instala las dependencias, levanta el asistente web en `localhost` y
abre el navegador solo. Cerrá la ventana para apagar el servidor.

### Desarrollo (CLI)

```bash
# asistente web (Flask, en 127.0.0.1:5000)
uv run python -m kota.api

# o por línea de comandos, sin interfaz
uv run kota render <carpeta-del-proyecto>
```

## Desarrollo

```bash
ruff check .            # lint
ruff format --check .   # formato
pytest                  # tests
```

## Estructura

```
src/kota/
  core/        # dominio: proyecto, esquema, pipeline de render
  estilos/     # presets declarativos de estilo
  providers/   # TTS, imágenes, encoding
  api/         # capa HTTP (Flask + SSE)
  web/         # assets y plantillas
tests/         # pytest
docs/          # documentos congelados
openspec/      # specs y changes (SDD)
```

## Licencia

[MIT](LICENSE) — Copyright (c) 2026 Leiner.
