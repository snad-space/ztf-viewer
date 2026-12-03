from typing import ClassVar

import numpy as np

from ztf_viewer.catalogs.conesearch._base import (
    ValueWithIntervalColumn,
    ValueWithUncertaintyColumn,
    _BaseVizierQuery,
)


class GaiaDr3Query(_BaseVizierQuery):
    id_column = "Source"
    columns: ClassVar[dict] = {
        "__link": "Source ID",
        "separation": "Sep, arcsec",
        "_A0": "A(λ=5477Å), mag",
        "_Teff": "Teff, K",
        "_logg": "lg(g)",
        "_[Fe/H]": "[Fe/H]",
        "_Plx": "parallax, mas",
        "_pmRA": "pm RA, mas/yr",
        "_pmDE": "pm Dec, mas/yr",
        "PQSO": "quasar prob",
        "PGal": "galaxy prob",
        "PSS": "single star prob",
    }

    _prob_class_column = "classifications"
    _prob_class_columns: ClassVar[dict] = {"": _prob_class_column}

    _vizier_columns: ClassVar[list] = [
        id_column,
        "Teff",
        "b_Teff",
        "B_Teff",
        "logg",
        "b_logg",
        "B_logg",
        "[Fe/H]",
        "b_[Fe/H]",
        "B_[Fe/H]",
        "A0",
        "b_A0",
        "B_A0",
        "Plx",
        "e_Plx",
        "pmRA",
        "e_pmRA",
        "pmDE",
        "e_pmDE",
        "PQSO",
        "PGal",
        "PSS",
    ]
    _vizier_catalog = "I/355/gaiadr3"

    _value_with_interval_columns: ClassVar[list] = [
        ValueWithIntervalColumn(value="A0"),
        ValueWithIntervalColumn(value="Teff", float_decimal_digits=1),
        ValueWithIntervalColumn(value="logg"),
        ValueWithIntervalColumn(name="_[Fe/H]", value="[Fe/H]", lower="b_[Fe/H]", upper="B_[Fe/H]"),
    ]
    _value_with_uncertainty_columns: ClassVar[list] = [
        ValueWithUncertaintyColumn(value="Plx"),
        ValueWithUncertaintyColumn(value="pmRA"),
        ValueWithUncertaintyColumn(value="pmDE"),
    ]

    async def add_prob_class_columns(self, table):
        table["classifications"] = [{} for _ in range(len(table))]
        for row in table:
            for pretty_name, column_name in [("Quasar", "PQSO"), ("galaxy", "PGal"), ("single star", "PSS")]:
                if (prob := row[column_name]) is None or prob is np.ma.masked:
                    continue
                row["classifications"][pretty_name] = prob
