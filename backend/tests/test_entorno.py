"""Comprueba que el entorno tiene las versiones de las que depende el cálculo.

Si alguien instala otras versiones, estos tests avisan antes de que cambien
los resultados sin que nadie lo note.
"""

import pyproj
import shapely


def test_shapely_2_con_transform_vectorizado():
    # El plan (A-5) usa shapely.transform, que solo existe en shapely 2.
    assert shapely.__version__ == "2.2.0"
    assert callable(shapely.transform)


def test_pyproj_fijado():
    assert pyproj.__version__ == "3.8.0"


def test_proj_sin_red():
    # Los tests no deben depender de la red: PROJ no debe descargar rejillas.
    assert pyproj.network.is_network_enabled() is False
