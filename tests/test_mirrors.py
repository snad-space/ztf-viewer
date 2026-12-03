import pytest
from requests import RequestException

from ztf_viewer import mirrors
from ztf_viewer.mirrors import Mirrors
from ztf_viewer.ttl_set import RedisTTLStringSet


@pytest.fixture(autouse=True)
def no_down_hosts():
    # Down hosts live in the process-wide unavailable_catalogs set.
    mirrors.unavailable_catalogs.clear()
    yield
    mirrors.unavailable_catalogs.clear()


@pytest.fixture
def servers():
    return Mirrors("Test", ["main", "mirror"])


def main_is_down(asked):
    def query(server):
        asked.append(server)
        if server == "main":
            raise ConnectionError("main is down")
        return server

    return query


def test_failed_host_falls_over_to_the_mirror_and_is_skipped_after(servers):
    asked = []
    query = main_is_down(asked)
    assert servers.call(query) == "mirror"
    assert servers.call(query) == "mirror"
    assert asked == ["main", "mirror", "mirror"], "the failed host is not asked again while it is marked down"


async def test_async_failed_host_falls_over_to_the_mirror_and_is_skipped_after(servers):
    asked = []
    query = main_is_down(asked)

    async def aquery(server):
        return query(server)

    assert await servers.acall(aquery) == "mirror"
    assert await servers.acall(aquery) == "mirror"
    assert asked == ["main", "mirror", "mirror"]


def test_error_outside_errors_is_not_a_failover(servers):
    asked = []

    def query(server):
        asked.append(server)
        raise ValueError("bad query")

    with pytest.raises(ValueError):
        servers.call(query)
    assert asked == ["main"]
    assert servers.available() == ["main", "mirror"]


def test_every_host_down_is_reported_and_all_are_tried_again(servers):
    asked = []

    def query(server):
        asked.append(server)
        raise ConnectionError(f"{server} is down")

    # A RequestException, which catalog queries turn into CatalogUnavailable.
    with pytest.raises(RequestException, match="mirror is down"):
        servers.call(query)
    assert asked == ["main", "mirror"]

    # Every host is marked down now, which must mean try them all again, not none.
    with pytest.raises(RequestException, match="mirror is down"):
        servers.call(query)
    assert asked == ["main", "mirror", "main", "mirror"]


def test_redis_down_hosts_are_shared_between_processes(redisdb, monkeypatch):
    monkeypatch.setattr(mirrors, "unavailable_catalogs", RedisTTLStringSet(60, client=redisdb))

    # Two instances stand for two workers: one hits the dead host, the other skips it.
    Mirrors("Test", ["main", "mirror"]).call(main_is_down([]))
    assert Mirrors("Test", ["main", "mirror"]).available() == ["mirror"]
    assert Mirrors("Other", ["main", "mirror"]).available() == ["main", "mirror"]
