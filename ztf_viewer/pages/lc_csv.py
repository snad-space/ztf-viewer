"""CSV download routes.

Registration order matters here: routes are matched in the order they are registered, first
match wins, so the specific catalog routes must be registered before the generic
`/{dr}/csv/{oid}` one.
"""

import asyncio
from io import StringIO

import pandas as pd
from fastapi import Request

from ztf_viewer.app import app
from ztf_viewer.catalogs import find_ztf_oid
from ztf_viewer.catalogs.conesearch import (
    FINK_LSST_QUERY,
    FINK_ZTF_QUERY,
    GAIA_DR4_EPOCH_PHOTOMETRY,
    MACHO_QUERY,
    PANSTARRS_DR2_QUERY,
    SKYMAPPER_DR4_QUERY,
    TESS_QUERY,
    ZUBERCAL_QUERY,
)
from ztf_viewer.catalogs.ztf_ref import ztf_ref
from ztf_viewer.csv_render import dfs_to_csv
from ztf_viewer.exceptions import CatalogUnavailable, NotFound
from ztf_viewer.lc_data.external import lc_search_radius_arcsec
from ztf_viewer.procpool import run_in_process
from ztf_viewer.web import csv_response, error_response, query_args


async def _get_oid_df(oid, dr, min_mjd, max_mjd):
    lc, meta, ref_result = await asyncio.gather(
        find_ztf_oid.get_lc(oid, dr, min_mjd=min_mjd, max_mjd=max_mjd),
        find_ztf_oid.get_meta(oid, dr),
        ztf_ref.get(oid, dr),
        return_exceptions=True,
    )
    if isinstance(lc, BaseException):
        raise lc
    if isinstance(meta, BaseException):
        raise meta
    if lc is None:
        raise NotFound
    oid_df = pd.DataFrame.from_records(lc)
    oid_df["oid"] = oid
    oid_df["filter"] = meta["filter"]

    if isinstance(ref_result, BaseException):
        if not isinstance(ref_result, (NotFound, CatalogUnavailable)):
            raise ref_result
        oid_df["ref"] = [None] * oid_df.shape[0]
        oid_df["ref_err"] = [None] * oid_df.shape[0]
    else:
        oid_df["ref"] = ref_result["mag"] + ref_result["magzp"]
        oid_df["ref_err"] = ref_result["sigmag"]

    return oid_df


async def get_csv(dr, oids, min_mjd=None, max_mjd=None):
    dfs = await asyncio.gather(*(_get_oid_df(oid, dr, min_mjd, max_mjd) for oid in oids))
    return await run_in_process(dfs_to_csv, dfs)


def _lc_to_csv_response(lc, filename):
    """Convert a list-of-dicts light curve to a CSV response."""
    if not lc:
        return error_response("", 404)
    df = pd.DataFrame.from_records(lc)
    df.sort_values(by="mjd", inplace=True)
    string_io = StringIO()
    df.to_csv(string_io, index=False)
    return csv_response(string_io.getvalue(), filename=filename)


@app.server.api_route("/panstarrs/csv/{obj_id}")
async def response_panstarrs_csv(obj_id: int):
    """Download Pan-STARRS DR2 light curve for a given objID as CSV."""
    try:
        lc = await PANSTARRS_DR2_QUERY.light_curve(id=None, row={"objID": obj_id})
    except NotFound, CatalogUnavailable:
        return error_response("", 404)
    return _lc_to_csv_response(lc, f"panstarrs_{obj_id}.csv")


@app.server.api_route("/gaia/csv/{source_id}")
async def response_gaia_csv(source_id: int):
    """Download Gaia DR4 epoch photometry for a given Source ID as CSV."""
    try:
        lc = await GAIA_DR4_EPOCH_PHOTOMETRY.light_curve(id=source_id)
    except NotFound, CatalogUnavailable:
        return error_response("", 404)
    return _lc_to_csv_response(lc, f"gaia_{source_id}.csv")


