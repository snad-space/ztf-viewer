"""Assertion-based tests for `ztf_viewer.pages.viewer` callbacks.

Dash callbacks are ordinary functions: call them directly with hand-built inputs, stub the
upstream calls they make, and assert on what comes back.

The highest-value part is `get_summary`'s per-catalog failure handling: each catalog in its two
loops is queried independently and a failure in one must not affect the others. A rewrite of that
loop (e.g. into a concurrent fan-out) has to preserve exactly which exceptions are swallowed and
which are not. That claim is asserted two ways here:

- For the failure paths themselves, by calling `get_summary` twice -- once with a catalog that
  fails, once with that catalog simply absent -- and asserting the two outputs are identical.
  A failing catalog must be indistinguishable from one that was never queried.
- For the mixed success/failure case, by projecting the returned component tree down to its
  visible text and meaningful `href`s and comparing that against an inline literal, so the
  expectation is readable in the diff instead of living in a committed JSON file.

Everything here runs against stub catalogs and stub upstream calls -- no network, no real catalog
data. Anything Simbad-derived would have unstable column order (set iteration, per-process) and
is out of scope for exactly that reason.
"""

import asyncio
import contextlib
import inspect
import json
import time
import types
from unittest.mock import AsyncMock, patch

import httpx
import pytest
from astropy.table import Table
from dash import html
from dash._callback_context import context_value
from dash.exceptions import PreventUpdate
from fastapi.testclient import TestClient
from plotly.utils import PlotlyJSONEncoder

from tests.conftest import reset_shared_process_pool, reset_shared_thread_pool
from ztf_viewer import config

# `ztf_viewer.pages.viewer` pulls in `ztf_viewer.catalogs`, whose `unavailable_catalogs` connects
# to Redis eagerly at import time when configured for it. Force the in-memory backend before that
# import happens at all, rather than relying on `tests/conftest.py`'s per-test hook, which only
# takes effect once a test starts -- too late for module-level imports during collection.
config.CACHE_TYPE = "memory"
config.UNAVAILABLE_CATALOGS_CACHE_TYPE = "memory"

from ztf_viewer.catalogs import unavailable_catalogs
from ztf_viewer.date_with_frac import ProductsListingError
from ztf_viewer.exceptions import CatalogUnavailable, NotFound
from ztf_viewer.lc_data import EXTERNAL_LC_DATA
from ztf_viewer.lc_data.plot_data import folded_plot_data, plot_data
from ztf_viewer.pages import viewer

# Callback registration leaves coroutine functions unwrapped, but unwrap anyway: it's a no-op if
# there's nothing to unwrap, and the body under test is the innermost one either way.
get_summary = inspect.unwrap(viewer.get_summary)
get_metadata = inspect.unwrap(viewer.get_metadata)
get_layout = inspect.unwrap(viewer.get_layout)
set_features_list = inspect.unwrap(viewer.set_features_list)
set_lc_table = inspect.unwrap(viewer.set_lc_table)
find_neighbours = inspect.unwrap(viewer.find_neighbours)
set_figure_link = viewer.set_figure_link  # a plain function, never wrapped


def _dump(component) -> str:
    """Serialize a Dash component the way Dash itself would, for comparing two live results."""
    return json.dumps(component, cls=PlotlyJSONEncoder, sort_keys=True)


def _project(node):
    """Reduce a Dash component tree to the text and hrefs it renders.

    Drops `style` and every other cosmetic prop, but keeps order, nesting, and -- for links --
    both the visible text and the `href`, so which value came from which catalog stays visible
    and assertable.
    """
    if node is None or isinstance(node, str):
        return node
    if isinstance(node, (int, float)):
        return str(node)
    if isinstance(node, (list, tuple)):
        return [_project(child) for child in node]
    href = getattr(node, "href", None)
    text = _project(getattr(node, "children", None))
    return {"text": text, "href": href} if href is not None else text


# ---------------------------------------------------------------------------------------------
# get_summary -- the failure paths of its two per-catalog loops.
# ---------------------------------------------------------------------------------------------


class _StubCatalogQuery:
    """A `_BaseCatalogQuery`-shaped stand-in whose `find()` does exactly what a test wants."""

    def __init__(self, name, *, table=None, exc=None):
        self.query_name = name
        self._table = table
        self._exc = exc
        self._prob_class_columns = {}
        self.summary_name = True

    @property
    def normalized_query_name(self):
        return self.query_name.replace(" ", "-").lower()

    async def find(self, ra, dec, radius_arcsec):
        if self._exc is not None:
            raise self._exc
        return self._table


class _UnavailableCheckingCatalogQuery(_StubCatalogQuery):
    """Mirrors `_BaseCatalogQuery._raise_if_unavailable_async` against the real, memory-backed set."""

    async def find(self, ra, dec, radius_arcsec):
        if self.query_name in unavailable_catalogs:
            raise CatalogUnavailable(self.query_name, prolongate=False)
        return await super().find(ra, dec, radius_arcsec)


def _stub_table(*, objname="Stub Object", type_="SN Ia", distance=None, redshift=None, separation=4.94):
    table = Table()
    table["separation"] = [separation]
    table["__objname"] = [objname]
    table["__type"] = [type_]
    if distance is not None:
        table["__distance"] = distance
    if redshift is not None:
        table["__redshift"] = redshift
    return table


def _radius_inputs(catalog_names, radius=3.0):
    ids = [{"type": "search-radius", "index": name} for name in catalog_names]
    values = [radius] * len(ids)
    return ids, values


@pytest.fixture
def summary_upstreams(monkeypatch):
    """Stub every `get_summary` upstream that isn't one of the catalog-loop stubs under test."""

    async def fake_get_coord(oid, dr):
        return 10.0, 20.0

    async def fake_get_sky_coord(oid, dr):
        from astropy.coordinates import SkyCoord

        return SkyCoord(ra=10.0, dec=20.0, unit="deg")

    async def fake_get_coord_string(oid, dr, frame=None):
        return "10.00000 +20.00000" if frame is None else "00h40m00s +20d00m00s"

    monkeypatch.setattr(viewer.find_ztf_oid, "get_coord", fake_get_coord)
    monkeypatch.setattr(viewer.find_ztf_oid, "get_sky_coord", fake_get_sky_coord)
    monkeypatch.setattr(viewer.find_ztf_oid, "get_coord_string", fake_get_coord_string)

    async def fake_light_curve_features(oid, dr, version="latest", **kwargs):
        raise NotFound

    monkeypatch.setattr(viewer, "light_curve_features", fake_light_curve_features)

    async def fake_get_plot_data(oid, dr, other_oids=frozenset()):
        return {"main": [{"filter": "zg", "mag": 18.0}, {"filter": "zr", "mag": 17.4}]}

    monkeypatch.setattr(viewer, "get_plot_data", fake_get_plot_data)

    async def fake_ebv(coord):
        raise CatalogUnavailable("stub: csfd unavailable")

    monkeypatch.setattr(viewer.csfd, "ebv", fake_ebv)

    class _NotFoundGaiaEdr3:
        async def find(self, ra, dec, radius):
            raise NotFound

    monkeypatch.setattr(viewer, "get_catalog_query", lambda name: _NotFoundGaiaEdr3())


class _FakeWebsocket:
    """Stands in for `ctx.websocket`. `is_shutdown` flips True after `shutdown_after` pushes."""

    def __init__(self, shutdown_after=None):
        self.pushes = 0
        self._shutdown_after = shutdown_after

    @property
    def is_shutdown(self):
        return self._shutdown_after is not None and self.pushes >= self._shutdown_after


async def _run_get_summary(catalogs, summary_upstreams, ws=None):
    """Run `get_summary` and capture every `set_props("summary", ...)` push it makes.

    `get_summary` has no Output any more -- it streams via `set_props` -- so this drives it like
    the real callback dispatcher does: a fake `dash_websocket` in the callback context (None
    mimics an HTTP-dispatched, non-WS client; a `_FakeWebsocket` mimics a real WS connection).
    Returns the pushed `children` divs in call order; the last one is the final, complete render,
    so a test that only cares about the finished page should compare against `pushed[-1]`.
    """
    del summary_upstreams  # only needed for its monkeypatching side effect
    ids, values = _radius_inputs(catalogs)
    pushed = []

    def fake_set_props(component_id, props):
        assert component_id == "summary"
        pushed.append(props["children"])
        if ws is not None:
            ws.pushes += 1

    token = context_value.set(types.SimpleNamespace(dash_websocket=ws))
    try:
        with patch.object(viewer, "set_props", fake_set_props):
            await get_summary(
                oid="633207400004730",
                dr="dr24",
                neighbours=None,
                radius_ids=ids,
                radius_values=values,
            )
    finally:
        context_value.reset(token)
    return pushed


def _other_succeeding_catalog():
    """A catalog that always succeeds, used to prove failing catalogs don't disturb their peers."""
    return _StubCatalogQuery("Other Catalog", table=_stub_table(objname="Other Object", type_="SN II"))


@contextlib.contextmanager
def _failing_catalog(exc):
    yield {"stub": _StubCatalogQuery("stub", exc=exc), "other": _other_succeeding_catalog()}


