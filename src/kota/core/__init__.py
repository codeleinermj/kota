"""Núcleo de dominio: proyecto, esquema, pipeline de render.

El pipeline de render en sí todavía no existe. Lo que sí hay, desde el
change `logging-y-errores-tipados`, es la infraestructura transversal que
va a usar el resto del núcleo: la jerarquía de excepciones tipadas
(`kota.core.errores`) y la configuración central de logging
(`kota.core.registro`).
"""
