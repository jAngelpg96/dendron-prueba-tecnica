"""Tests de los repositorios. Los mismos para memoria y PostgreSQL.

Los de PostgreSQL solo se ejecutan con TEST_DATABASE_URL, que debe apuntar a
una base de datos DESECHABLE: cada test vacía la tabla fincas. Por ejemplo, con
los contenedores levantados:

    docker compose -f docker-compose.yml -f docker-compose.db-local.yml up -d
    docker compose exec db createdb -U fincas fincas_test
    TEST_DATABASE_URL=postgresql://fincas:fincas@127.0.0.1:55432/fincas_test pytest

Use 127.0.0.1 y no «localhost»: en Windows, «localhost» se resuelve primero a ::1
y el contenedor solo escucha en IPv4 (la conexión se queda esperando).
"""

import os

import pytest

from app.repositorio import (
    RepositorioMemoria,
    RepositorioPostgres,
    repositorio_desde_entorno,
)

URL_TEST = os.environ.get("TEST_DATABASE_URL", "").strip()


def _postgres():
    import psycopg

    repo = RepositorioPostgres(URL_TEST, espera_s=5)
    with psycopg.connect(URL_TEST) as conexion:
        conexion.execute("TRUNCATE fincas RESTART IDENTITY")
    return repo


@pytest.fixture(
    params=[
        "memoria",
        pytest.param(
            "postgres",
            marks=pytest.mark.skipif(not URL_TEST, reason="sin TEST_DATABASE_URL"),
        ),
    ]
)
def repo(request):
    return RepositorioMemoria() if request.param == "memoria" else _postgres()


FINCA = {
    "nombre": "Los Pinarejos",
    "superficie_ha": 13.6089,
    "parcelas": [{"refcat": "16255A50900041", "ha_dentro": 2.7669, "pct_finca": 20.33, "pct_parcela": 56.26}],
    "capas": [{"capa": "catastro", "estado": "ok", "motivo": None, "detalle": "19 parcelas"}],
    "geojson": {"type": "Polygon", "coordinates": [[[-2.08, 40.25], [-2.07, 40.25], [-2.07, 40.26], [-2.08, 40.25]]]},
}


def test_guardar_y_obtener(repo):
    guardada = repo.guardar(FINCA)
    assert guardada == {"id": guardada["id"], **FINCA}
    leida = repo.obtener(guardada["id"])
    assert leida == guardada
    assert list(leida) == ["id", *FINCA]  # se conserva el orden de las claves


def test_listar_en_orden_de_id(repo):
    a = repo.guardar(FINCA)
    b = repo.guardar({**FINCA, "nombre": "Otra", "superficie_ha": 1.5})
    assert repo.listar() == [
        {"id": a["id"], "nombre": "Los Pinarejos", "superficie_ha": 13.6089},
        {"id": b["id"], "nombre": "Otra", "superficie_ha": 1.5},
    ]


@pytest.mark.parametrize("id_finca", [999, 0, -1, 2**63, 10**30])
def test_obtener_lo_que_no_existe_da_none(repo, id_finca):
    assert repo.obtener(id_finca) is None


def test_sin_database_url_usa_memoria(monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    assert isinstance(repositorio_desde_entorno(), RepositorioMemoria)