@contextlib.contextmanager
def _catalog_in_unavailable_catalogs():
    stub = _UnavailableCheckingCatalogQuery("stub-unavailable-catalog")
    unavailable_catalogs.add(stub.query_name)
    try:
        yield {"stub": stub, "other": _other_succeeding_catalog()}
    finally:
        unavailable_catalogs.remove(stub.query_name)


@pytest.mark.parametrize(
    "make_failing_catalogs",
    [
        lambda: _failing_catalog(NotFound()),
        lambda: _failing_catalog(CatalogUnavailable("stub: boom")),
        lambda: _failing_catalog(KeyError("missing-column")),
        _catalog_in_unavailable_catalogs,
    ],
    ids=["not_found", "catalog_unavailable", "key_error", "in_unavailable_catalogs"],
)
async def test_get_summary_failing_catalog_matches_catalog_absent(make_failing_catalogs, summary_upstreams):
    """A catalog that fails must render identically to a catalog that was never queried at all,
    and must not disturb the catalogs that do succeed."""
    with make_failing_catalogs() as catalogs, patch.object(viewer, "catalog_query_objects", lambda: catalogs):
        failing = (await _run_get_summary(list(catalogs), summary_upstreams))[-1]

    absent_catalogs = {"other": _other_succeeding_catalog()}
    with patch.object(viewer, "catalog_query_objects", lambda: absent_catalogs):
        absent = (await _run_get_summary(list(absent_catalogs), summary_upstreams))[-1]

    assert _dump(failing) == _dump(absent)


async def test_get_summary_propagates_exception_not_in_the_swallow_list(summary_upstreams):
    """Only NotFound/CatalogUnavailable/KeyError are expected per-catalog failures; anything else
    is a bug in the catalog and must propagate rather than be silently swallowed."""
    stub = _StubCatalogQuery("stub", exc=RuntimeError("boom"))
    with patch.object(viewer, "catalog_query_objects", lambda: {"stub": stub}), pytest.raises(RuntimeError):
        await _run_get_summary(["stub"], summary_upstreams)


async def test_get_summary_skips_catalog_with_no_radius_input(summary_upstreams):
    """Not every registered catalog has a search-radius input in the layout, so `radii` is missing
    keys for those -- they must be skipped like any other per-catalog failure, not blow up the
    whole summary. Guards against the radius lookup escaping the swallow list."""
    catalogs = {"other": _other_succeeding_catalog(), "no-radius": _other_succeeding_catalog()}
    with patch.object(viewer, "catalog_query_objects", lambda: catalogs):
        with_missing = (await _run_get_summary(["other"], summary_upstreams))[-1]

    only_other = {"other": _other_succeeding_catalog()}
    with patch.object(viewer, "catalog_query_objects", lambda: only_other):
        without = (await _run_get_summary(["other"], summary_upstreams))[-1]

    assert _dump(with_missing) == _dump(without)


# ---------------------------------------------------------------------------------------------
# get_summary -- the per-catalog separation cap.
# ---------------------------------------------------------------------------------------------


async def test_get_summary_drops_capped_catalog_match_beyond_the_cap(summary_upstreams):
    """A 1°-away Astro-COLIBRI event must be indistinguishable from no Astro-COLIBRI match."""
    far = {"astro-colibri": _StubCatalogQuery("Astro-COLIBRI", table=_stub_table(separation=763.7))}
    with patch.object(viewer, "catalog_query_objects", lambda: far):
        with_far_match = (await _run_get_summary(["astro-colibri"], summary_upstreams))[-1]

    none_found = {"astro-colibri": _StubCatalogQuery("Astro-COLIBRI", exc=NotFound())}
    with patch.object(viewer, "catalog_query_objects", lambda: none_found):
        without = (await _run_get_summary(["astro-colibri"], summary_upstreams))[-1]

    assert _dump(with_far_match) == _dump(without)


async def test_get_summary_keeps_capped_catalog_match_inside_the_cap(summary_upstreams):
    catalogs = {
        "astro-colibri": _StubCatalogQuery(
            "Astro-COLIBRI", table=_stub_table(objname="GW170817", type_="ot_gw", separation=1.2)
        )
    }
    with patch.object(viewer, "catalog_query_objects", lambda: catalogs):
        div = (await _run_get_summary(["astro-colibri"], summary_upstreams))[-1]

    colibri_link = {"text": "Astro-COLIBRI", "href": "#astro-colibri"}
    assert [line for line in _project(div) if line[0] in ("Name", "Type")] == [
        ["Name", ": ", ["GW170817 (1.200″ ", colibri_link, ")"]],
        ["Type", ": ", ["ot_gw (1.200″ ", colibri_link, ")"]],
    ]


async def test_get_summary_drops_only_the_capped_rows(summary_upstreams):
    """The cap filters rows, so a near event is still found when a far one is also returned."""
    table = Table()
    table["separation"] = [763.7, 1.2]
    table["__objname"] = ["SN 2024zro", "GW170817"]
    table["__type"] = ["ot_sn", "ot_gw"]
    catalogs = {"astro-colibri": _StubCatalogQuery("Astro-COLIBRI", table=table)}
    with patch.object(viewer, "catalog_query_objects", lambda: catalogs):
        div = (await _run_get_summary(["astro-colibri"], summary_upstreams))[-1]

    (name_line,) = [line for line in _project(div) if line[0] == "Name"]
    assert name_line[2][0] == "GW170817 (1.200″ "


async def test_get_summary_does_not_cap_an_uncapped_catalog(summary_upstreams):
    """Only catalogs named in `SUMMARY_MAX_SEPARATION_ARCSEC` are filtered."""
    assert "other" not in viewer.SUMMARY_MAX_SEPARATION_ARCSEC
    catalogs = {"other": _StubCatalogQuery("Other Catalog", table=_stub_table(separation=763.7))}
    with patch.object(viewer, "catalog_query_objects", lambda: catalogs):
        div = (await _run_get_summary(["other"], summary_upstreams))[-1]

    assert [line for line in _project(div) if line[0] == "Name"] == [
        ["Name", ": ", ["Stub Object (12′43.7″ ", {"text": "Other Catalog", "href": "#other"}, ")"]]
    ]


async def test_get_summary_mixed_success_and_failures(summary_upstreams):
    catalogs = {
        "not-found": _StubCatalogQuery("Not Found Catalog", exc=NotFound()),
        "unavailable": _StubCatalogQuery("Unavailable Catalog", exc=CatalogUnavailable("stub: boom")),
        "key-error": _StubCatalogQuery("Key Error Catalog", exc=KeyError("missing-column")),
        "success": _StubCatalogQuery(
            "Success Catalog",
            table=_stub_table(objname="Stub SN 2020xyz", type_="SN Ia", distance=[100.0], redshift=[0.02]),
        ),
    }
    with patch.object(viewer, "catalog_query_objects", lambda: catalogs):
        div = (await _run_get_summary(list(catalogs), summary_upstreams))[-1]

    success_link = {"text": "Success Catalog", "href": "#success"}
    antares_href = (
        "https://antares.noirlab.edu/loci?query=%7B%22filters%22%3A+%5B%7B%22type%22%3A+%22sky_distance%22%2C+"
        "%22field%22%3A+%7B%22distance%22%3A+%220.0008333333333333334+degree%22%2C+%22htm16%22%3A+%7B%22center%22"
        "%3A+%2210.0+20.0%22%7D%7D%2C+%22text%22%3A+%22Cone+Search+for+ZTF+DR+633207400004730+3%5Cu2033%22%7D%5D%7D"
    )
    assert _project(div) == [
        ["Name", ": ", ["Stub SN 2020xyz (4.940″ ", success_link, ")"]],
        ["Type", ": ", ["SN Ia (4.940″ ", success_link, ")"]],
        ["Distance", ": ", ["100.000 (z=0.020, 4.940″ ", success_link, ")"]],
        ["Average mag (including neighbourhood)", ": ", "zg=18.00", ", ", "zr=17.40", ", ", "(zg–zr)=0.60"],
        [
            "Search in brokers",
            ": ",
            {"text": "ALeRCE", "href": "https://alerce.online/?ra=10.0&dec=20.0&radius=3&page=1"},
            ", ",
            {"text": "Antares", "href": antares_href},
            ", ",
            {"text": "Fink/ZTF", "href": "https://ztf.fink-portal.org/?action=conesearch&ra=10.0&dec=20.0&radius=3"},
        ],
        ["Coordinates", ": ", "Eq 10.00000 +20.00000", ", ", "Gal 00h40m00s +20d00m00s"],
    ]


# ---------------------------------------------------------------------------------------------
# get_summary -- absolute magnitude, from the Gaia EDR3 distance and the Bayestar extinction.
# ---------------------------------------------------------------------------------------------


@pytest.fixture
def gaia_distance_upstreams(monkeypatch):
    """Give `get_summary` a Gaia EDR3 distance and a Bayestar extinction, and record the coord.

    Returns the list the `bayestar` stub appends the `SkyCoord` it was called with to, so a test
    can assert the coordinate is scalar -- a length-1 `distance` column reaches the dustmaps API
    as `[1000.0]`-shaped query params and it answers 400.
    """
    from astropy import units

    table = Table()
    table["separation"] = [0.24]
    table["__distance"] = [1000.0] * units.pc
    # A 4%-wide Bailer-Jones interval, inside `GAIA_DISTANCE_MAX_INTERVAL_FRACTION`
    table["rgeo"] = [1000.0]
    table["b_rgeo"] = [980.0]
    table["B_rgeo"] = [1020.0]

    class _GaiaEdr3Dis:
        query_name = "Gaia EDR3 Distances"
        normalized_query_name = "gaia-edr3-distances"

        async def find(self, ra, dec, radius):
            return table

    monkeypatch.setattr(viewer, "get_catalog_query", lambda name: _GaiaEdr3Dis())

    coords = []

    async def fake_bayestar(coord):
        coords.append(coord)
        return {"zg": 0.30, "zr": 0.21, "zi": 0.15}

    monkeypatch.setattr(viewer, "bayestar", fake_bayestar)

    return coords


