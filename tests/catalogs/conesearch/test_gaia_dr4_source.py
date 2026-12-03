"""Gaia DR4 source table: DSC probabilities as classifications.

A missing probability comes back masked; comparing it against `None` once let it through into the
classifications, rendered as "--%" (issue #310).
"""

import pytest
from astropy.table import Table
from numpy import ma

from ztf_viewer.catalogs.conesearch import GAIA_DR4

# RR Lyr itself
_RA = 291.3662
_DEC = 42.7844


async def test_add_prob_class_columns_skips_masked_probability():
    table = Table(
        {
            "classprob_dsc_combmod_quasar": ma.array([0.706, 0.0], mask=[False, True]),
            "classprob_dsc_combmod_galaxy": ma.array([0.0, 0.0], mask=[True, True]),
            "classprob_dsc_combmod_star": ma.array([0.0, 0.5], mask=[True, False]),
        }
    )

    await GAIA_DR4.add_prob_class_columns(table)

    assert table["classifications"][0] == {"Quasar": pytest.approx(0.706)}
    assert table["classifications"][1] == {"single star": pytest.approx(0.5)}


async def test_live_cone_search_finds_a_star():
    table = await GAIA_DR4.find(_RA, _DEC, 10.0)

    closest = table[0]
    assert closest["source_id"] == 2125982599343482624
    assert max(closest["classifications"], key=closest["classifications"].get) == "single star"
