# Kota

Convierte un **guion** + **imágenes/videos** en un **video editado y sincronizado
automáticamente**, estilo doodle.

Kota nunca genera guion ni imágenes — eso lo hacés vos en otro lado (GPT para
el guion, Google Flow u otra herramienta para las imágenes). Kota solo edita
y sincroniza lo que ya generaste. El roadmap completo está en [PLAN.md](PLAN.md).

## Poner Kota a funcionar en tu PC

### 1. Requisitos

- [Git](https://git-scm.com/downloads)
- [Python 3.12 o más nuevo](https://www.python.org/downloads/)
- Que te hayan invitado como colaborador del repo en GitHub

No hace falta instalar FFmpeg a mano: si Kota no encuentra uno en tu sistema,
usa uno propio que se instala solo.

### 2. Clonar el repo

```bash
git clone https://github.com/codeleinermj/kota.git
cd kota
```

### 3. Instalar las dependencias

Kota usa [`uv`](https://docs.astral.sh/uv/) para manejar Python y las
dependencias — si no lo tenés, instalalo primero (un comando, está en esa
página). Después:

```bash
uv sync --extra dev --extra voz-edge
```

### 4. Confirmar que quedó todo bien

```bash
uv run pytest --ignore=tests/caracterizacion_boceto
```

Si termina en verde, ya tenés todo lo que hace falta.

### 5. Levantar el asistente web

```bash
uv run python -m kota.api
```

Abrí [http://127.0.0.1:5000](http://127.0.0.1:5000) en el navegador.

> **¿Solo querés usar Kota, sin tocar código?** En Windows, bajá el repo y
> hacé doble clic en `Iniciar.bat`: instala todo solo y abre el navegador.
> No necesitás ninguno de los pasos de arriba.

## Comandos del día a día

```bash
uv run ruff check .            # lint
uv run ruff format --check .   # formato
uv run pytest                  # tests (sin --ignore corre también la carpeta
                                # de caracterización, que se auto-salta si no
                                # tenés el boceto de referencia en tu PC)
```

```bash
uv run kota render <carpeta-del-proyecto>   # crear un video por CLI, sin el asistente web
```

## Cómo trabajamos en equipo

`main` es siempre la versión que funciona — nadie sube cambios ahí directamente.

1. Creá tu propia rama y trabajá ahí.
2. Pusheá la rama y abrí un Pull Request hacia `main` en GitHub.
3. GitHub corre los tests solo (`ruff` + `pytest`) y marca el PR con ✅ o ❌.
4. Con el ✅ y la aprobación, se mergea a `main`. Si está en ❌, se arregla
   antes de pedir que lo revisen.

## Estructura del proyecto

```
src/kota/
  core/        # dominio: proyecto, esquema, pipeline de render
  estilos/     # presets de edición (zoom, subtítulos, textura, sonido)
  providers/   # voz (TTS)
  api/         # servidor web (Flask)
  web/         # HTML/CSS/JS del asistente
  cli.py       # kota render / kota pedido
tests/         # pytest
docs/, PLAN.md # documentación y roadmap
```

## Licencia

[MIT](LICENSE) — Copyright (c) 2026 Leiner.