@pytest.fixture
def varying_light_curve(monkeypatch):
    """A light curve whose per-filter peak is well away from its mean."""

    async def fake_get_plot_data(oid, dr, other_oids=frozenset()):
        return {
            "main": [
                {"filter": "zg", "mag": 22.0},
                {"filter": "zg", "mag": 18.0},
                {"filter": "zr", "mag": 21.8},
                {"filter": "zr", "mag": 17.4},
            ]
        }

    monkeypatch.setattr(viewer, "get_plot_data", fake_get_plot_data)


ABS_MAG_LABEL = "Peak absolute mag"
GAIA_LINK = {"text": "Gaia EDR3 Distances", "href": "#gaia-edr3-distances"}


def _abs_mag_lines(div):
    return [line for line in _project(div) if line[0] == ABS_MAG_LABEL]


@pytest.fixture
def wide_gaia_interval(monkeypatch):
    """Widen the Bailer-Jones interval past the cut, the way an extragalactic source's is.

    3C 273 comes back at rgeo = 17119 pc with b_rgeo = 13371 and B_rgeo = 24594, an interval 66%
    as wide as the distance, because a quasar has no real parallax.
    """
    wrapped = viewer.get_catalog_query("Gaia EDR3 Distances")
    monkeypatch.setattr(viewer, "get_catalog_query", lambda name: _WideIntervalGaiaEdr3Dis(wrapped))


class _WideIntervalGaiaEdr3Dis:
    query_name = "Gaia EDR3 Distances"
    normalized_query_name = "gaia-edr3-distances"

    def __init__(self, wrapped):
        self._wrapped = wrapped

    async def find(self, ra, dec, radius):
        table = await self._wrapped.find(ra, dec, radius)
        table = table.copy()
        table["b_rgeo"] = [13370.82]
        table["B_rgeo"] = [24594.19]
        table["rgeo"] = [17119.41]
        return table


async def test_get_summary_no_absolute_mag_from_a_wide_gaia_interval(
    summary_upstreams, gaia_distance_upstreams, wide_gaia_interval
):
    """A 66%-wide interval is 3C 273's, and it must not become an absolute magnitude."""
    with patch.object(viewer, "catalog_query_objects", dict):
        div = (await _run_get_summary([], summary_upstreams))[-1]

    assert _abs_mag_lines(div) == []


async def test_get_summary_wide_gaia_interval_keeps_the_bayestar_extinction(
    summary_upstreams, gaia_distance_upstreams, wide_gaia_interval
):
    """The 3-D extinction changes slowly with distance, so the cut does not apply to it."""
    with patch.object(viewer, "catalog_query_objects", dict):
        div = (await _run_get_summary([], summary_upstreams))[-1]

    assert [line for line in _project(div) if line[0] == "Extinction"] == [
        ["Extinction", ": ", "Bayestar & Gaia EDR distance Ag = 0.30 Ar = 0.21 Ai = 0.15"]
    ]


async def test_get_summary_absolute_mag_falls_back_when_the_gaia_interval_is_wide(
    summary_upstreams, gaia_distance_upstreams, wide_gaia_interval, csfd_ebv, varying_light_curve
):
    """With Gaia barred, the redshift takes over -- the 3C 273 case in full."""
    catalogs = {"tns": _redshift_catalog()}
    with patch.object(viewer, "catalog_query_objects", lambda: catalogs):
        div = (await _run_get_summary(["tns"], summary_upstreams))[-1]

    (line,) = _abs_mag_lines(div)
    assert {"text": "TNS", "href": "#tns"} in line[2]
    assert line[2][-1] == ", CSFD)"


@pytest.mark.parametrize("columns", [("rgeo", "b_rgeo", "B_rgeo"), ("rest", "b_rest", "B_rest")])
@pytest.mark.parametrize(
    ("value", "lower", "upper", "expected"),
    [
        (1000.0, 980.0, 1020.0, True),  # 4% wide
        (1000.0, 950.0, 1050.0, False),  # exactly 10% wide, the cut is strict
        (1000.0, 960.0, 1050.0, True),  # 9% wide but off-centre, still inside the cut
        (17119.41, 13370.82, 24594.19, False),  # 3C 273
        (1027.92, 847.41, 1285.12, False),  # a faint 1 kpc M dwarf, 42% wide
    ],
)
def test_parallax_distance_is_reliable(columns, value, lower, upper, expected):
    """Gaia EDR3 and DR2 name their Bailer-Jones columns differently; both must be checked."""
    table = Table()
    table[columns[0]] = [value]
    table[columns[1]] = [lower]
    table[columns[2]] = [upper]
    assert viewer._parallax_distance_is_reliable(table[0]) is expected


def test_parallax_distance_is_not_reliable_without_the_full_interval():
    """Never silently treat an unverifiable Bailer-Jones distance as reliable."""
    table = Table()
    table["rgeo"] = [1000.0]
    assert viewer._parallax_distance_is_reliable(table[0]) is False


def test_non_parallax_distance_is_left_alone():
    """A redshift or Simbad distance has no Bailer-Jones interval and must not be rejected."""
    table = Table()
    table["separation"] = [1.0]
    assert viewer._parallax_distance_is_reliable(table[0]) is True


def _gaia_distances_catalog(lower, upper):
    """Gaia EDR3 Distances as the cross-match fan-out sees it, not the separate 1″ query."""
    from astropy import units

    table = Table()
    table["separation"] = [0.24]
    table["__distance"] = [1000.0] * units.pc
    table["rgeo"] = [1000.0]
    table["b_rgeo"] = [lower]
    table["B_rgeo"] = [upper]
    return {"gaia-edr3-distances": _StubCatalogQuery("Gaia EDR3 Distances", table=table)}


async def test_get_summary_wide_gaia_interval_is_not_readmitted_by_the_fallback(
    summary_upstreams, csfd_ebv, varying_light_curve
):
    """Gaia EDR3 Distances is a registered catalog too, so the last-resort tier sees it again.

    Rejecting it only in the priority-one branch would let it straight back in here.
    """
    catalogs = _gaia_distances_catalog(lower=500.0, upper=2000.0)
    with patch.object(viewer, "catalog_query_objects", lambda: catalogs):
        div = (await _run_get_summary(list(catalogs), summary_upstreams))[-1]

    assert _abs_mag_lines(div) == []


async def test_get_summary_narrow_gaia_interval_is_used_by_the_fallback(
    summary_upstreams, csfd_ebv, varying_light_curve
):
    catalogs = _gaia_distances_catalog(lower=980.0, upper=1020.0)
    with patch.object(viewer, "catalog_query_objects", lambda: catalogs):
        div = (await _run_get_summary(list(catalogs), summary_upstreams))[-1]

    (line,) = _abs_mag_lines(div)
    assert GAIA_LINK in line[2]


async def test_get_summary_absolute_mag_uses_gaia_distance_and_extinction(summary_upstreams, gaia_distance_upstreams):
    with patch.object(viewer, "catalog_query_objects", dict):
        div = (await _run_get_summary([], summary_upstreams))[-1]

    # mu = 5 * log10(1000) - 5 = 10, so 18.00 - 10 - 0.30 = 7.70 and 17.40 - 10 - 0.21 = 7.19,
    # shown to one decimal. The brackets name the distance catalog and the extinction map.
    assert _abs_mag_lines(div) == [[ABS_MAG_LABEL, ": ", ["M_zg ≈ 7.7, M_zr ≈ 7.2 (", GAIA_LINK, ", Bayestar)"]]]


async def test_get_summary_absolute_mag_uses_the_peak_not_the_mean(
    summary_upstreams, gaia_distance_upstreams, varying_light_curve
):
    """The peaks are 18.00 and 17.40; the means, 20.00 and 19.60, would give 9.7 and 9.4."""
    with patch.object(viewer, "catalog_query_objects", dict):
        div = (await _run_get_summary([], summary_upstreams))[-1]

    assert _abs_mag_lines(div) == [[ABS_MAG_LABEL, ": ", ["M_zg ≈ 7.7, M_zr ≈ 7.2 (", GAIA_LINK, ", Bayestar)"]]]


async def test_get_summary_orders_extinction_then_average_then_absolute_mag(summary_upstreams, gaia_distance_upstreams):
    """The two magnitudes follow the extinction they are computed from. Reordering relies on the
    labels matching literally in two places, so a typo in either must fail here."""
    with patch.object(viewer, "catalog_query_objects", dict):
        div = (await _run_get_summary([], summary_upstreams))[-1]

    names = [line[0] for line in _project(div)]
    assert names == [
        "Extinction",
        "Average mag (including neighbourhood)",
        ABS_MAG_LABEL,
        "Search in brokers",
        "Coordinates",
    ]


