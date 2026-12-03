"""Paso que une la capa del Catastro con el cruce de geo.py (F2-12, A2-1).

catastro.py no conoce la finca: devuelve las parcelas no válidas tal cual, sin
reparar. Aquí se decide qué hacer con ellas:

- Si alguna parcela no válida toca la finca → capa «fallida»: no se puede
  calcular bien qué parte de la finca ocupa, y repararla cambiaría la superficie.
- Salvo si su superficie oficial (``areaValue``) es 0: es un resto degenerado
  (p. ej. 7445401WK7574N, ~2 m) que no ocupa nada de la finca → se ignora y se
  anota en ``detalle``. Con ``areaValue`` > 0 sigue dando «fallida».
- Si no la toca → se ignora (no afecta al resultado) y se anota en ``detalle``.

Una «fallida» de aquí lleva ``origen`` = ORIGEN_ANALISIS: el Catastro ha
respondido bien, pero el análisis no se ha podido completar.

Cualquier error de geometría en el cruce también acaba en «fallida»: nunca se
propaga una excepción hacia la API (R2-09).
"""

from __future__ import annotations

import shapely
from pyproj.exceptions import ProjError
from shapely.errors import ShapelyError
from shapely.geometry.base import BaseGeometry

from app.catastro import (
    FALLIDA,
    OK,
    ORIGEN_ANALISIS,
    ParcelaCatastro,
    ResultadoCapa,
    consultar_bbox,
)
from app.geo import ParcelaInvalida, ResultadoCruce, cruzar_parcelas

MOTIVO_SIN_CRUCES = (
    "El Catastro tiene parcelas en los alrededores, pero ninguna dentro del límite de "
    "la finca. Puede pasar si la finca está en una zona que el Catastro no divide en "
    "parcelas, como un camino o un río."
)

MOTIVO_ERROR_CRUCE = (
    "No se ha podido calcular qué parte de la finca ocupa cada parcela del Catastro. "
    "Inténtelo más tarde o revise el límite de la finca."
)


def _toca(finca: BaseGeometry, parcela: BaseGeometry) -> bool:
    """¿La parcela toca la finca? Sobre la geometría tal cual, sin repararla.

    Si GEOS no puede evaluarlo con una geometría no válida, se considera que la
    toca: es lo prudente (mejor «fallida» que un resultado incorrecto).
    """
    try:
        return bool(shapely.intersects(finca, parcela))
    except ShapelyError:
        return True


def _motivo_parcelas_mal_dibujadas(refcats: list[str]) -> str:
    if len(refcats) == 1:
        sujeto = f"la parcela {refcats[0]}"
    else:
        sujeto = "las parcelas " + ", ".join(refcats[:-1]) + f" y {refcats[-1]}"
    return (
        f"El Catastro tiene mal dibujado el límite de {sujeto}, que toca la finca "
        "(el límite se corta a sí mismo). Por eso no se puede calcular qué parte de la "
        "finca ocupa cada parcela. Es un problema de los datos del Catastro, no de la finca."
    )


def _detalle_no_validas(parcelas: list[ParcelaCatastro]) -> str:
    return "; ".join(f"{p.refcat}: {p.motivo_no_valida}" for p in parcelas)


def _unir(*partes: str | None) -> str | None:
    texto = " | ".join(p for p in partes if p)
    return texto or None


def analizar_catastro(finca: BaseGeometry) -> tuple[ResultadoCapa, ResultadoCruce | None]:
    """Consulta el Catastro para la finca y cruza sus parcelas (F2-12).

    ``finca`` en EPSG:4258 (lon, lat), ya validada (geo.preparar_finca).
    Devuelve la capa y, solo si es ok, el resultado del cruce. Nunca lanza por
    fallos del servicio ni por errores de geometría de las parcelas.
    """
    return analizar_capa(finca, consultar_bbox(finca))


def analizar_capa(
    finca: BaseGeometry, capa: ResultadoCapa
) -> tuple[ResultadoCapa, ResultadoCruce | None]:
    """Igual que analizar_catastro, con la capa ya obtenida (de la red o de un fichero).

    La usa también la Parte A en modo --offline, con las respuestas guardadas.
    """
    if capa.estado != OK:
        return capa, None

    no_validas = [p for p in capa.parcelas if not p.valida]
    tocan_todas = [p for p in no_validas if _toca(finca, p.geometria)]
    # Superficie oficial 0: resto degenerado que no ocupa nada de la finca.
    tocan_sin_superficie = [p for p in tocan_todas if p.area_catastro_m2 == 0]
    tocan = [p for p in tocan_todas if p.area_catastro_m2 != 0]
    if tocan:
        return (
            ResultadoCapa(
                FALLIDA,
                _motivo_parcelas_mal_dibujadas([p.refcat for p in tocan]),
                (),
                _unir("Parcelas no válidas que tocan la finca: " + _detalle_no_validas(tocan)),
                ORIGEN_ANALISIS,
            ),
            None,
        )

    validas = [p for p in capa.parcelas if p.valida]
    try:
        cruce = cruzar_parcelas(finca, [(p.refcat, p.geometria) for p in validas])
    except (ParcelaInvalida, ShapelyError, ProjError, ValueError) as error:
        return (
            ResultadoCapa(
                FALLIDA,
                MOTIVO_ERROR_CRUCE,
                (),
                f"{type(error).__name__}: {error}",
                ORIGEN_ANALISIS,
            ),
            None,
        )

    no_tocan = [p for p in no_validas if p not in tocan_sin_superficie]
    ignoradas = _unir(
        "Ignoradas por no válidas y con superficie 0 en el Catastro (tocan la finca): "
        + _detalle_no_validas(tocan_sin_superficie)
        if tocan_sin_superficie
        else None,
        "Ignoradas por no válidas y no tocar la finca: " + _detalle_no_validas(no_tocan)
        if no_tocan
        else None,
    )
    # Estado ok: la respuesta del Catastro es correcta. Si no se cruza ninguna
    # parcela, se explica en el motivo (sin_cubrir_m2 = superficie de la finca).
    motivo = None if cruce.cruces else MOTIVO_SIN_CRUCES
    return ResultadoCapa(OK, motivo, capa.parcelas, _unir(capa.detalle, ignoradas)), cruce
