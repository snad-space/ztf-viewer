import os

import httpx

CACHE_TYPE = os.environ.get("CACHE_TYPE", "redis")
UNAVAILABLE_CATALOGS_CACHE_TYPE = os.environ.get("UNAVAILABLE_CATALOGS_CACHE_TYPE", "redis")
REDIS_HOSTNAME = os.environ.get("REDIS_URL", "redis")
AKB_API_URL = os.environ.get("AKB_API_URL", "https://akb.ztf.snad.space/")
LC_API_URL = os.environ.get("LC_API_URL", "https://db.ztf.snad.space")
ZTF_FITS_PROXY_URL = os.environ.get("ZTF_FITS_PROXY_URL", "https://fits.ztf.snad.space")
FEATURES_API_URL = os.environ.get("FEATURES_API_URL", "https://features.lc.snad.space")
MODEL_FIT_API_URL = os.environ.get("MODEL_FIT_API_URL", "https://fit.lc.snad.space")
OGLE_III_API_URL = os.environ.get("OGLE_III_API_URL", "https://ogle3.snad.space")
ZTF_PERIODIC_API_URL = os.environ.get("ZTF_PERIODIC_API_URL", "https://periodic.ztf.snad.space")
TNS_API_URL = os.environ.get("TNS_API_URL", "https://tns.snad.space")
HATS_API_URL = os.environ.get("HATS_API_URL", "https://hats.snad.space")
JS9_URL = os.environ.get("JS9_URL", "https://www.js9.org/js9.html")
DUSTMAPS_API_URL = os.environ.get("DUSTMAPS_API_URL", "https://dustmaps.snad.space")

# Size of both thread pools the entrypoint installs: asyncio's default executor and anyio's
# sync-route limiter. Caps how many blocking calls the single event loop can have in flight.
THREAD_POOL_SIZE = int(os.environ.get("THREAD_POOL_SIZE", "64"))

# Size of the CPU-bound process pool (ztf_viewer/procpool.py).
PROCESS_POOL_SIZE = int(os.environ.get("PROCESS_POOL_SIZE", "2"))

# Shared httpx.AsyncClient tuning (ztf_viewer/http.py). Limits are per client, and one client is
# built per event loop, so these bound a single worker's outbound connections.
HTTP_MAX_CONNECTIONS = int(os.environ.get("HTTP_MAX_CONNECTIONS", "100"))
HTTP_MAX_KEEPALIVE_CONNECTIONS = int(os.environ.get("HTTP_MAX_KEEPALIVE_CONNECTIONS", "20"))
# Connection-level retries only (httpx.AsyncHTTPTransport); never retries a request that got a
# response, even an error one.
HTTP_CONNECT_RETRIES = int(os.environ.get("HTTP_CONNECT_RETRIES", "2"))

# The client-level default is a backstop against a call site that forgets an explicit timeout,
# not a value to design around: upstreams disagree by two orders of magnitude (see the per-API
# budgets below), so passing a per-request `timeout=` is the norm, this is only the floor.
HTTP_DEFAULT_TIMEOUT = httpx.Timeout(30.0)

