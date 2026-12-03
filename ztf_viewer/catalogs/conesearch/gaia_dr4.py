import importlib.resources
import urllib.parse
from typing import ClassVar

import numpy as np
import pandas as pd
from astropy.table import Table
from astropy.time import Time, TimeDelta
from nested_pandas import NestedFrame

from ztf_viewer.catalogs.conesearch._base import _BaseHatsQuery, _BaseLightCurveQuery
from ztf_viewer.exceptions import NotFound
from ztf_viewer.util import LGE_25

BANDS = ("G", "BP", "RP")

# Observation times are TCB days since this epoch
GAIA_TIME_EPOCH = Time("2010-01-01T00:00:00", scale="tcb")

# AB zero-points and their errors of the official DR4 passbands (v3.5), zeropt_v3.5.txt of
# https://www.cosmos.esa.int/web/gaia/dr4-passbands
AB_ZP = {"G": 25.7189, "BP": 25.3230, "RP": 25.1277}
AB_ZP_ERR = {"G": 0.0015, "BP": 0.0021, "RP": 0.0015}

# Quality flag bits, from the epoch_photometry datamodel of the DR4 documentation, 25.12.1
TRANSIT_PROC_BAD_BITS = (1 << 14) | (1 << 15)  # initial centroid problems, attitude issues
NO_WINDOW_ACQ_BIT = {"BP": 1 << 3, "RP": 1 << 2}
# no calibration, calibration failed, excluded from the mean by flags, satellite event,
# unrecoverable truncation; not bit 7, outlier rejection, which would clip a variable's real changes
XP_CCD_PROC_BAD_BITS = (1 << 3) | (1 << 5) | (1 << 6) | (1 << 8) | (1 << 13)
XP_CCD_PROC_COLUMN = {"BP": "phot_ccd_proc_flags_10", "RP": "phot_ccd_proc_flags_11"}
XP_CCD_INFO_BAD_BITS = (1 << 0) | (1 << 1)  # numerical saturation, hot column
XP_CCD_INFO_COLUMN = {"BP": "xp_ccd_info_flags_0", "RP": "xp_ccd_info_flags_1"}
SATELLITE_EVENT_BIT = 1 << 8
AF_CCD_PROC_COLUMNS = tuple(f"phot_ccd_proc_flags_{i}" for i in range(1, 10))
FLAG_COLUMNS = (
    "g_n_obs",
    "transit_acq_flags",
    "transit_proc_flags",
    *AF_CCD_PROC_COLUMNS,
    *XP_CCD_PROC_COLUMN.values(),
    *XP_CCD_INFO_COLUMN.values(),
)
_INTEGER_COLUMNS = frozenset({"source_id", *FLAG_COLUMNS})

_RENORMALIZATION_FILES = {
    "G": "AdditionalErrorsGfov.csv",
    "BP": "AdditionalErrorsBp.csv",
    "RP": "AdditionalErrorsRp.csv",
}


def _load_additional_flux_errors() -> dict[str, tuple[np.ndarray, np.ndarray]]:
    """Per band, bin-centre archive magnitudes and the flux error to add in quadrature there.

    https://www.cosmos.esa.int/web/gaia/dr4-coefficients-for-photometric-error-renormalization
    """
    data = importlib.resources.files(__package__) / "data" / "gaia_dr4_error_renormalization"
    tables = {}
    for band, filename in _RENORMALIZATION_FILES.items():
        with (data / filename).open() as fh:
            df = pd.read_csv(fh)
        tables[band] = (df.iloc[:, 0].to_numpy(dtype=float), df["AdditionalFluxError"].to_numpy(dtype=float))
    return tables


ADDITIONAL_FLUX_ERRORS = _load_additional_flux_errors()


def gaia_dr4_url(source_id) -> str:
    """The source's page in the DR4 browser."""
    return f"https://bhumi.flatironinstitute.org/dr4/?{urllib.parse.urlencode({'source_id': source_id})}"


def _has_any_bit(values, bits) -> np.ndarray:
    return (np.asarray(values, dtype=np.int64) & bits) != 0