async def test_get_summary_queries_bayestar_with_a_scalar_coord(summary_upstreams, gaia_distance_upstreams):
    with patch.object(viewer, "catalog_query_objects", dict):
        await _run_get_summary([], summary_upstreams)

    (coord,) = gaia_distance_upstreams
    assert coord.isscalar
    assert coord.distance.isscalar


async def test_get_summary_extinction_line_survives_csfd_being_unavailable(summary_upstreams, gaia_distance_upstreams):
    """`summary_upstreams` stubs CSFD as unavailable, so only the Bayestar half is rendered."""
    with patch.object(viewer, "catalog_query_objects", dict):
        div = (await _run_get_summary([], summary_upstreams))[-1]

    assert [line for line in _project(div) if line[0] == "Extinction"] == [
        ["Extinction", ": ", "Bayestar & Gaia EDR distance Ag = 0.30 Ar = 0.21 Ai = 0.15"]
    ]


# ---------------------------------------------------------------------------------------------
# get_summary -- the single absolute-magnitude row picks its distance by priority: the Gaia EDR3
# parallax, then a redshift, then any other cross-match. Only Gaia is dereddened with the 3-D
# Bayestar map; everything else gets the 2-D CSFD full Galactic column.
# ---------------------------------------------------------------------------------------------


@pytest.fixture
def csfd_ebv(monkeypatch):
    """Make CSFD available. Must be requested *after* `summary_upstreams`, which stubs it out."""

    async def fake_ebv(coord):
        return 0.1

    monkeypatch.setattr(viewer.csfd, "ebv", fake_ebv)


def _redshift_catalog(name="TNS", separation=4.94):
    from astropy import units

    return _StubCatalogQuery(
        name, table=_stub_table(distance=[10.0] * units.Mpc, redshift=[0.0023], separation=separation)
    )


async def test_get_summary_absolute_mag_from_redshift_uses_csfd(summary_upstreams, csfd_ebv, varying_light_curve):
    # mu = 5 * log10(1e7) - 5 = 30; A = 3.1 * 0.1 * af2av, so 0.3751 in zg and 0.26288 in zr.
    # Peaks 18.00 and 17.40 give -12.38 and -12.86; the means would give -10.4 and -10.9.
    catalogs = {"tns": _redshift_catalog()}
    with patch.object(viewer, "catalog_query_objects", lambda: catalogs):
        div = (await _run_get_summary(["tns"], summary_upstreams))[-1]

    assert _abs_mag_lines(div) == [
        [
            ABS_MAG_LABEL,
            ": ",
            ["M_zg ≈ -12.4, M_zr ≈ -12.9 (", {"text": "TNS", "href": "#tns"}, ", CSFD)"],
        ]
    ]


async def test_get_summary_absolute_mag_prefers_gaia_over_a_redshift(
    summary_upstreams, gaia_distance_upstreams, csfd_ebv, varying_light_curve
):
    """Gaia outranks a redshift even when the redshift catalog matches closer."""
    catalogs = {"tns": _redshift_catalog(separation=0.01)}
    with patch.object(viewer, "catalog_query_objects", lambda: catalogs):
        div = (await _run_get_summary(["tns"], summary_upstreams))[-1]

    assert _abs_mag_lines(div) == [[ABS_MAG_LABEL, ": ", ["M_zg ≈ 7.7, M_zr ≈ 7.2 (", GAIA_LINK, ", Bayestar)"]]]


async def test_get_summary_absolute_mag_falls_back_to_any_distance(summary_upstreams, csfd_ebv, varying_light_curve):
    """No Gaia and no redshift, so the last resort is any cross-match carrying a distance."""
    from astropy import units

    catalogs = {"simbad": _StubCatalogQuery("Simbad", table=_stub_table(distance=[500.0] * units.pc))}
    with patch.object(viewer, "catalog_query_objects", lambda: catalogs):
        div = (await _run_get_summary(["simbad"], summary_upstreams))[-1]

    # mu = 5 * log10(500) - 5 = 8.4949, so 18.00 - 8.4949 - 0.3751 and 17.40 - 8.4949 - 0.26288
    assert _abs_mag_lines(div) == [
        [
            ABS_MAG_LABEL,
            ": ",
            ["M_zg ≈ 9.1, M_zr ≈ 8.6 (", {"text": "Simbad", "href": "#simbad"}, ", CSFD)"],
        ]
    ]


async def test_get_summary_absolute_mag_prefers_a_redshift_over_a_plain_distance(
    summary_upstreams, csfd_ebv, varying_light_curve
):
    from astropy import units

    catalogs = {
        "simbad": _StubCatalogQuery("Simbad", table=_stub_table(distance=[500.0] * units.pc, separation=0.01)),
        "tns": _redshift_catalog(separation=4.94),
    }
    with patch.object(viewer, "catalog_query_objects", lambda: catalogs):
        div = (await _run_get_summary(list(catalogs), summary_upstreams))[-1]

    (line,) = _abs_mag_lines(div)
    assert {"text": "TNS", "href": "#tns"} in line[2]


async def test_get_summary_absolute_mag_from_redshift_prefers_the_closest_catalog(
    summary_upstreams, csfd_ebv, varying_light_curve
):
    catalogs = {
        "far": _redshift_catalog("Far", separation=763.7),
        "near": _redshift_catalog("Near", separation=0.3),
    }
    with patch.object(viewer, "catalog_query_objects", lambda: catalogs):
        div = (await _run_get_summary(list(catalogs), summary_upstreams))[-1]

    (line,) = _abs_mag_lines(div)
    assert {"text": "Near", "href": "#near"} in line[2]


async def test_get_summary_no_absolute_mag_when_csfd_is_unavailable(summary_upstreams, varying_light_curve):
    """`summary_upstreams` alone leaves CSFD unavailable, so there is nothing to deredden with."""
    catalogs = {"tns": _redshift_catalog()}
    with patch.object(viewer, "catalog_query_objects", lambda: catalogs):
        div = (await _run_get_summary(["tns"], summary_upstreams))[-1]

    assert _abs_mag_lines(div) == []


async def test_get_summary_no_absolute_mag_without_any_distance(summary_upstreams, csfd_ebv, varying_light_curve):
    catalogs = {"no-z": _StubCatalogQuery("No Distance Catalog", table=_stub_table())}
    with patch.object(viewer, "catalog_query_objects", lambda: catalogs):
        div = (await _run_get_summary(list(catalogs), summary_upstreams))[-1]

    assert _abs_mag_lines(div) == []


# ---------------------------------------------------------------------------------------------
# get_summary -- the catalog loop is now a concurrent gather, not a serial for-loop.
# ---------------------------------------------------------------------------------------------


class _SleepingCatalogQuery(_StubCatalogQuery):
    """Records call count and sleeps, to prove the catalog loop overlaps in wall time."""

    def __init__(self, name, *, delay=0.0, **kwargs):
        super().__init__(name, **kwargs)
        self._delay = delay
        self.call_count = 0

    async def find(self, ra, dec, radius_arcsec):
        self.call_count += 1
        await asyncio.sleep(self._delay)
        return await super().find(ra, dec, radius_arcsec)


async def test_get_summary_catalog_fanout_is_concurrent(summary_upstreams):
    delay = 0.2
    n_catalogs = 5
    catalogs = {
        f"stub-{i}": _SleepingCatalogQuery(f"Stub {i}", delay=delay, table=_stub_table()) for i in range(n_catalogs)
    }
    with patch.object(viewer, "catalog_query_objects", lambda: catalogs):
        start = time.perf_counter()
        await _run_get_summary(list(catalogs), summary_upstreams)
        elapsed = time.perf_counter() - start
    # Serial would take n_catalogs * delay; concurrent should stay close to one delay.
    assert elapsed < n_catalogs * delay / 2


async def test_get_summary_queries_each_catalog_once(summary_upstreams):
    """The summary and ML-classification passes must reuse one gather, not query twice."""
    stub = _SleepingCatalogQuery("Stub", table=_stub_table())
    with patch.object(viewer, "catalog_query_objects", lambda: {"stub": stub}):
        await _run_get_summary(["stub"], summary_upstreams)
    assert stub.call_count == 1


# ---------------------------------------------------------------------------------------------
# get_summary -- progressive rendering over the WS transport (`set_props`, no Output).
#
# `get_summary` is a single callback with a single logical output (the "summary" div), so
# streaming it doesn't consolidate any failure domains the way the rejected per-catalog-table
# streaming did (see the module docstring in the plan's aio-stream Progress entry). The tests
# below cover the three accept criteria: a delayed catalog doesn't hold up the rest of the page,
# a disconnect stops in-flight work, and -- the lesson from that rejected attempt -- every catalog
# that succeeds still shows up in the final, complete push.
# ---------------------------------------------------------------------------------------------