# Per-API request budgets. Each of the first five mirrors what that call site's `requests` call
# already uses today (`git grep timeout= ztf_viewer`), so the async conversions that follow start
# from current behaviour rather than a guess. The last five have no timeout at all today --
# `requests` then waits forever -- so each value below was chosen deliberately rather than
# inherited from a shared default. Named for the API they serve, not the number, so the value can
# move without a rename. Plain constants, not env vars: these encode a per-upstream behaviour
# decision, not a deployment knob, unlike the pool/backstop settings above.
TIMEOUT_ZTF_DR = httpx.Timeout(60.0)  # catalogs/ztf_dr.py: FindZTFOID.find, FindZTFCircle.find
# The generic SNAD-hosted conesearch endpoint shared by _BaseCatalogApiQuery subclasses,
# including OGLE's own circle-search call (conesearch/_base.py, conesearch/ogle.py).
TIMEOUT_CONESEARCH_API = httpx.Timeout(10.0)
TIMEOUT_OGLE_LIGHT_CURVE = httpx.Timeout(60.0)  # conesearch/ogle.py: third-party light-curve image host
# MAST's PanSTARRS catalog API (conesearch/panstarrs.py): a cone search can take minutes to
# answer once connected, but connecting itself should not -- split connect from read.
TIMEOUT_PANSTARRS = httpx.Timeout(10.0, read=600.0)
TIMEOUT_EXTINCTION = httpx.Timeout(10.0)  # extinction/_base.py
# catalogs/conesearch/_hats.py: the service scans parquet partitions in object storage, and a
# light-curve catalog answers with the photometry itself, so both the query and the transfer are
# slower than the conesearch APIs above -- a few seconds for a small cone, and it can be much
# worse.
TIMEOUT_HATS = httpx.Timeout(30.0)

TIMEOUT_FEATURES = httpx.Timeout(60.0)  # lc_features.py: feature extraction over a full light curve
TIMEOUT_MODEL_FIT = httpx.Timeout(120.0)  # model_fit.py: the heaviest per-request compute of the first-party APIs
TIMEOUT_AKB = httpx.Timeout(10.0)  # akb.py: small CRUD-shaped JSON requests
TIMEOUT_ZTF_FITS_PROXY = httpx.Timeout(60.0)  # catalogs/ztf_ref.py, date_with_frac.py: both hit ZTF_FITS_PROXY_URL
TIMEOUT_SNAD = httpx.Timeout(10.0)  # catalogs/snad/catalog.py: a 16 KB CSV off snad.space

# Per-API query-rate caps (ztf_viewer/rate_limit.py). Plain constants for the same reason as the
# timeouts above: an upstream's published policy is not a deployment knob.
# SIMBAD asks for no more than 8 queries in the same second and temporarily blacklists clients
# that ignore it (http://simbad.u-strasbg.fr/guide/sim-url.htx), so we hold ourselves to exactly
# its stated number. Only uncached cone searches count against it -- `find()` is `@cache()`d.
SIMBAD_MAX_QUERIES_PER_SECOND = 8
# How long a cone search may sit in that queue before we shed it instead. Same 10s as the query
# itself gets from `_BaseCatalogQuery`'s timeout decorator: a request that has already waited a
# full query's worth of time for a slot is one whose user is unlikely to still be waiting.
SIMBAD_RATE_LIMIT_MAX_WAIT = 10.0
# SIMBAD hosts, main first; CfA runs its only mirror. A host that failed is skipped as long as a down catalog.
SIMBAD_SERVERS = ["simbad.cds.unistra.fr", "simbad.harvard.edu"]
# Per host, so a dead main host leaves time to ask the mirror. The mirror needs ~15s to answer
# a cone search with the measurement joins `SimbadQuery` asks for.
SIMBAD_SERVER_TIMEOUT = (3.0, 30.0)  # (connect, read), seconds
# Sesame name resolver hosts, main first; the rest are VizieR mirrors.
SESAME_SERVERS = [
    "https://cds.unistra.fr/cgi-bin/nph-sesame",
    "https://vizier.cfa.harvard.edu/viz-bin/nph-sesame",
    "https://vizier.idia.ac.za/viz-bin/nph-sesame",
]
SESAME_TIMEOUT = (3.0, 5.0)  # (connect, read) per host, seconds
# VizieR hosts for catalog cone searches, main first.
VIZIER_SERVERS = ["vizier.cds.unistra.fr", "vizier.cfa.harvard.edu", "vizier.idia.ac.za"]
VIZIER_SERVER_TIMEOUT = (3.0, 5.0)  # (connect, read) per host, seconds

# Must stay well under the deployed proxy's live 60s read-timeout default, in ms.
WEBSOCKET_HEARTBEAT_INTERVAL_MS = int(os.environ.get("WEBSOCKET_HEARTBEAT_INTERVAL_MS", "20000"))