class GaiaDr4EpochPhotometryQuery(_BaseHatsQuery, _BaseLightCurveQuery):
    """Gaia DR4 epoch photometry in G, BP and RP.

    A row is one source, its transits packed into the `lightcurve` struct. A transit carries all
    three bands, each with its own time; each band is a separate point and is kept or dropped on
    its own flags, so a transit with a bad BP still gives its G and RP.
    """

    id_column = "source_id"
    _table_ra = "ra"
    _ra_unit = "deg"
    _table_dec = "dec"
    columns: ClassVar[dict] = {
        "__link": "Source ID",
        "separation": "Separation, arcsec",
        "n_obs": "Number of observations",
    }

    _hats_url = "/gaia_dr4/gaia_dr4_epoch_photometry"
    _hats_columns = (
        ("source_id", "ra", "dec")
        + tuple(
            f"lightcurve.{band.lower()}_{column}"
            for band in BANDS
            for column in ("obs_time", "flux", "flux_error", "mag")
        )
        + tuple(f"lightcurve.{column}" for column in FLAG_COLUMNS)
    )

    def _table_from_rows(self, df: NestedFrame) -> Table:
        """One row per source, its usable observations packed into a light curve."""
        objects = NestedFrame.from_flat(
            self._observations(df),
            base_columns=["ra", "dec"],
            nested_columns=["oid", "mjd", "mag", "magerr", "filter"],
            on="source_id",
            name="light_curve",
        )
        if len(objects) == 0:
            raise NotFound
        objects["n_obs"] = objects["light_curve"].len()

        table = Table.from_pandas(objects.drop(columns="light_curve").reset_index())
        table["light_curve"] = objects["light_curve"].to_numpy()
        return table

    @staticmethod
    def _good_band(transits: pd.DataFrame, band: str) -> np.ndarray:
        """Whether each transit's `band` measurement passes the DR4 quality flags."""
        good = ~_has_any_bit(transits["transit_proc_flags"], TRANSIT_PROC_BAD_BITS)
        if band == "G":
            # zero means every AF CCD was discarded; the rest are already left out of the average
            good &= transits["g_n_obs"].to_numpy() > 0
            for column in AF_CCD_PROC_COLUMNS:
                good &= ~_has_any_bit(transits[column], SATELLITE_EVENT_BIT)
        else:
            good &= ~_has_any_bit(transits["transit_acq_flags"], NO_WINDOW_ACQ_BIT[band])
            good &= ~_has_any_bit(transits[XP_CCD_PROC_COLUMN[band]], XP_CCD_PROC_BAD_BITS)
            good &= ~_has_any_bit(transits[XP_CCD_INFO_COLUMN[band]], XP_CCD_INFO_BAD_BITS)
        return good

    @classmethod
    def _observations(cls, df: NestedFrame) -> pd.DataFrame:
        """Every usable observation of every source, one per band per transit, in time order."""
        flat = df.explode("lightcurve")
        # Arrow-backed nullable columns to plain numpy: NaN for a missing value, 0 for a missing flag
        transits = pd.DataFrame(
            {
                column: (
                    flat[column].to_numpy(dtype=np.int64, na_value=0)
                    if column in _INTEGER_COLUMNS
                    else flat[column].to_numpy(dtype=float, na_value=np.nan)
                )
                for column in flat.columns
            }
        )
        per_band = []
        for band in BANDS:
            b = band.lower()
            good = (
                cls._good_band(transits, band)
                & np.isfinite(transits[f"{b}_obs_time"])
                & (transits[f"{b}_flux"] > 0)
                & (transits[f"{b}_flux_error"] > 0)
            )
            t = transits[good]
            flux = t[f"{b}_flux"].to_numpy()

            centres, additional = ADDITIONAL_FLUX_ERRORS[band]
            # Keyed by the archive magnitude; np.interp clamps at the table ends, as prescribed
            flux_error = np.hypot(t[f"{b}_flux_error"], np.interp(t[f"{b}_mag"], centres, additional))

            per_band.append(
                pd.DataFrame(
                    {
                        "source_id": t["source_id"],
                        "ra": t["ra"],
                        "dec": t["dec"],
                        "time": t[f"{b}_obs_time"],
                        "mag": AB_ZP[band] - 2.5 * np.log10(flux),
                        "magerr": np.hypot(LGE_25 * flux_error / flux, AB_ZP_ERR[band]),
                        # The rest of the app prefixes the bands with the survey, so they get their own colour
                        "filter": f"gaia_{band}",
                    }
                )
            )
        obs = pd.concat(per_band, ignore_index=True)

        obs["oid"] = obs["source_id"]
        obs["mjd"] = (GAIA_TIME_EPOCH + TimeDelta(obs["time"].to_numpy(), format="jd")).utc.mjd
        return obs.drop(columns="time").sort_values("mjd")

    async def light_curve(self, id, row=None):
        """The observations `_table_from_rows` packed for this row, or the source's looked up by ID."""
        if row is None:
            await self._raise_if_unavailable_async()
            df = await self._api_query(filters=f"source_id == {int(id)}")
            row = self._table_from_rows(df)[0]
        return row["light_curve"].to_dict("records")

    def get_url(self, id, row=None):
        return gaia_dr4_url(id)
