from functools import partial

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

EXTERNAL_LC_DATA = {
    "fink_ztf": partial(FINK_ZTF_QUERY.closest_light_curve_by_oid, fail_on_empty=False, fail_on_unavailable=False),
    "fink_lsst": partial(FINK_LSST_QUERY.closest_light_curve_by_oid, fail_on_empty=False, fail_on_unavailable=False),
    "gaia": partial(
        GAIA_DR4_EPOCH_PHOTOMETRY.closest_light_curve_by_oid, fail_on_empty=False, fail_on_unavailable=False
    ),
    "panstarrs": partial(
        PANSTARRS_DR2_QUERY.closest_light_curve_by_oid, fail_on_empty=False, fail_on_unavailable=False
    ),
    "zubercal": partial(ZUBERCAL_QUERY.closest_light_curve_by_oid, fail_on_empty=False, fail_on_unavailable=False),
    "tess": partial(TESS_QUERY.closest_light_curve_by_oid, fail_on_empty=False, fail_on_unavailable=False),
    "skymapper": partial(
        SKYMAPPER_DR4_QUERY.closest_light_curve_by_oid, fail_on_empty=False, fail_on_unavailable=False
    ),
    "macho": partial(MACHO_QUERY.closest_light_curve_by_oid, fail_on_empty=False, fail_on_unavailable=False),
}

ADDITIONAL_LC_SEARCH_RADIUS_ARCSEC = 5.0

# Where a catalog wants a tighter cone than the shared default: the HATS catalogs are queried
# through a service that reads the photometry itself, so a wider cone costs far more than a
# neighbour is worth.
LC_SEARCH_RADIUS_ARCSEC = frozendict({"zubercal": 1.0, "tess": 1.0, "skymapper": 1.0, "macho": 1.0})


def lc_search_radius_arcsec(name: str) -> float:
    return LC_SEARCH_RADIUS_ARCSEC.get(name, ADDITIONAL_LC_SEARCH_RADIUS_ARCSEC)


def parse_external_lc_names(values: list[str]) -> list[str]:
    """External light-curve names asked for by a repeated `lc=` query parameter.

    Both `lc=fink_ztf&lc=gaia` and `lc=fink_ztf,gaia` are accepted, and unknown names are dropped
    rather than raising, exactly as the page's own `?lc=` parameter does.
    """
    requested = {name.strip().lower() for value in values for name in value.split(",")}
    return [name for name in EXTERNAL_LC_DATA if name in requested]


def external_lc_data(names) -> frozendict:
    """The `external_data` mapping `get_plot_data` takes for the named light curves."""
    return frozendict({name: frozendict({"radius_arcsec": lc_search_radius_arcsec(name)}) for name in names})