@app.server.api_route("/fink-ztf/csv/{object_id}")
async def response_fink_ztf_csv(object_id: str):
    """Download Fink/ZTF alert light curve, apparent magnitudes, for a given ZTF object ID as CSV."""
    try:
        lc = await FINK_ZTF_QUERY.light_curve(id=object_id)
    except NotFound, CatalogUnavailable:
        return error_response("", 404)
    return _lc_to_csv_response(lc, f"fink_ztf_{object_id}.csv")


@app.server.api_route("/fink-lsst/csv/{dia_object_id}")
async def response_fink_lsst_csv(dia_object_id: int):
    """Download Fink/LSST alert light curve, apparent magnitudes, for a given diaObjectId as CSV."""
    try:
        lc = await FINK_LSST_QUERY.light_curve(id=dia_object_id)
    except NotFound, CatalogUnavailable:
        return error_response("", 404)
    return _lc_to_csv_response(lc, f"fink_lsst_{dia_object_id}.csv")


async def _hats_csv_response(query, name, dr, oid):
    """A HATS light curve as CSV, keyed by the ZTF object it was found for.

    hats-api has no lookup by catalog id -- without a region a query scans the whole catalog,
    and Zubercal is several TB -- so this repeats the cone search the plot already cached.
    """
    try:
        ra, dec = await find_ztf_oid.get_coord(oid, dr)
        row = await query.find_closest(ra, dec, lc_search_radius_arcsec(name))
        lc = query.light_curve(row[query.id_column], row=row)
    except NotFound, CatalogUnavailable:
        return error_response("", 404)
    return _lc_to_csv_response(lc, f"{name}_{row[query.id_column]}.csv")


@app.server.api_route("/zubercal/csv/{dr}/{oid}")
async def response_zubercal_csv(dr: str, oid: int):
    """Download the Zubercal DR20 light curve closest to a ZTF object as CSV."""
    return await _hats_csv_response(ZUBERCAL_QUERY, "zubercal", dr, oid)


@app.server.api_route("/tess/csv/{dr}/{oid}")
async def response_tess_csv(dr: str, oid: int):
    """Download the longest TESS light curve near a ZTF object as CSV."""
    return await _hats_csv_response(TESS_QUERY, "tess", dr, oid)


@app.server.api_route("/skymapper/csv/{dr}/{oid}")
async def response_skymapper_csv(dr: str, oid: int):
    """Download the SkyMapper DR4 light curve closest to a ZTF object as CSV."""
    return await _hats_csv_response(SKYMAPPER_DR4_QUERY, "skymapper", dr, oid)


@app.server.api_route("/macho/csv/{dr}/{oid}")
async def response_macho_csv(dr: str, oid: int):
    """Download the MACHO light curve closest to a ZTF object as CSV."""
    return await _hats_csv_response(MACHO_QUERY, "macho", dr, oid)


# Keep last: `oid` is an int, so this also matches the catalog routes above.
@app.server.api_route("/{dr}/csv/{oid}")
async def response_csv(dr: str, oid: int, request: Request):
    args = query_args(request)

    try:
        other_oids = set(map(int, args.getlist("other_oid")))
    except ValueError:
        return error_response("other_oid query parameter must be an integer", 400)
    oids = set.union({oid}, other_oids)

    min_mjd = args.get("min_mjd", None)
    if min_mjd is not None:
        try:
            min_mjd = float(min_mjd)
        except ValueError:
            return error_response("min_mjd query parameter must be a float", 400)

    max_mjd = args.get("max_mjd", None)
    if max_mjd is not None:
        try:
            max_mjd = float(max_mjd)
        except ValueError:
            return error_response("max_mjd query parameter must be a float", 400)

    try:
        csv = await get_csv(dr, oids, min_mjd=min_mjd, max_mjd=max_mjd)
    except NotFound:
        return error_response("", 404)
    return csv_response(csv, filename=f"{oid}.csv")
