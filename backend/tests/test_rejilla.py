"""T-35: la rejilla oficial del IGN tiene que estar en el repositorio y ser la esperada."""

import hashlib
from pathlib import Path

REJILLA = Path(__file__).resolve().parents[1] / "app" / "proj_data" / "es_ign_SPED2ETV2.tif"
SHA256_ESPERADO = "61896f5d74bdc7c1d5850839ae743b08e19f9a627e8febb4ac93353ded835961"


def test_rejilla_ign_esta_en_el_repo_y_no_ha_cambiado():
    assert REJILLA.is_file(), f"Falta la rejilla oficial del IGN en {REJILLA}"
    assert hashlib.sha256(REJILLA.read_bytes()).hexdigest() == SHA256_ESPERADO