async def test_get_summary_streams_fast_catalog_before_slow_one_finishes(summary_upstreams):
    """Streaming actually streams: a slow catalog must not delay a fast one's row from appearing."""
    push_times = []

    def fake_set_props(component_id, props):
        assert component_id == "summary"
        push_times.append(time.perf_counter())

    catalogs = {
        "fast": _SleepingCatalogQuery("Fast", delay=0.0, table=_stub_table(objname="Fast Object")),
        "slow": _SleepingCatalogQuery("Slow", delay=0.3, table=_stub_table(objname="Slow Object")),
    }
    ids, values = _radius_inputs(list(catalogs))
    token = context_value.set(types.SimpleNamespace(dash_websocket=None))
    try:
        with (
            patch.object(viewer, "catalog_query_objects", lambda: catalogs),
            patch.object(viewer, "set_props", fake_set_props),
        ):
            start = time.perf_counter()
            await get_summary(
                oid="633207400004730",
                dr="dr24",
                neighbours=None,
                radius_ids=ids,
                radius_values=values,
            )
    finally:
        context_value.reset(token)

    # First push (the fast catalog's row) lands well before the slow catalog's own delay elapses.
    assert push_times[0] - start < 0.1
    # And a later push (the final, complete render) does have to wait for it.
    assert push_times[-1] - start > 0.1


async def test_get_summary_final_push_is_complete(summary_upstreams):
    """The lesson from the rejected per-catalog-table attempt: a partial-render check alone can't
    tell 'still streaming' from 'streaming died'. Every catalog that succeeds must show up in the
    final, complete push -- not just in whichever partial push happened to catch it."""
    catalogs = {
        f"stub-{i}": _SleepingCatalogQuery(f"Stub {i}", delay=0.01 * (4 - i), table=_stub_table()) for i in range(5)
    }
    with patch.object(viewer, "catalog_query_objects", lambda: catalogs):
        pushed = await _run_get_summary(list(catalogs), summary_upstreams)

    # One push per successful catalog as it streams in, plus one final complete push.
    assert len(pushed) == len(catalogs) + 1
    final_dump = _dump(pushed[-1])
    for catalog in catalogs:
        assert f'"href": "#{catalog}"' in final_dump


async def test_get_summary_stops_work_on_disconnect(summary_upstreams):
    """Closing the tab mid-load must stop querying catalogs that haven't completed yet."""
    pushed = []
    ws = _FakeWebsocket(shutdown_after=1)

    def fake_set_props(component_id, props):
        pushed.append(props["children"])
        ws.pushes += 1

    catalogs = {
        "a": _SleepingCatalogQuery("A", delay=0.0, table=_stub_table()),
        "b": _SleepingCatalogQuery("B", delay=0.05, table=_stub_table()),
        # Still sleeping when the disconnect is noticed after "b" -- must get cancelled, not run
        # its full delay out in the background.
        "c": _SleepingCatalogQuery("C", delay=5.0, table=_stub_table()),
    }
    ids, values = _radius_inputs(list(catalogs))
    token = context_value.set(types.SimpleNamespace(dash_websocket=ws))
    try:
        with (
            patch.object(viewer, "catalog_query_objects", lambda: catalogs),
            patch.object(viewer, "set_props", fake_set_props),
        ):
            start = time.perf_counter()
            with pytest.raises(PreventUpdate):
                await get_summary(
                    oid="633207400004730",
                    dr="dr24",
                    neighbours=None,
                    radius_ids=ids,
                    radius_values=values,
                )
            elapsed = time.perf_counter() - start
    finally:
        context_value.reset(token)

    # Only "a", already complete at the shutdown check, was ever pushed.
    assert len(pushed) == 1
    # Would be >= 5s if "c"'s still-pending task weren't cancelled on disconnect.
    assert elapsed < 1.0


async def test_get_summary_works_over_http_without_a_websocket(summary_upstreams):
    """The WS opt-in is per-callback, not per-client: a browser without `SharedWorker` support
    never opens the WS transport and dispatches over plain HTTP instead. `set_props` calls made
    outside a WS context batch into the callback's response (`sideUpdate`) rather than streaming,
    so this must still complete and deliver the full summary in one response."""
    catalog = _StubCatalogQuery("Other Catalog", table=_stub_table(objname="Other Object", type_="SN II"))
    entry = next(e for e in viewer.app.callback_map.values() if e.get("websocket") and e.get("no_output"))
    callback_id = next(k for k, v in viewer.app.callback_map.items() if v is entry)

    original_layout = viewer.app._layout, viewer.app._layout_is_function
    original_error_mode = viewer.app.backend.error_handling_mode
    viewer.app.layout = html.Div("x")
    reset_shared_thread_pool()
    reset_shared_process_pool()
    try:
        with (
            patch.object(viewer, "catalog_query_objects", lambda: {"other": catalog}),
            TestClient(viewer.app.server) as client,
        ):
            response = client.post(
                "/_dash-update-component",
                json={
                    "output": callback_id,
                    "outputs": [],
                    "inputs": [
                        {"id": "oid", "property": "children", "value": "633207400004730"},
                        {"id": "dr", "property": "children", "value": "dr24"},
                        {"id": "neighbours", "property": "children", "value": None},
                        {
                            "id": [{"index": "other", "type": "search-radius"}],
                            "property": "id",
                            "value": [{"index": "other", "type": "search-radius"}],
                        },
                        {"id": [{"index": "other", "type": "search-radius"}], "property": "value", "value": [3.0]},
                    ],
                    "state": [],
                    "changedPropIds": ["oid.children"],
                },
            )
    finally:
        viewer.app._layout, viewer.app._layout_is_function = original_layout
        viewer.app.backend.error_handling_mode = original_error_mode

    assert response.status_code == 200
    assert "Other Object" in json.dumps(response.json()["sideUpdate"])


# ---------------------------------------------------------------------------------------------
# get_layout -- only the cheap, upstream-free branch: object not found at all.
# ---------------------------------------------------------------------------------------------


async def test_get_layout_404_when_object_not_found():
    async def fake_find(oid, dr):
        raise NotFound

    with patch.object(viewer.find_ztf_oid, "find", fake_find):
        div = await get_layout("/dr24/view/1", search="")
    assert _project(div) == ["404", "Object 1 is not found in ZTF DR24"]


# ---------------------------------------------------------------------------------------------
# get_metadata -- stub `find_ztf_oid` and `ztf_ref`, the only two upstreams it reaches.
# ---------------------------------------------------------------------------------------------


_STUB_META = {
    "nobs": 42,
    "ngoodobs": 40,
    "filter": "zg",
    "fieldid": 796,
    "rcid": 12,
}


async def test_get_metadata_without_reference_image():
    async def fake_get_meta(oid, dr):
        return dict(_STUB_META)

    async def fake_get_coord_string(oid, dr, frame=None):
        return "10.00000 +20.00000"

    async def fake_ztf_ref_get(oid, dr):
        raise NotFound

    with (
        patch.object(viewer.find_ztf_oid, "get_meta", fake_get_meta),
        patch.object(viewer.find_ztf_oid, "get_coord_string", fake_get_coord_string),
        patch.object(viewer.ztf_ref, "get", fake_ztf_ref_get),
    ):
        div = await get_metadata(oid="633207400004730", dr="dr24")
    assert _project(div) == [
        "**nobs**: 42",
        "**ngoodobs**: 40",
        "**filter**: zg",
        "**coord_string**: 10.00000 +20.00000",
        "**fieldid**: 796",
        "**rcid**: 12",
    ]


async def test_get_metadata_with_reference_image():
    async def fake_get_meta(oid, dr):
        return dict(_STUB_META)

    async def fake_get_coord_string(oid, dr, frame=None):
        return "10.00000 +20.00000"

    async def fake_ztf_ref_get(oid, dr):
        return {"mag": 18.5, "magzp": 26.325, "sigmag": 0.05, "flags": 0}

    with (
        patch.object(viewer.find_ztf_oid, "get_meta", fake_get_meta),
        patch.object(viewer.find_ztf_oid, "get_coord_string", fake_get_coord_string),
        patch.object(viewer.ztf_ref, "get", fake_ztf_ref_get),
    ):
        div = await get_metadata(oid="633207400004730", dr="dr24")
    assert _project(div) == [
        "**nobs**: 42",
        "**ngoodobs**: 40",
        "**filter**: zg",
        "**coord_string**: 10.00000 +20.00000",
        "**fieldid**: 796",
        "**rcid**: 12",
        "**ref_mag**: 44.825",
        "**ref_magerr**: 0.050",
        "**ref_flags**: 0",
    ]


# ---------------------------------------------------------------------------------------------
# set_features_list -- thin wrapper around `light_curve_features`.
# ---------------------------------------------------------------------------------------------


async def test_set_features_list_success():
    features = {"amplitude": 1.2345, "period_0_magn": 3.4567}
    with patch.object(viewer, "light_curve_features", AsyncMock(return_value=features)):
        div = await set_features_list(oid="633207400004730", dr="dr24", version="latest", min_mjd=None, max_mjd=None)
    assert _project(div) == ["**amplitude**: 1.234", "**period_0_magn**: 3.457"]


async def test_set_features_list_not_found():
    with patch.object(viewer, "light_curve_features", AsyncMock(side_effect=NotFound)):
        result = await set_features_list(oid="633207400004730", dr="dr24", version="latest", min_mjd=None, max_mjd=None)
    assert result == "Not available"


async def test_set_features_list_prevents_update_when_range_is_backwards():
    with pytest.raises(PreventUpdate):
        await set_features_list(oid="633207400004730", dr="dr24", version="latest", min_mjd=100.0, max_mjd=50.0)


# ---------------------------------------------------------------------------------------------
# set_lc_table -- thin wrapper around `find_ztf_oid.get_lc`.
# ---------------------------------------------------------------------------------------------


