# Kota

Editor automático de video doodle: a partir de un guion y unas imágenes, produce un MP4.

> **Estado: en construcción.** Este repo todavía no tiene nada ejecutable — solo el
> andamiaje (paquete, lint, tests, licencia). El roadmap completo está en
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

Todavía no hay CLI ni servidor. Por ahora solo se verifica que el paquete importa:

```bash
python -c "import kota"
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
