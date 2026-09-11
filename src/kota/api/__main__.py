"""Levanta el asistente web de Kota: ``python -m kota.api``.

Change ``ui-asistente``
--------------------------------------------------------------------------------
Es el servidor de *desarrollo* de Flask (``Flask.run``), suficiente para uso
personal en ``localhost`` — no hay todavía (ni lo pide este change) un
despliegue con un servidor WSGI de producción (gunicorn/waitress). Corre con
``threaded=True`` a propósito: el servidor de desarrollo de Flask es
mono-hilo por defecto, y ``GET /api/proyectos/<id>/progreso`` mantiene la
conexión abierta mientras dura el render (*Server-Sent Events*) — sin
``threaded=True``, esa conexión abierta bloquearía cualquier otro request
(incluido ``POST /cancelar`` del mismo render) hasta que el SSE termine.
"""

from __future__ import annotations

import argparse
from collections.abc import Sequence

from kota.api.app import crear_app

HOST_POR_DEFECTO = "127.0.0.1"
PUERTO_POR_DEFECTO = 5000


def construir_analizador() -> argparse.ArgumentParser:
    analizador = argparse.ArgumentParser(
        prog="python -m kota.api",
        description="Levanta el asistente web de Kota (servidor de desarrollo de Flask).",
    )
    analizador.add_argument(
        "--host",
        default=HOST_POR_DEFECTO,
        help=f"Interfaz donde escuchar (por defecto: {HOST_POR_DEFECTO}).",
    )
    analizador.add_argument(
        "--puerto",
        type=int,
        default=PUERTO_POR_DEFECTO,
        help=f"Puerto (por defecto: {PUERTO_POR_DEFECTO}).",
    )
    analizador.add_argument(
        "--debug", action="store_true", help="Recarga automática y traceback en el navegador."
    )
    return analizador


def main(argv: Sequence[str] | None = None) -> int:
    argumentos = construir_analizador().parse_args(argv)
    app = crear_app()
    app.run(host=argumentos.host, port=argumentos.puerto, debug=argumentos.debug, threaded=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