async def test_set_lc_table_success():
    lc = [{"mjd": 58000.0, "mag": 18.1, "magerr": 0.05, "clrcoeff": -0.1}]
    with patch.object(viewer.find_ztf_oid, "get_lc", AsyncMock(return_value=lc)):
        data = await set_lc_table(oid="633207400004730", dr="dr24", min_mjd=None, max_mjd=None)
    assert data == lc


async def test_set_lc_table_prevents_update_when_range_is_backwards():
    with pytest.raises(PreventUpdate):
        await set_lc_table(oid="633207400004730", dr="dr24", min_mjd=100.0, max_mjd=50.0)


# ---------------------------------------------------------------------------------------------
# set_figure_link -- a plain function, no upstream at all.
# ---------------------------------------------------------------------------------------------


def _figure_link(
    *,
    lc_type,
    fmt,
    min_mjd=None,
    max_mjd=None,
    period=None,
    phase0=None,
    brightness="mag",
    refs=(),
    additional_lc=None,
):
    """`set_figure_link` for one OID with no neighbours, the way the page's callback calls it.

    `refs` are `(oid, mag, magerr)` triples, as the reference-magnitude inputs provide them.
    """
    ref_ids = [{"type": "ref-mag-input", "index": oid} for oid, _, _ in refs]
    ref_magerr_ids = [{"type": "ref-magerr-input", "index": oid} for oid, _, _ in refs]
    return set_figure_link(
        "633207400004730",
        "dr24",
        "Title",
        None,
        min_mjd,
        max_mjd,
        lc_type,
        period,
        phase0,
        brightness,
        ref_ids,
        [mag for _, mag, _ in refs],
        ref_magerr_ids,
        [magerr for _, _, magerr in refs],
        additional_lc,
        fmt,
    )


def test_set_figure_link_full():
    href = _figure_link(lc_type="full", min_mjd=58000.0, max_mjd=59000.0, fmt="png")
    assert href == "/dr24/figure/633207400004730?title=Title&brightness=mag&min_mjd=58000.0&max_mjd=59000.0&format=png"


def test_set_figure_link_folded():
    href = _figure_link(lc_type="folded", period=3.5, phase0=0.25, fmt="pdf")
    assert href == "/dr24/figure/633207400004730/folded/3.5?title=Title&brightness=mag&format=pdf&offset=-0.875"


def test_set_figure_link_carries_the_brightness():
    assert "brightness=flux" in _figure_link(lc_type="full", brightness="flux", fmt="png")


def test_set_figure_link_carries_reference_magnitudes_for_difference_photometry():
    """Difference photometry is relative to the reference magnitudes typed on the page, so the
    figure only matches the plot if the link carries them, per OID."""
    href = _figure_link(
        lc_type="full",
        brightness="diffmag",
        refs=[("633207400004730", 19.5, 0.02), ("633207400004731", None, None)],
        fmt="png",
    )
    assert "ref_mag=633207400004730%3A19.5" in href
    assert "ref_magerr=633207400004730%3A0.02" in href
    # An OID whose reference is not filled in is left out rather than sent as "None"
    assert "633207400004731" not in href


def test_set_figure_link_omits_reference_magnitudes_for_magnitude():
    href = _figure_link(lc_type="full", refs=[("633207400004730", 19.5, 0.02)], fmt="png")
    assert "ref_mag" not in href


def test_set_figure_link_carries_the_external_light_curves():
    """The checked external light curves are plotted on the page, so the downloaded figure only
    matches the plot if the link asks for them too."""
    href = _figure_link(lc_type="full", additional_lc=["fink_ztf", "gaia"], fmt="png")
    assert "lc=fink_ztf&lc=gaia" in href


def test_set_figure_link_omits_the_external_light_curves_when_none_are_checked():
    assert "lc=" not in _figure_link(lc_type="full", additional_lc=[], fmt="png")
    assert "lc=" not in _figure_link(lc_type="full", additional_lc=None, fmt="png")


def test_set_figure_link_carries_the_external_light_curves_when_folded():
    assert "lc=panstarrs" in _figure_link(lc_type="folded", period=3.5, additional_lc=["panstarrs"], fmt="png")


def test_set_figure_link_prevents_update_without_period_when_folded():
    with pytest.raises(PreventUpdate):
        _figure_link(lc_type="folded", fmt="png")


def test_set_figure_link_prevents_update_when_range_is_backwards():
    with pytest.raises(PreventUpdate):
        _figure_link(lc_type="full", min_mjd=59000.0, max_mjd=58000.0, fmt="png")


def test_set_figure_link_raises_for_unknown_type():
    with pytest.raises(ValueError, match="lc_type"):
        _figure_link(lc_type="unknown", fmt="png")


# ---------------------------------------------------------------------------------------------
# parse_search / pick_fits_observation / fits_children_for_observation -- the `?fits=` query
# param that loads a FITS image on page load instead of requiring a click on the light curve.
# ---------------------------------------------------------------------------------------------

parse_search = viewer.parse_search  # a plain function, never wrapped
pick_fits_observation = viewer.pick_fits_observation  # a plain function, never wrapped
fits_children_for_observation = inspect.unwrap(viewer.fits_children_for_observation)


def test_parse_search_fits_param():
    assert parse_search("?fits=peak")["fits"] == "peak"


def test_parse_search_fits_param_absent():
    assert parse_search("")["fits"] is None


# ---------------------------------------------------------------------------------------------
# parse_additional_lc -- the `?lc=` query param that plots external light curves on page load.
# ---------------------------------------------------------------------------------------------

parse_additional_lc = viewer.parse_additional_lc  # a plain function, never wrapped


def test_parse_search_lc_param_absent():
    assert parse_search("")["lc"] == []


def test_parse_search_lc_param_single():
    assert parse_search("?lc=fink_ztf")["lc"] == ["fink_ztf"]


def test_parse_search_lc_param_comma_separated():
    assert parse_search("?lc=fink_ztf,gaia")["lc"] == ["fink_ztf", "gaia"]


def test_parse_search_lc_param_repeated():
    assert parse_search("?lc=fink_ztf&lc=gaia")["lc"] == ["fink_ztf", "gaia"]


def test_parse_additional_lc_is_case_insensitive_and_trims():
    assert parse_additional_lc([" Fink_ZTF , GAIA "]) == ["fink_ztf", "gaia"]


def test_parse_additional_lc_drops_unknown_names():
    assert parse_additional_lc(["fink_ztf,unknown"]) == ["fink_ztf"]


def test_parse_additional_lc_deduplicates():
    assert parse_additional_lc(["gaia,gaia", "gaia"]) == ["gaia"]


def test_parse_additional_lc_follows_checklist_order():
    """The widget reports its values in checklist order, so the parsed value has to match it,
    otherwise the first user interaction would look like a change and redraw the figure."""
    checklist_order = [option["value"] for option in viewer.ADDITIONAL_LC_OPTIONS]
    assert parse_additional_lc([",".join(reversed(checklist_order))]) == checklist_order


def test_parse_additional_lc_values_are_plottable():
    """Every name the query parameter accepts must have an external light curve loader, since
    `set_figure` passes the checklist values straight to `get_plot_data`."""
    assert {option["value"] for option in viewer.ADDITIONAL_LC_OPTIONS} == set(EXTERNAL_LC_DATA)


def test_pick_fits_observation_empty_lc():
    assert pick_fits_observation([], "peak") is None


def test_pick_fits_observation_unknown_param():
    lc = [{"mjd": 58000.0, "mag": 18.0}]
    assert pick_fits_observation(lc, "unknown") is None


def test_pick_fits_observation_first():
    lc = [{"mjd": 58002.0, "mag": 18.0}, {"mjd": 58000.0, "mag": 19.0}, {"mjd": 58001.0, "mag": 17.0}]
    assert pick_fits_observation(lc, "first")["mjd"] == 58000.0


def test_pick_fits_observation_last():
    lc = [{"mjd": 58002.0, "mag": 18.0}, {"mjd": 58000.0, "mag": 19.0}, {"mjd": 58001.0, "mag": 17.0}]
    assert pick_fits_observation(lc, "last")["mjd"] == 58002.0


def test_pick_fits_observation_peak_is_brightest():
    lc = [{"mjd": 58002.0, "mag": 18.0}, {"mjd": 58000.0, "mag": 19.0}, {"mjd": 58001.0, "mag": 17.0}]
    assert pick_fits_observation(lc, "peak")["mjd"] == 58001.0


def test_pick_fits_observation_by_exact_mjd():
    lc = [{"mjd": 58002.0, "mag": 18.0}, {"mjd": 58000.0, "mag": 19.0}, {"mjd": 58001.0, "mag": 17.0}]
    assert pick_fits_observation(lc, "58002.0")["mjd"] == 58002.0


def test_pick_fits_observation_by_mjd_is_nearest_match():
    """A rounded or slightly-off MJD still resolves, so a shared link survives rounding."""
    lc = [{"mjd": 58002.0, "mag": 18.0}, {"mjd": 58000.0, "mag": 19.0}, {"mjd": 58001.0, "mag": 17.0}]
    assert pick_fits_observation(lc, "58001.4")["mjd"] == 58001.0


