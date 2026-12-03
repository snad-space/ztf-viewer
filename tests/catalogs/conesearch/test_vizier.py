import pytest
from astropy.coordinates import SkyCoord
from requests import HTTPError

from ztf_viewer.catalogs import unavailable_catalogs
from ztf_viewer.catalogs.conesearch import GCVS_QUERY
from ztf_viewer.config import VIZIER_SERVERS
from ztf_viewer.mirrors import Mirrors

HZ_HER = SkyCoord("16h57m49.81s +35d20m32.5s")


@pytest.fixture
def no_down_hosts():
    servers = GCVS_QUERY._servers
    # A live query may have marked a host down for real.
    for server in servers.servers:
        unavailable_catalogs.discard(servers._key(server))
    yield servers
    for server in servers.servers:
        unavailable_catalogs.discard(servers._key(server))


def test_down_host_falls_over_to_the_mirror(monkeypatch):
    servers = Mirrors("VizieR test", ["main", "mirror"])
    monkeypatch.setattr(GCVS_QUERY, "_servers", servers)
    asked = []

    class Client:
        def __init__(self, server):
            self.server = server

        def query_region(self, coord, radius, catalog):
            asked.append(self.server)
            if self.server == "main":
                raise HTTPError("404 Client Error: Not Found")
            return catalog

    monkeypatch.setattr(GCVS_QUERY, "_clients", {server: Client(server) for server in servers.servers})
    try:
        assert GCVS_QUERY._query_region(HZ_HER, radius="10s") == GCVS_QUERY._vizier_catalog
        assert GCVS_QUERY._query_region(HZ_HER, radius="10s") == GCVS_QUERY._vizier_catalog
        assert asked == ["main", "mirror", "mirror"]
    finally:
        unavailable_catalogs.discard(servers._key("main"))


def test_link_goes_to_the_mirror_while_the_main_host_is_down(no_down_hosts):
    main, mirror = no_down_hosts.servers[:2]
    assert GCVS_QUERY.get_url("HZ Her").startswith(f"//{main}/viz-bin/VizieR-6?")
    unavailable_catalogs.add(no_down_hosts._key(main))
    assert GCVS_QUERY.get_url("HZ Her").startswith(f"//{mirror}/viz-bin/VizieR-6?")


@pytest.mark.parametrize("server", VIZIER_SERVERS)
def test_live_hosts_find_hz_her(server):
    tables = GCVS_QUERY._clients[server].query_region(HZ_HER, radius="10s", catalog=GCVS_QUERY._vizier_catalog)
    assert list(tables[0]["GCVS"]) == ["HZ Her"]
