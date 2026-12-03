import pytest
import requests
from astropy.coordinates.name_resolve import NameResolveError

from ztf_viewer.catalogs import sesame, unavailable_catalogs
from ztf_viewer.mirrors import Mirrors

# Sesame's ICRS line, the only one get_icrs_coordinates reads.
FOUND = "%J 83.6324 +22.0174\n"


def response(status, text=""):
    resp = requests.Response()
    resp.status_code = status
    resp._content = text.encode()
    return resp


@pytest.fixture
def fake_hosts(monkeypatch):
    """Sesame on fake hosts "main" and "mirror", answering through ``handler(host)``."""
    servers = Mirrors("Sesame test", ["https://main", "https://mirror"], errors=sesame._servers.errors)
    monkeypatch.setattr(sesame, "_servers", servers)
    asked = []

    def serve(handler):
        def get(url, timeout):
            host = url.split("/")[2]
            asked.append(host)
            return handler(host)

        monkeypatch.setattr(sesame.requests, "get", get)
        return asked

    yield serve
    for server in servers.servers:
        unavailable_catalogs.discard(servers._key(server))


def test_name_is_resolved(fake_hosts):
    asked = fake_hosts(lambda host: response(200, FOUND))
    coord = sesame.get_icrs_coordinates("M1")
    assert coord.ra.deg == pytest.approx(83.6324)
    assert coord.dec.deg == pytest.approx(22.0174)
    assert asked == ["main"]


def test_down_host_falls_over_to_the_mirror(fake_hosts):
    asked = fake_hosts(lambda host: response(503) if host == "main" else response(200, FOUND))
    sesame.get_icrs_coordinates("M1")
    sesame.get_icrs_coordinates("M1")
    assert asked == ["main", "mirror", "mirror"]


def test_unknown_name_is_not_found_without_asking_the_mirror(fake_hosts):
    asked = fake_hosts(lambda host: response(200, ""))
    with pytest.raises(NameResolveError):
        sesame.get_icrs_coordinates("nonexistent xyz")
    assert asked == ["main"]


def test_every_host_down_is_a_name_resolve_error(fake_hosts):
    def handler(host):
        raise requests.ConnectTimeout(f"{host} timed out")

    fake_hosts(handler)
    with pytest.raises(NameResolveError, match="mirror timed out"):
        sesame.get_icrs_coordinates("M1")


@pytest.mark.parametrize("server", sesame.SESAME_SERVERS)
def test_live_hosts_resolve(server, monkeypatch):
    monkeypatch.setattr(sesame, "_servers", Mirrors("Sesame live test", [server], errors=()))
    coord = sesame.get_icrs_coordinates("SN 2011fe")
    assert coord.ra.deg == pytest.approx(210.7738, abs=1e-3)
    assert coord.dec.deg == pytest.approx(54.2737, abs=1e-3)
