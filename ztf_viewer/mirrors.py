import logging

from requests import RequestException

from ztf_viewer.catalogs.unavailable_catalogs import unavailable_catalogs, unavailable_catalogs_async

logger = logging.getLogger(__name__)


class MirrorsUnavailable(RequestException):
    """No mirror answered; a RequestException so catalog queries report the catalog unavailable."""


class Mirrors:
    """Hosts of one service, main first; a host that failed is skipped while it is in ``unavailable_catalogs``.

    ``errors`` are the exceptions that mean "this host is down, try the next one"; anything else
    propagates from the first host that raised it.
    """

    def __init__(self, name, servers, *, errors=(OSError,)):
        self.name = name
        self.servers = list(servers)
        self.errors = tuple(errors)

    def _key(self, server):
        return f"{self.name}@{server}"

    def available(self):
        """Hosts to try in order; when every one is down, all of them rather than none."""
        up = [server for server in self.servers if self._key(server) not in unavailable_catalogs]
        return up or list(self.servers)

    async def available_async(self):
        up = [server for server in self.servers if not await unavailable_catalogs_async.contains(self._key(server))]
        return up or list(self.servers)

    def _failed(self, server, error):
        logger.warning(f"{self.name} host {server} failed: {error}")

    def _unavailable(self, error):
        return MirrorsUnavailable(f"No {self.name} host answered, last error: {error}")

    def call(self, func):
        """``func(server)`` on each available host until one answers."""
        for server in self.available():
            try:
                return func(server)
            except self.errors as e:
                error = e
            self._failed(server, error)
            unavailable_catalogs.add(self._key(server))
        raise self._unavailable(error) from error

    async def acall(self, func):
        """``await func(server)`` on each available host until one answers."""
        for server in await self.available_async():
            try:
                return await func(server)
            except self.errors as e:
                error = e
            self._failed(server, error)
            await unavailable_catalogs_async.add(self._key(server))
        raise self._unavailable(error) from error
