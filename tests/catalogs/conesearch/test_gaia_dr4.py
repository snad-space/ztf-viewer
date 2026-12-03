"""Gaia DR4 epoch photometry: one row per source, each band of a transit an observation of its own."""

import numpy as np
import pytest
from astropy.coordinates import SkyCoord
from nested_pandas import NestedFrame

from ztf_viewer.catalogs.conesearch import GAIA_DR4_EPOCH_PHOTOMETRY
from ztf_viewer.catalogs.conesearch.gaia_dr4 import AB_ZP, AB_ZP_ERR, FLAG_COLUMNS

# A Galactic-plane field dense with epoch photometry
_RA = 280.0
_DEC = -5.0

_FLUX = 1000.0
_FLUX_ERROR = 10.0
_VEGA_MAG = 19.0
# 2010-01-01 TCB is MJD 55197 UTC, less the TCB-UTC offset of about a minute
_MJD0 = 55197.0 + 2000.0


def _source(source_id, ra, dec, *, n=2, **lightcurve):
    """A source with `n` transits clean in every band, any light-curve column overridable."""
    transits = {}
    for offset, b in enumerate(("g", "bp", "rp")):
        transits[f"{b}_obs_time"] = [2000.0 + i + 0.001 * offset for i in range(n)]
        transits[f"{b}_flux"] = [_FLUX] * n
        transits[f"{b}_flux_error"] = [_FLUX_ERROR] * n
        transits[f"{b}_mag"] = [_VEGA_MAG] * n
    transits |= {column: [0] * n for column in FLAG_COLUMNS}
    transits["g_n_obs"] = [9] * n
    return {"source_id": source_id, "ra": ra, "dec": dec} | transits | lightcurve


def _frame(sources):
    """The sources as the parquet answer is read back: transits in a nested column."""
    list_columns = [column for column in sources[0] if column not in ("source_id", "ra", "dec")]
    return NestedFrame.from_lists(
        NestedFrame.from_records(sources),
        base_columns=["source_id", "ra", "dec"],
        list_columns=list_columns,
        name="lightcurve",
    )


def _rows():
    return _frame([_source(1, 10.0, 20.0), _source(2, 10.0005, 20.0, n=1)])


@pytest.fixture(scope="module")
def query():
    """One instance for the module: the registry refuses a second query of a given name."""
    from ztf_viewer.catalogs.conesearch.gaia_dr4 import GaiaDr4EpochPhotometryQuery

    return GaiaDr4EpochPhotometryQuery("test-gaia-dr4")


async def _table(query, rows=None):
    rows = _rows() if rows is None else rows

    async def api_query_region(ra, dec, radius_arcsec):
        return rows

    query._api_query_region = api_query_region
    return await query._query_region(SkyCoord(10.0, 20.0, unit="deg"), "5.0s")


def _row(table, source_id):
    """The source's row. Row order is the packing's, not the catalog's, so never index by it."""
    return table[list(table["source_id"]).index(source_id)]


async def _light_curve(query, **lightcurve):
    table = await _table(query, _frame([_source(1, 10.0, 20.0, **lightcurve)]))
    return await query.light_curve(1, row=_row(table, 1))


def _first_transit_filters(light_curve):
    return [obs["filter"] for obs in light_curve if obs["mjd"] < _MJD0 + 0.5]


async def test_every_band_of_a_transit_is_an_observation(query):
    table = await _table(query)

    assert _row(table, 1)["n_obs"] == 6
    assert _row(table, 2)["n_obs"] == 3


async def test_magnitudes_are_ab_from_the_flux(query):
    """The archive's own magnitudes are Vega, on preliminary passbands; the flux is not."""
    light_curve = await _light_curve(query)

    by_filter = {obs["filter"]: obs["mag"] for obs in light_curve}
    for band in ("G", "BP", "RP"):
        assert by_filter[f"gaia_{band}"] == pytest.approx(AB_ZP[band] - 2.5 * np.log10(_FLUX))


async def test_errors_are_renormalized_and_include_the_zero_point(query):
    """At G = 19.0, halfway between the 18.75 and 19.25 bins, the additional G flux error is their mean."""
    additional = (3.430151796187501 + 2.7467751609754334) / 2
    expected = np.hypot(2.5 / np.log(10) * np.hypot(_FLUX_ERROR, additional) / _FLUX, AB_ZP_ERR["G"])

    light_curve = await _light_curve(query)

    g = [obs["magerr"] for obs in light_curve if obs["filter"] == "gaia_G"]
    assert g == pytest.approx([expected] * 2)


@pytest.mark.parametrize(
    ("bad", "kept"),
    [
        ({"bp_flux": [np.nan, _FLUX]}, ["gaia_G", "gaia_RP"]),
        ({"bp_flux": [-5.0, _FLUX]}, ["gaia_G", "gaia_RP"]),
        ({"bp_obs_time": [np.nan, 2001.001]}, ["gaia_G", "gaia_RP"]),
        ({"transit_acq_flags": [1 << 3, 0]}, ["gaia_G", "gaia_RP"]),  # no BP window
        ({"transit_acq_flags": [1 << 2, 0]}, ["gaia_G", "gaia_BP"]),  # no RP window
        ({"phot_ccd_proc_flags_10": [1 << 6, 0]}, ["gaia_G", "gaia_RP"]),  # BP left out of the mean
        ({"phot_ccd_proc_flags_11": [1 << 13, 0]}, ["gaia_G", "gaia_BP"]),  # RP truncated for good
        ({"xp_ccd_info_flags_0": [1, 0]}, ["gaia_G", "gaia_RP"]),  # BP saturated
        ({"g_n_obs": [0, 9]}, ["gaia_BP", "gaia_RP"]),
        ({"phot_ccd_proc_flags_4": [1 << 8, 0]}, ["gaia_BP", "gaia_RP"]),  # satellite event on an AF CCD
        ({"transit_proc_flags": [1 << 15, 0]}, []),  # attitude issues
    ],
)
async def test_a_flagged_band_drops_only_itself_from_its_transit(query, bad, kept):
    light_curve = await _light_curve(query, **bad)

    assert _first_transit_filters(light_curve) == kept
    assert len(light_curve) == 3 + len(kept)


async def test_live_cone_search_returns_a_light_curve():
    table = await GAIA_DR4_EPOCH_PHOTOMETRY.find(_RA, _DEC, 5.0)

    assert len(table) > 0
    assert np.all(table["n_obs"] > 0)
    light_curve = await GAIA_DR4_EPOCH_PHOTOMETRY.light_curve(table["source_id"][0], row=table[0])
    assert len(light_curve) == table["n_obs"][0]
    assert {"oid", "mjd", "mag", "magerr", "filter"} <= set(light_curve[0])


async def test_live_light_curve_by_source_id_matches_the_cone_search():
    table = await GAIA_DR4_EPOCH_PHOTOMETRY.find(_RA, _DEC, 5.0)
    source_id = int(table["source_id"][0])

    light_curve = await GAIA_DR4_EPOCH_PHOTOMETRY.light_curve(source_id)

    assert len(light_curve) == table["n_obs"][0]
