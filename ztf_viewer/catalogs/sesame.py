import re
import urllib.parse

import requests
from astropy.coordinates import SkyCoord
from astropy.coordinates.name_resolve import NameResolveError

from ztf_viewer.config import SESAME_SERVERS, SESAME_TIMEOUT
from ztf_viewer.mirrors import Mirrors, MirrorsUnavailable

# ICRS J2000 position in degrees, e.g. "%J 83.63240000 +22.01740000 = 05 34 31.8 +22 01 03"
_ICRS_LINE = re.compile(r"^%J\s+([0-9.]+)\s+([+\-0-9.]+)", re.MULTILINE)

_servers = Mirrors("Sesame", SESAME_SERVERS)


def _query(server, name):
    # requests follows CDS's redirect to a mirror while its own Sesame is down.
    response = requests.get(f"{server}/SNV?{urllib.parse.quote(name)}", timeout=SESAME_TIMEOUT)
    response.raise_for_status()
    return response.text


def get_icrs_coordinates(name):
    """astropy's `get_icrs_coordinates`, with hosts failing over through `Mirrors`."""
    try:
        text = _servers.call(lambda server: _query(server, name))
    except MirrorsUnavailable as e:
        raise NameResolveError(str(e)) from e
    match = _ICRS_LINE.search(text)
    if match is None:
        raise NameResolveError(f"Unable to find coordinates for name '{name}'")
    ra, dec = match.groups()
    return SkyCoord(float(ra), float(dec), unit="deg", frame="icrs")