def test_pick_fits_observation_by_mjd_outside_the_light_curve():
    lc = [{"mjd": 58002.0, "mag": 18.0}, {"mjd": 58000.0, "mag": 19.0}]
    assert pick_fits_observation(lc, "59000")["mjd"] == 58002.0


def test_pick_fits_observation_by_mjd_empty_lc():
    assert pick_fits_observation([], "58001.4") is None


@pytest.mark.parametrize("fits_param", ["nan", "inf", "-inf"])
def test_pick_fits_observation_rejects_non_finite_mjd(fits_param):
    """`float()` accepts these, but `min()` over `abs(mjd - nan)` would return an arbitrary point."""
    lc = [{"mjd": 58002.0, "mag": 18.0}, {"mjd": 58000.0, "mag": 19.0}]
    assert pick_fits_observation(lc, fits_param) is None


async def test_fits_children_for_observation(summary_upstreams):
    with patch.object(viewer, "correct_date", AsyncMock()):
        children = await fits_children_for_observation(58000.0, "633207400004730", 796, 12, "zg", "dr24")
    info_text, ra_text, dec_text, cutout_text, js9_link, _, cutout_link, _, download_link, _, prod_link = _project(
        children
    )
    assert info_text == "FITS image for: zg, MJD 58000.00000"
    assert ra_text == "10.0"
    assert dec_text == "20.0"
    assert "size=449pix" in cutout_text
    assert js9_link == {"text": "Open in JS9", "href": js9_link["href"]}
    assert "ra=10.0" in js9_link["href"] and "dec=20.0" in js9_link["href"]
    # The cutout link must offer the very image the page shows, cutout query and all
    assert cutout_link["text"] == "Download cutout"
    assert cutout_link["href"] == cutout_text
    assert download_link["text"] == "Download full FITS"
    assert "_000796_zg_c" in download_link["href"]
    assert "size=449pix" not in download_link["href"]
    assert prod_link["text"] == "Product directory"


# The Dash clientside callback that hands the FITS cutout to JS9 only reacts to a `children`
# update on an *already-mounted* "fits-to-show" div (as a graph click produces) -- not to that
# div appearing for the first time with pre-populated content, which is what a naive `get_layout`
# implementation of `?fits=` produced. So the `?fits=` load is instead wired as a second trigger
# of the very callback the click uses, keyed off `oid` mounting -- a plain prop update on an
# already-present component, just like the click case.
#
# On that very first firing, nothing has "changed" from Dash's point of view (there is no prior
# value to diff against), so `ctx.triggered_id` is None rather than "oid" -- not "graph" either,
# so the fits-param branch must be the default, not something keyed on seeing "oid" specifically.
load_fits_for_graph_clicked = inspect.unwrap(viewer.load_fits_for_graph_clicked)


def _set_triggered(*prop_ids):
    return context_value.set(types.SimpleNamespace(triggered_inputs=[{"prop_id": p} for p in prop_ids]))


async def test_load_fits_for_graph_clicked_initial_mount_honours_fits_param(monkeypatch, summary_upstreams):
    """Reproduces the real page-load call: nothing "changed" yet, so `ctx.triggered_id` is None."""

    async def fake_get_plot_data(oid, dr, min_mjd=None, max_mjd=None):
        return {oid: [{"mjd": 58000.0, "mag": 18.0, "oid": oid, "fieldid": 796, "rcid": 12, "filter": "zg"}]}

    monkeypatch.setattr(viewer, "get_plot_data", fake_get_plot_data)

    token = _set_triggered()
    try:
        with patch.object(viewer, "correct_date", AsyncMock()):
            children, selected = await load_fits_for_graph_clicked(None, "633207400004730", "dr24", "?fits=last")
    finally:
        context_value.reset(token)
    *_, download_link, _, _ = _project(children)
    assert download_link["text"] == "Download full FITS"
    assert selected == {"mjd": 58000.0, "oid": "633207400004730"}


async def test_load_fits_for_graph_clicked_oid_trigger_honours_fits_param(monkeypatch, summary_upstreams):
    async def fake_get_plot_data(oid, dr, min_mjd=None, max_mjd=None):
        return {oid: [{"mjd": 58000.0, "mag": 18.0, "oid": oid, "fieldid": 796, "rcid": 12, "filter": "zg"}]}

    monkeypatch.setattr(viewer, "get_plot_data", fake_get_plot_data)

    token = _set_triggered("oid.children")
    try:
        with patch.object(viewer, "correct_date", AsyncMock()):
            children, selected = await load_fits_for_graph_clicked(None, "633207400004730", "dr24", "?fits=last")
    finally:
        context_value.reset(token)
    *_, download_link, _, _ = _project(children)
    assert download_link["text"] == "Download full FITS"
    assert selected == {"mjd": 58000.0, "oid": "633207400004730"}


async def test_load_fits_for_graph_clicked_oid_trigger_without_fits_param_prevents_update(summary_upstreams):
    token = _set_triggered("oid.children")
    try:
        with pytest.raises(PreventUpdate):
            await load_fits_for_graph_clicked(None, "633207400004730", "dr24", "")
    finally:
        context_value.reset(token)


async def test_load_fits_for_graph_clicked_click_trigger_still_works(summary_upstreams):
    data = {"points": [{"customdata": [58000.0, "633207400004730", 796, 12, "zg"]}]}
    token = _set_triggered("graph.clickData")
    try:
        with patch.object(viewer, "correct_date", AsyncMock()):
            children, selected = await load_fits_for_graph_clicked(data, "633207400004730", "dr24", "")
    finally:
        context_value.reset(token)
    *_, download_link, _, _ = _project(children)
    assert download_link["text"] == "Download full FITS"
    assert selected == {"mjd": 58000.0, "oid": "633207400004730"}


@pytest.mark.parametrize(
    "error",
    [
        httpx.HTTPStatusError("503", request=httpx.Request("GET", "https://x"), response=httpx.Response(503)),
        httpx.ReadTimeout("timed out"),
        ProductsListingError("no exposure directories"),
    ],
    ids=["status", "timeout", "empty-listing"],
)
async def test_load_fits_for_graph_clicked_reports_unavailable_listing(summary_upstreams, error):
    """A failed products listing must say so in the FITS panel instead of a silent callback 500."""
    data = {"points": [{"customdata": [58000.0, "633207400004730", 796, 12, "zg"]}]}
    token = _set_triggered("graph.clickData")
    try:
        with patch.object(viewer, "correct_date", AsyncMock(side_effect=error)):
            children, selected = await load_fits_for_graph_clicked(data, "633207400004730", "dr24", "")
    finally:
        context_value.reset(token)
    (message,) = children
    assert message.id == "fits-to-show-error"
    assert "MJD 58000.00000" in message.children
    assert "try again" in message.children
    assert selected == {"mjd": 58000.0, "oid": "633207400004730"}


# ---------------------------------------------------------------------------------------------
# The cross-hair over the observation whose FITS frame is on screen.
# ---------------------------------------------------------------------------------------------
#
# The cross-hair is positioned by a clientside callback, which cannot read the trace `x`/`y`
# arrays: plotly serializes those as base64 typed arrays. It reads the coordinates out of
# `customdata` instead, which stays a plain array of arrays -- so what these tests pin is the
# contract between the two sides, the only part of it that can go wrong silently.


def test_custom_data_indexes_point_past_the_identity_columns():
    """The x and y the cross-hair needs are appended after the identity columns, so the existing
    `mjd, oid, fieldid, rcid, fltr, *_ = point["customdata"]` unpacking keeps working."""
    assert viewer.CUSTOM_DATA[:2] == ["mjd", "oid"]
    assert viewer.CUSTOM_DATA_X == len(viewer.CUSTOM_DATA)
    assert viewer.CUSTOM_DATA_Y == len(viewer.CUSTOM_DATA) + 1


def test_crosshair_callback_javascript_has_the_indexes_substituted():
    """A rename of the placeholder would otherwise leave the JS referencing an undefined name,
    which fails silently in the browser -- the cross-hair simply never appears."""
    crosshair = [script for script in viewer.app._inline_scripts if "shapes" in script]

    assert len(crosshair) == 1
    assert "CUSTOM_DATA_INDEXES" not in crosshair[0]
    assert f"[0, 1, {viewer.CUSTOM_DATA_X}, {viewer.CUSTOM_DATA_Y}]" in crosshair[0]


# ---------------------------------------------------------------------------------------------
# set_figure -- the hover box over a light-curve point.
# ---------------------------------------------------------------------------------------------
#
# The hover rows are built by plotly express out of the x/y columns, the `color`/`symbol`/`size`
# dimensions and `hover_data`, in that order. Everything pinned here is a consequence of that
# ordering rather than of anything written literally in the template, so it can regress silently.
#
# The brightness error is not a row of its own: plotly.js appends the error bars to the brightness
# value itself (`mag=18.000 ± 0.050`), so listing the error columns in `hover_data` on top of that
# repeats them, detached from the value they belong to -- issue #745. `mark_size`, which encodes
# whether the point belongs to the current OID rather than anything measured, must not show up as
# a data row either.

set_figure = inspect.unwrap(viewer.set_figure)


def _hover_rows(figure) -> list[str]:
    """The left-hand labels of the hover box, in the order they are rendered."""
    template = figure.data[0].hovertemplate.replace("<extra></extra>", "")
    return [row.split("=", maxsplit=1)[0] for row in template.split("<br>")]


