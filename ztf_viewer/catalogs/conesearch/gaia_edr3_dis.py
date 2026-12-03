from typing import ClassVar

from astropy import units

from ztf_viewer.catalogs.conesearch._base import (
    ValueWithIntervalColumn,
    _BaseVizierQuery,
)


class GaiaEdr3Dis(_BaseVizierQuery):
    """Gaia eDR3 distances from Bailer-Jones et al 2021

    https://ui.adsabs.harvard.edu/?#abs/2021AJ....161..147B
    """

    id_column = "Source"
    # A Gaia source ID, which the Gaia DR4 table already gives the summary's names
    summary_name = False
    columns: ClassVar[dict] = {
        "__link": "Source ID",
        "separation": "Separation, arcsec",
        "_rgeo": "Geometric distance, pc",
        "_rpgeo": "Photogeometric distance, pc",
    }

    _vizier_columns: ClassVar[list] = ["Source", "rgeo", "b_rgeo", "B_rgeo", "rpgeo", "b_rpgeo", "B_rpgeo", "Flag"]
    _vizier_catalog = "I/352/gedr3dis"

    _value_with_interval_columns: ClassVar[list] = [
        ValueWithIntervalColumn(value="rgeo"),
        ValueWithIntervalColumn(value="rpgeo"),
    ]

    def add_distance_column(self, table):
        table["__distance"] = [x * units.pc for x in table["rgeo"]]
