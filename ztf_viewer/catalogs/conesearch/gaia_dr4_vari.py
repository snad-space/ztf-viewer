from typing import ClassVar

import numpy as np

from ztf_viewer.catalogs.conesearch._base import _BaseHatsQuery
from ztf_viewer.catalogs.conesearch.gaia_dr4 import gaia_dr4_url

# classifier_best_class_name values, named after the prob_* column descriptions of
# vari_classifier_result in the DR4 datamodel, 25.19.4
CLASS_NAMES = {
    "ACV": "α² CVn",
    "ACYG": "α Cyg",
    "AGN": "AGN",
    "BCEP": "β Cep",
    "BE|GCAS": "Be / γ Cas",
    "BLAP": "BLAP",
    "BLAZAR": "blazar",
    "CEP": "Cepheid",
    "CP": "chemically peculiar",
    "CV": "cataclysmic variable",
    "DSCT|SXPHE": "δ Sct / SX Phe",
    "ECL": "eclipsing binary",
    "ELL": "ellipsoidal",
    "EP": "planetary transit",
    "GALAXY": "galaxy",
    "GDOR": "γ Dor",
    "HB": "heartbeat",
    "L": "slow irregular",
    "LPV": "long-period variable",
    "MICROLENSING": "microlensing",
    "N": "nova",
    "RCB": "R CrB",
    "RR": "RR Lyrae",
    "RS": "RS CVn",
    "S": "short-timescale",
    "SDB": "sdB pulsator",
    "SDOR": "S Dor",
    "SN": "supernova",
    "SOLARLIKE": "solar-like",
    "SPB": "SPB",
    "SXARI": "SX Ari",
    "SYST": "symbiotic",
    "WD": "white dwarf",
    "WR": "Wolf-Rayet",
    "YSO": "YSO",
    "ZZLEP": "ZZ Lep",
}


class GaiaDr4VariClassifierQuery(_BaseHatsQuery):
    """Supervised variability classification of Gaia DR4, the one-versus-rest classifier.

    Ovr is the classifier published for every source, so a source has one row; the -Cv rows exist
    only for training sources and the multiclass ones are preliminary (datamodel, 25.19.4).
    """

    id_column = "source_id"
    # Same source_id as the Gaia DR4 table, already in the summary's names
    summary_name = False
    _table_ra = "ra"
    _ra_unit = "deg"
    _table_dec = "dec"
    columns: ClassVar[dict] = {
        "__link": "Source ID",
        "separation": "Sep, arcsec",
        "class": "Best class",
        "classifier_best_class_prob": "Probability",
        "training": "Used in training",
    }

    _prob_class_column = "classifications"
    _prob_class_columns: ClassVar[dict] = {"": _prob_class_column}

    _hats_url = "/gaia_dr4/gaia_dr4_vari_classifier_result"
    _hats_columns = (
        "source_id",
        "ra",
        "dec",
        "classifier_best_class_name",
        "classifier_best_class_prob",
        "used_in_training",
    )
    _hats_filter = "classifier_name == 'Ovr'"

    def _table_from_rows(self, df):
        table = super()._table_from_rows(df)
        table["class"] = [CLASS_NAMES.get(name, name) for name in table["classifier_best_class_name"]]
        table["training"] = ["yes" if used else "no" for used in table["used_in_training"]]
        return table

    async def add_prob_class_columns(self, table):
        table[self._prob_class_column] = [
            {} if not name or prob is np.ma.masked else {name: prob}
            for name, prob in zip(table["class"], table["classifier_best_class_prob"])
        ]

    def get_url(self, id, row=None):
        return gaia_dr4_url(id)