async def _figure(brightness_type="mag", lc_type="full", period=None):
    lc = [
        {
            "mjd": 58000.0 + i,
            "mag": 18.0 + 0.1 * i,
            "magerr": 0.05,
            "filter": "zr",
            "oid": "633207400004730",
            "fieldid": 633,
            "rcid": 12,
        }
        for i in range(3)
    ]
    lcs = {"633207400004730": plot_data(lc, mark_size=3)}
    if lc_type == "folded":
        lcs = {oid: folded_plot_data(one, period=period) for oid, one in lcs.items()}

    with (
        patch.object(viewer, "get_plot_data", AsyncMock(return_value=lcs)),
        patch.object(viewer, "get_folded_plot_data", AsyncMock(return_value=lcs)),
    ):
        figure, _message, _version = await set_figure(
            cur_oid="633207400004730",
            dr="dr24",
            neighbours=None,
            min_mjd=None,
            max_mjd=None,
            brightness_type=brightness_type,
            lc_type=lc_type,
            period=period,
            phase0=None,
            ref_mag_ids=[],
            ref_mag_values=[],
            ref_magerr_ids=[],
            ref_magerr_values=[],
            additional_lc_types=[],
            webgl_available="1",
            name_model=None,
            fit_params=None,
        )
    return figure


async def _figure_hover_rows(**kwargs):
    return _hover_rows(await _figure(**kwargs))


async def test_set_figure_hover_ends_at_the_brightness_and_the_date():
    assert await _figure_hover_rows() == ["filter", "oid", "mjd − 58000", "mag", "date"]


async def test_set_figure_hover_of_a_folded_curve_keeps_the_folded_times_after_the_brightness():
    rows = await _figure_hover_rows(lc_type="folded", period=1.5)
    assert rows == ["filter", "oid", "phase", "mag", "folded time", "mjd − 58000", "date"]


@pytest.mark.parametrize("lc_type,period", [("full", None), ("folded", 1.5)])
@pytest.mark.parametrize("brightness_type", ["mag", "flux", "diffmag", "diffflux"])
async def test_set_figure_hover_does_not_repeat_the_error_columns(brightness_type, lc_type, period):
    """The error bars are rendered by plotly.js next to the brightness value, so a row of their
    own is a duplicate -- and the one for an asymmetric error shows only half of it."""
    figure = await _figure(brightness_type=brightness_type, lc_type=lc_type, period=period)

    for column, label in viewer.BRIGHTERR_LABELS.items():
        assert column not in figure.data[0].hovertemplate
        assert label not in figure.data[0].hovertemplate


@pytest.mark.parametrize("lc_type,period", [("full", None), ("folded", 1.5)])
async def test_set_figure_keeps_asymmetric_diffmag_errors(lc_type, period):
    """`diffmag` is the one brightness with a separate minus error; the folded branch used to drop
    it and mirror the plus one instead."""
    figure = await _figure(brightness_type="diffmag", lc_type=lc_type, period=period)

    error_y = figure.data[0].error_y
    assert error_y.arrayminus is not None
    assert not error_y.symmetric


@pytest.mark.parametrize("lc_type,period", [("full", None), ("folded", 1.5)])
@pytest.mark.parametrize("brightness_type", ["mag", "flux", "diffmag", "diffflux"])
async def test_set_figure_rounds_the_brightness_in_the_hover(brightness_type, lc_type, period):
    """`yaxis.hoverformat` is what rounds the error bars too -- they are formatted by plotly.js
    with the y axis' hover format, not by anything in the template."""
    figure = await _figure(brightness_type=brightness_type, lc_type=lc_type, period=period)

    assert figure.layout.yaxis.hoverformat


@pytest.mark.parametrize("brightness_type", ["mag", "flux", "diffmag", "diffflux"])
async def test_set_figure_hover_never_shows_mark_size(brightness_type):
    assert "mark_size" not in await _figure_hover_rows(brightness_type=brightness_type)


def test_set_features_csv_link_bare():
    assert viewer.set_features_csv_link(1, "dr24", None, None, None) == "/dr24/features/1"


def test_set_features_csv_link_carries_the_version_and_the_mjd_range():
    """The link must download exactly what the Features section shows, so every input the
    features callback reads has to end up in the query."""
    url = viewer.set_features_csv_link(1, "dr24", "v0.2", 58000.5, 59000.0)

    assert url.startswith("/dr24/features/1?")
    assert sorted(url.split("?", 1)[1].split("&")) == ["max_mjd=59000.0", "min_mjd=58000.5", "version=v0.2"]


def test_set_features_csv_link_of_an_empty_mjd_range_prevents_update():
    """Matches `set_features_list`: an inverted range is a half-typed input, not a new link."""
    with pytest.raises(PreventUpdate):
        viewer.set_features_csv_link(1, "dr24", "latest", 59000.0, 58000.0)


# ---------------------------------------------------------------------------------------------
# get_panstarrs_lc_option -- https://github.com/snad-space/ztf-viewer/issues/150
#
# A stacked Pan-STARRS object can have no single-epoch detections, only upper limits. The option
# was offered anyway, and ticking it plotted nothing.
# ---------------------------------------------------------------------------------------------


def _panstarrs_row(n_detections):
    return Table(
        {
            "objID": [181862059718856450],
            "objName": ["PSO J205.9719+61.5548"],
            "raMean": [205.97189667],
            "decMean": [61.55477902],
            "separation": [0.73],
            "nDetections": [n_detections],
        }
    )[0]


async def _panstarrs_option(monkeypatch, n_detections):
    monkeypatch.setattr(viewer.find_ztf_oid, "get_coord", AsyncMock(return_value=(205.97, 61.55)))
    monkeypatch.setattr(
        viewer.PANSTARRS_DR2_QUERY, "find_closest", AsyncMock(return_value=_panstarrs_row(n_detections))
    )
    old = {"label": "Closest Pan-STARRS object, apparent", "value": "panstarrs", "disabled": False}
    return await viewer.get_panstarrs_lc_option(1, "dr24", old=old)


async def test_panstarrs_option_without_detections_is_disabled(monkeypatch):
    option = await _panstarrs_option(monkeypatch, 0)
    assert option["disabled"] is True
    assert "no detections" in option["label"]
    assert "PSO J205.9719+61.5548" in option["label"]


async def test_panstarrs_option_with_detections_stays_offered(monkeypatch):
    option = await _panstarrs_option(monkeypatch, 40)
    assert option["disabled"] is False
    assert "apparent" in _dump(option["label"])


# ---------------------------------------------------------------------------------------------
# find_neighbours -- https://github.com/snad-space/ztf-viewer/issues/440
#
# One list of every OID in the circle. It used to be two, "different passband, same field" and
# "different field", and a twin sharing both the field and the passband fell between them.
# ---------------------------------------------------------------------------------------------


_CENTER_OID = "794208200022136"


def _circle_around_the_center():
    return {
        _CENTER_OID: {"meta": {"filter": "zr", "fieldid": 794}, "separation": 0.0},
        # The twin from the issue: the same field and passband, a different OID.
        "794208200041246": {"meta": {"filter": "zr", "fieldid": 794}, "separation": 0.4},
        "763208200011111": {"meta": {"filter": "zr", "fieldid": 763}, "separation": 0.8},
        "794208100013151": {"meta": {"filter": "zg", "fieldid": 794}, "separation": 0.6},
    }


async def _neighbours(monkeypatch, radius=1.0):
    monkeypatch.setattr(viewer.find_ztf_oid, "get_coord", AsyncMock(return_value=(123.4, 56.7)))
    monkeypatch.setattr(viewer.find_ztf_oid, "get_meta", AsyncMock(return_value={"filter": "zr", "fieldid": 794}))
    monkeypatch.setattr(viewer.find_ztf_circle, "find", AsyncMock(return_value=_circle_around_the_center()))
    return await find_neighbours(radius, _CENTER_OID, "dr24")


async def test_neighbours_list_every_other_oid_closest_first(monkeypatch):
    children = await _neighbours(monkeypatch)
    assert [div.id for div in children] == [
        "neighbour-794208200041246",
        "neighbour-794208100013151",
        "neighbour-763208200011111",
    ]


async def test_neighbours_leave_out_the_object_itself(monkeypatch):
    children = await _neighbours(monkeypatch)
    assert f"neighbour-{_CENTER_OID}" not in [div.id for div in children]


async def test_neighbour_oids_reads_the_oids_back_off_the_rendered_list(monkeypatch):
    children = await _neighbours(monkeypatch)
    rendered = json.loads(_dump(children))
    assert viewer.neighbour_oids(rendered) == frozenset(_circle_around_the_center()) - {_CENTER_OID}


async def test_neighbours_name_the_passband_only_when_it_differs(monkeypatch):
    """The centre is zr, so only the zg neighbour is worth naming."""
    children = await _neighbours(monkeypatch)
    assert [_project(div.children)[-1] for div in children] == [
        " (0.400″)",  # 794208200041246, zr like the centre
        " (0.600″, zg)",  # 794208100013151
        " (0.800″)",  # 763208200011111, zr again -- a different field is not a different band
    ]


async def test_neighbours_report_a_non_positive_radius(monkeypatch):
    assert "positive" in _dump(await _neighbours(monkeypatch, radius=0))
