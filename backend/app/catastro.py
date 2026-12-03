"""Cliente del WFS de parcelas del Catastro (ver docs/PLAN_FASE2.md).

Este commit solo construye las peticiones; el parseo del GML y los estados
ok / vacio / fallida llegan en los siguientes.

- La URL base sale de la variable de entorno CATASTRO_WFS_URL, leída en cada
  llamada (F2-01, D2-01), para que los tests y los revisores puedan cambiarla.
- Con EPSG::4258 el Catastro espera la latitud primero, también en el bbox
  (F2-02).
- La URL completa se construye aquí, como texto, y no con ``params=`` de httpx:
  httpx sustituiría la query que traiga CATASTRO_WFS_URL en vez de combinarla,
  y codificaría ``:`` y ``,`` (``%3A``, ``%2C``). Así la petición es idéntica,
  carácter a carácter, a las verificadas con P-01 a P-08.
"""

from __future__ import annotations

import math
import os
import re
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

URL_CATASTRO_POR_DEFECTO = "http://ovc.catastro.meh.es/INSPIRE/wfsCP.aspx"
"""Endpoint del enunciado (E:48). Se usa si CATASTRO_WFS_URL no está o está vacía."""

VARIABLE_URL = "CATASTRO_WFS_URL"

DECIMALES_BBOX = 8
"""8 decimales de grado ≈ 1 mm: más que suficiente y sin notación científica."""

# Referencia catastral: 14 caracteres (parcela) o 20 (inmueble), solo letras y
# dígitos (D2-07). Evita mandar texto arbitrario en la URL.
_PATRON_REFCAT = re.compile(r"^[0-9A-Z]{14}(?:[0-9A-Z]{6})?$")

# Caracteres que no se codifican en la query: los que llevan las URLs del
# enunciado y de las peticiones verificadas (EPSG::4258, cp:CadastralParcel,
# bbox con comas).
_SEGUROS_EN_QUERY = ":,"


class ReferenciaNoValida(ValueError):
    """La referencia catastral no tiene el formato esperado. El mensaje es para el usuario."""


def url_base() -> str:
    """URL del WFS: CATASTRO_WFS_URL si tiene valor; si no, la del enunciado (F2-01).

    Se lee en cada llamada, no al importar el módulo.
    """
    valor = os.environ.get(VARIABLE_URL, "").strip()
    return valor or URL_CATASTRO_POR_DEFECTO


def parametros_bbox(bbox: tuple[float, float, float, float]) -> dict[str, str]:
    """Parámetros de la consulta por rectángulo (F2-02, E:48).

    ``bbox`` es la tupla de ``geo.bbox_catastro``: (lat_min, lon_min, lat_max,
    lon_max), con la **latitud primero**, que es lo que espera el Catastro con
    EPSG::4258.
    """
    if len(bbox) != 4:
        raise ValueError(f"El rectángulo debe tener 4 valores y tiene {len(bbox)}.")
    lat_min, lon_min, lat_max, lon_max = (float(v) for v in bbox)
    if not all(math.isfinite(v) for v in (lat_min, lon_min, lat_max, lon_max)):
        raise ValueError(f"El rectángulo tiene valores no numéricos: {bbox}.")
    if not (-90 <= lat_min <= lat_max <= 90):
        raise ValueError(
            f"Latitudes fuera de rango o desordenadas: {lat_min}, {lat_max}."
        )
    if not (-180 <= lon_min <= lon_max <= 180):
        raise ValueError(f"Longitudes fuera de rango o desordenadas: {lon_min}, {lon_max}.")
    texto = ",".join(f"{v:.{DECIMALES_BBOX}f}" for v in (lat_min, lon_min, lat_max, lon_max))
    return {
        "service": "wfs",
        "version": "2",
        "request": "getfeature",
        "typenames": "cp:CadastralParcel",
        "srsname": "EPSG::4258",
        "bbox": texto,
    }


def normalizar_refcat(refcat: str) -> str:
    """Quita espacios de los extremos y pasa a mayúsculas; rechaza otros formatos (D2-07)."""
    if not isinstance(refcat, str):
        raise ReferenciaNoValida("Falta la referencia catastral.")
    normalizada = refcat.strip().upper()
    if not _PATRON_REFCAT.fullmatch(normalizada):
        raise ReferenciaNoValida(
            f"«{refcat}» no parece una referencia catastral: debe tener 14 o 20 "
            "letras y números, sin espacios ni otros signos."
        )
    return normalizada


def parametros_parcela(refcat: str) -> dict[str, str]:
    """Parámetros de la consulta de una parcela por referencia (F2-03, E:54).

    ``STOREDQUERIE_ID`` se escribe así, como en el enunciado.
    """
    return {
        "service": "wfs",
        "version": "2",
        "request": "getfeature",
        "STOREDQUERIE_ID": "GetParcel",
        "srsname": "EPSG::4258",
        "refcat": normalizar_refcat(refcat),
    }


def url_peticion(parametros: dict[str, str]) -> str:
    """URL completa: ``url_base()`` + ``parametros`` (D2-01).

    Si CATASTRO_WFS_URL ya trae una query, se conserva lo que no choca con
    nuestros parámetros; lo que coincide (sin distinguir mayúsculas, porque el
    WFS no las distingue en los nombres) lo sustituyen los nuestros, para que no
    haya parámetros duplicados.
    """
    partes = urlsplit(url_base())
    nuestros = {clave.lower() for clave in parametros}
    conservados = [
        (clave, valor)
        for clave, valor in parse_qsl(partes.query, keep_blank_values=True)
        if clave.lower() not in nuestros
    ]
    query = urlencode(conservados + list(parametros.items()), safe=_SEGUROS_EN_QUERY)
    return urlunsplit((partes.scheme, partes.netloc, partes.path, query, ""))
