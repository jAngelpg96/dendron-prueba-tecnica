"""Punto de entrada de la API: uvicorn app.main:app.

Elige el repositorio según el entorno (DATABASE_URL → PostgreSQL; si no, memoria).
"""

import logging

from app.api import crear_app
from app.repositorio import repositorio_desde_entorno

logging.basicConfig(level=logging.INFO)

app = crear_app(repositorio_desde_entorno())
