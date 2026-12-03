from typing import ClassVar

import numpy as np

from ztf_viewer.catalogs.conesearch._base import ValueWithUncertaintyColumn, _BaseHatsQuery
from ztf_viewer.catalogs.conesearch.gaia_dr4 import gaia_dr4_url


class GaiaDr4Query(_BaseHatsQuery):
    id_column = "source_id"
    _table_ra = "ra"
    _ra_unit = "deg"
    _table_dec = "dec"
    columns: ClassVar[dict] = {
        "__link": "Source ID",
        "separation": "Sep, arcsec",
        "_parallax": "parallax, mas",
        "_pmra": "pm RA, mas/yr",
        "_pmdec": "pm Dec, mas/yr",
        "ag": "A_G, mag",
        "teff": "Teff, K",
        "logg": "lg(g)",
        "mh": "[M/H]",
        "classprob_dsc_combmod_quasar": "quasar prob",
        "classprob_dsc_combmod_galaxy": "galaxy prob",
        "classprob_dsc_combmod_star": "single star prob",
    }

    _prob_class_column = "classifications"
    _prob_class_columns: ClassVar[dict] = {"": _prob_class_column}
    _prob_class_sources: ClassVar[dict] = {
        "Quasar": "classprob_dsc_combmod_quasar",
        "galaxy": "classprob_dsc_combmod_galaxy",
        "single star": "classprob_dsc_combmod_star",
    }

    _hats_url = "/gaia_dr4/gaia_dr4_gaia_source"
    _hats_columns = (
        "source_id",
        "ra",
        "dec",
        "parallax",
        "parallax_error",
        "pmra",
        "pmra_error",
        "pmdec",
        "pmdec_error",
        "ag",
        "teff",
        "logg",
        "mh",
        *_prob_class_sources.values(),
    )

    _value_with_uncertainty_columns: ClassVar[list] = [
        ValueWithUncertaintyColumn(value=value, uncertainty=f"{value}_error") for value in ("parallax", "pmra", "pmdec")
    ]

    async def add_prob_class_columns(self, table):
        table[self._prob_class_column] = [{} for _ in range(len(table))]
        for row in table:
            for pretty_name, column_name in self._prob_class_sources.items():
                if (prob := row[column_name]) is None or prob is np.ma.masked:
                    continue
                row[self._prob_class_column][pretty_name] = prob

    def get_url(self, id, row=None):
        return gaia_dr4_url(id)
