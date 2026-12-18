#!/usr/bin/env python3

import argparse
import asyncio
import logging
import pathlib
import urllib.parse
from concurrent.futures import ThreadPoolExecutor

import anyio.to_thread
import uvicorn
from astropy import units
from astropy.coordinates import SkyCoord
from astropy.coordinates.name_resolve import NameResolveError
from dash import Input, Output, State, dcc, html, no_update
from dash.exceptions import PreventUpdate

from ztf_viewer import routes
from ztf_viewer.akb import akb
from ztf_viewer.app import app
from ztf_viewer.catalogs.conesearch import ANTARES_QUERY, TNS_QUERY
from ztf_viewer.catalogs.sesame import get_icrs_coordinates
from ztf_viewer.catalogs.snad import SnadCatalogSource
from ztf_viewer.config import THREAD_POOL_SIZE
from ztf_viewer.exceptions import CatalogUnavailable, NotFound, UnAuthorized
from ztf_viewer.http import aclose_client
from ztf_viewer.pages import favicon as _
from ztf_viewer.pages import features_csv as _  # noqa: F811
from ztf_viewer.pages import figure as _  # noqa: F811
from ztf_viewer.pages import lc_csv as _  # noqa: F811,F401
from ztf_viewer.pages.akb_table import get_layout as get_anomalies_layout
from ztf_viewer.pages.login import get_layout as get_login_layout
from ztf_viewer.pages.search import get_layout as get_search_layout
from ztf_viewer.pages.submit_tns import get_layout as get_submit_tns_layout
from ztf_viewer.pages.tags import get_layout as get_tags_layout
from ztf_viewer.pages.viewer import get_layout as get_viewer_layout
from ztf_viewer.procpool import shutdown_pool
from ztf_viewer.util import DEFAULT_DR, YEAR, available_drs, list_join
from ztf_viewer.version import version_string, version_url

logging.basicConfig(level=logging.INFO)


# One pool per process, not per loop: `set_default_executor` replaces the executor without
# shutting the old one down, so building it here keeps a second startup from doubling the
# thread count. Threads are spawned on first use, so this costs nothing at import.
_thread_pool = ThreadPoolExecutor(max_workers=THREAD_POOL_SIZE, thread_name_prefix="ztf-viewer")


async def _size_thread_pools() -> None:
    """Point asyncio's default executor and anyio's sync-route limiter at our own sizes.

    Both otherwise fall back to a stdlib default derived from CPU count. The limiter is a
    per-loop value, so it has to be set on each startup; the executor is shared.
    """
    asyncio.get_running_loop().set_default_executor(_thread_pool)
    anyio.to_thread.current_default_thread_limiter().total_tokens = THREAD_POOL_SIZE


# Registered unconditionally so it fires whether uvicorn imports this module directly
# (the Dockerfile entrypoint) or runs it via `uvicorn.run` below (dev).
app.server.router.add_event_handler("startup", _size_thread_pools)
app.server.router.add_event_handler("shutdown", aclose_client)
app.server.router.add_event_handler("shutdown", shutdown_pool)


app.title = "SNAD ZTF viewer"


app.layout = html.Div(
    [
        dcc.Location(id="url", refresh=True),
        dcc.Store(id="page-title"),
        html.Div(
            [
                html.H1(
                    [
                        html.A(
                            [
                                html.Img(src="/static/img/logo.svg", alt="logo", id="header-logo"),
                                "SNAD ZTF",
                            ],
                            href="/",
                        ),
                        " ",
                        html.Div(DEFAULT_DR.upper(), id="dr-title", style={"display": "inline-block"}),
                        " object viewer",
                    ],
                ),
                html.Div(id="username", style={"position": "absolute", "top": 0, "right": "1em"}),
            ]
        ),
        html.Div(
            id="oid-search-bar",
            children=[
                "ZTF DR OID or SNAD name ",
                dcc.Input(
                    id="input-oid",
                    placeholder="633207400004730 or 202",
                    type="text",
                    minLength=3,
                    maxLength=16,
                    n_submit=0,
                ),
                html.Div(
                    DEFAULT_DR,
                    id="data-release",
                    style={"display": "none"},
                ),
                html.Button(
                    "Go",
                    id="button-oid",
                    n_clicks=0,
                ),
            ],
        ),
        html.Div(
            id="coord-search-bar",
            children=[
                "Coordinates or name ",
                dcc.Input(
                    id="input-coord-or-name",
                    placeholder="00h00m00s +00d00m00s or M57",
                    type="text",
                    minLength=1,
                    maxLength=50,
                    n_submit=0,
                    style={"width": "16.5em"},
                ),
                " radius, arcsec ",
                dcc.Input(
                    value="1",
                    id="input-search-radius",
                    placeholder="1.23",
                    type="number",
                    # The browser rejects any value off the step grid, so a coarser step would
                    # refuse the sub-arcsecond radii this search is for - the placeholder included.
                    step="0.001",
                    min="0",
                    max="60",
                    n_submit=0,
                ),
                html.Button(
                    "Go",
                    id="button-coord-or-name",
                    n_clicks=0,
                ),
            ],
        ),
        html.Div(id="page-content"),
        html.Footer(
            [
                f"© {YEAR} ",
                html.A("SИAD", href="//snad.space"),
                ". ",
                *(() if version_string is None else ("Version ", html.A(f"{version_string}", href=version_url), ".")),
                " Developed by Konstantin Malanchev, based on ",
                html.A("the ZTF Caltech data.", href="//ztf.caltech.edu"),
                " See the source code ",
                html.A("on GitHub", href="//github.com/snad-space/ztf-viewer"),
                ".",
                html.Br(),
                "If you use this web-site in your research, please cite ",
                html.A("this paper", href="https://ui.adsabs.harvard.edu/abs/2022arXiv221107605M"),
                " ",
                dcc.Clipboard(
                    content=r"""@ARTICLE{2023PASP..135b4503M,
       author = {{Malanchev}, Konstantin and {Kornilov}, Matwey V. and {Pruzhinskaya}, Maria V. and {Ishida}, Emille E.~O. and {Aleo}, Patrick D. and {Korolev}, Vladimir S. and {Lavrukhina}, Anastasia and {Russeil}, Etienne and {Sreejith}, Sreevarsha and {Volnova}, Alina A. and {Voloshina}, Anastasiya and {Krone-Martins}, Alberto},
        title = "{The SNAD Viewer: Everything You Want to Know about Your Favorite ZTF Object}",
      journal = {\pasp},
     keywords = {Variable stars, Astronomy software, Open source software, Publicly available software, Astronomy web services, 1761, 1855, 1866, 1864, 1856, Astrophysics - Instrumentation and Methods for Astrophysics},
         year = 2023,
        month = feb,
       volume = {135},
       number = {1044},
          eid = {024503},
        pages = {024503},
          doi = {10.1088/1538-3873/acb292},
archivePrefix = {arXiv},
       eprint = {2211.07605},
 primaryClass = {astro-ph.IM},
       adsurl = {https://ui.adsabs.harvard.edu/abs/2023PASP..135b4503M},
      adsnote = {Provided by the SAO/NASA Astrophysics Data System}
}
""",
                    title="copy BibTeX citation",
                    style={
                        "display": "inline-block",
                    },
                ),
                " as well as all relevant data source papers.",
            ],
            style={
                "marginTop": "5em",
            },
        ),
        html.Div(None, id="webgl-is-available", style={"display": "none"}),
    ],
    id="main-layout",
)


app.clientside_callback(
    """
    function(divs) {
        var canvas = document.createElement("canvas");
        // Get WebGLRenderingContext from canvas element.
        var gl = canvas.getContext("webgl")
          || canvas.getContext("experimental-webgl");
        // Report the result.
        if (gl && gl instanceof WebGLRenderingContext) {
            console.log("WebGL is available");
            return "1";
        } else {
            console.log("WebGL is unavailable");
            return "0";
        }
    }
    """,
    Output("webgl-is-available", "children"),
    [Input("main-layout", "children")],
)


@app.callback(
    Output("page-title", "data"),
    [Input("url", "pathname")],
)
def set_page_title(pathname):
    return routes.page_title(pathname)


# Dash renders the index with `app.title` only; the document title has to be set from the browser.
app.clientside_callback(
    """
    function(title) {
        if (typeof title === "string" && title.length > 0) {
            document.title = title;
        }
        return window.dash_clientside.no_update;
    }
    """,
    [],
    [Input("page-title", "data")],
)


@app.callback(
    Output("data-release", "children"),
    [Input("url", "pathname")],
)
def dr_from_url(url):
    try:
        parts = pathlib.Path(url).parts
    except TypeError:
        return DEFAULT_DR
    if len(parts) < 2:
        return DEFAULT_DR
    if parts[1].lower().startswith("dr"):
        return parts[1]
    return DEFAULT_DR


def dr_switch(current_dr, current_url, switch_dr):
    if switch_dr == current_dr:
        return current_dr.upper()
    if current_dr in current_url:
        switch_url = current_url.replace(current_dr, switch_dr)
    else:
        switch_url = f"/{switch_dr}{current_url}"
    return html.A(switch_dr.upper(), href=switch_url, style={"text-decoration-style": "dashed"})


@app.callback(
    Output("dr-title", "children"),
    [Input("data-release", "children")],
)
def set_dr_title(dr):
    return dr.upper()


@app.callback(
    Output("username", "children"),
    [Input("url", "pathname")],
)
async def set_username(_url):
    try:
        return await akb.username()
    except UnAuthorized:
        return html.A("login", href="/login")


async def oid_from_input(s: str):
    s = s.strip()
    if s.isnumeric() and 15 <= len(s) <= 16:
        return s
    if s.isnumeric() or s.upper().startswith("SNAD"):
        try:
            source = await SnadCatalogSource.create(s)
            return str(source.ztf_oid)
        except NotFound:
            pass
    return s


def _sky_coord_without_units(s):
    """Two decimal numbers as degrees, or sexagesimal without unit letters as hours and degrees."""
    s = s.replace(",", " ")
    parts = s.split()
    if len(parts) == 2:
        try:
            return SkyCoord(float(parts[0]), float(parts[1]), unit="deg")
        except ValueError:
            pass
    try:
        return SkyCoord(s, unit=(units.hourangle, units.deg))
    except ValueError:
        return None


async def sky_coord_from_str(s):
    s = s.strip()
    if s.upper().startswith("SNAD"):
        try:
            source = await SnadCatalogSource.create(s)
            return source.coord
        except NotFound:
            raise ValueError(f"ID {s} isn't found in the SNAD catalog")

    try:
        return SkyCoord(s)
    except ValueError:
        pass

    if (coord := _sky_coord_without_units(s)) is not None:
        return coord

    if s.upper().startswith("AT") or s.upper().startswith("SN"):
        s = s.removeprefix("AT").removeprefix("at").removeprefix("SN").removeprefix("sn").strip()
        try:
            return await TNS_QUERY.resolve_name(s)
        except NotFound, CatalogUnavailable:
            pass

    if s.upper().startswith("ZTF"):
        # make cases right
        s = "ZTF" + s.lower().removeprefix("ztf")
        try:
            return await ANTARES_QUERY.resolve_name(s)
        except NotFound, CatalogUnavailable:
            pass

    try:
        # `get_icrs_coordinates` is a still-sync Sesame lookup; offload to a thread.
        return await asyncio.to_thread(get_icrs_coordinates, s)
    except NameResolveError:
        pass

    raise ValueError(f'Cannot parse given coordinates or a name: "{s}"')


@app.callback(
    # `href`, not `pathname`: `refresh=True` re-applies every other part of the URL after it,
    # including the `search` the clientside sync leaves stale, which undid the navigation.
    Output("url", "href"),
    [
        Input("button-oid", "n_clicks"),
        Input("input-oid", "n_submit"),
        Input("button-coord-or-name", "n_clicks"),
        Input("input-coord-or-name", "n_submit"),
        Input("input-search-radius", "n_submit"),
    ],
    [
        State("input-oid", "value"),
        State("input-coord-or-name", "value"),
        State("input-search-radius", "value"),
        State("url", "pathname"),
        State("data-release", "children"),
    ],
)
async def go_to_url(
    n_clicks_oid,
    n_submit_oid,
    n_clicks_search,
    n_submit_coord_or_name,
    n_submit_radius,
    oid,
    coord_or_name,
    radius_arcsec,
    current_pathname,
    dr,
):
    if (n_submit_oid != 0 or n_clicks_oid != 0) and oid is not None:
        oid = await oid_from_input(oid)
        return f"/{dr}/view/{oid}"
    if n_clicks_search != 0 or n_submit_coord_or_name != 0 or n_submit_radius != 0:
        coord_or_name = urllib.parse.quote(coord_or_name)
        return f"/{dr}/search/{coord_or_name}/{radius_arcsec}"
    # The initial call: returning the current location would navigate to it without its query.
    raise PreventUpdate


@app.callback(
    [
        Output("page-content", "children"),
        Output("input-coord-or-name", "value"),
        Output("input-search-radius", "value"),
    ],
    [
        Input("url", "pathname"),
    ],
    # `State`: the query is read when the page is built. As an `Input` every sync of it rebuilt
    # the page, once per keystroke in the MJD inputs.
    [
        State("url", "search"),
    ],
)
async def app_select_by_url(pathname, search):
    if not isinstance(pathname, str):
        raise PreventUpdate
    # DR7 is not supported anymore:
    if m := routes.DR7.search(pathname):
        href = m.group(1) or "/"
        return [
            [
                html.H3(
                    [
                        "DR7 is not supported any more, consider to use ",
                        html.A("the most recent DR instead", href=href),
                    ]
                ),
            ],
            no_update,
            no_update,
        ]
    if m := routes.HOME.search(pathname):
        dr = m["dr"] or DEFAULT_DR
        other_drs = [other_dr for other_dr in available_drs if other_dr != dr]
        return [
            [
                html.Div(
                    [
                        "For example see the page for ",
                        html.A("SNAD101", href=f"/{dr}/view/633207400004730"),
                    ]
                ),
                html.H2("Welcome to SNAD ZTF object viewer!"),
                html.Div(
                    html.Big(
                        [
                            "This is a tool developed by the ",
                            html.A("SИAD team", href="//snad.space"),
                            " in order to enable quick expert investigation of objects within the public ",
                            html.A("Zwicky Transient Facility (ZTF)", href="//ztf.caltech.edu"),
                            " data releases. It was developed as part of the ",
                            html.A("3rd SИAD Workshop", href="//snad.space/2020/"),
                            ", held remotely in July, 2020.",
                            html.Br(),
                            html.Br(),
                            """The viewer allows visualization of raw and folded light curves and metadata,
                            as well as cross-match information with the """,
                            html.A(
                                "the General Catalog of Variable Stars", href="http://www.sai.msu.ru/gcvs/intro.htm"
                            ),
                            ", ",
                            html.A(
                                "the International Variable Stars Index",
                                href="//www.aavso.org/vsx/index.php?view=about.top",
                            ),
                            ", ",
                            html.A("the ATLAS Catalog of Variable Stars", href="//archive.stsci.edu/prepds/atlas-var/"),
                            ", ",
                            html.A("the SDSS DR16 Quasar catalog", href="//www.sdss.org/dr16/algorithms/qso_catalog/"),
                            ", ",
                            html.A("the ZTF Catalog of Periodic Variable Stars", href="//zenodo.org/record/3886372"),
                            ", ",
                            html.A(
                                "The Spitzer/IRAC Candidate YSO Catalog",
                                href="https://vizier.cds.unistra.fr/viz-bin/VizieR?-source=J/ApJS/254/33",
                            ),
                            ", ",
                            html.A("PanStarrs DR2", href="//outerspace.stsci.edu/display/PANSTARRS/"),
                            ", ",
                            html.A("the Transient Name Server", href="//www.wis-tns.org"),
                            ", ",
                            html.A("the Open Astronomy Catalogs", href="//astrocats.space/"),
                            ", ",
                            html.A(
                                "the OGLE III Catalog of Variable Stars",
                                href="https://ogledb.astrouw.edu.pl/~ogle/CVS/",
                            ),
                            ", ",
                            html.A(
                                "the Simbad Astronomical Data Base",
                                href="//simbad.u-strasbg.fr/simbad/",
                            ),
                            ", ",
                            html.A(
                                "Astro-COLIBRI platform for multi-messenger astrophysics",
                                href="https://astro-colibri.science",
                            ),
                            ", ",
                            html.A(
                                "Gaia EDR3 distances (Bailer-Jones+, 2021)",
                                href="//vizier.u-strasbg.fr/viz-bin/VizieR?-source=I/352",
                            ),
                            ", ",
                            html.A("Gaia DR4", href="//www.cosmos.esa.int/web/gaia/dr4"),
                            ", ",
                            html.A("Vizier", href="//vizier.u-strasbg.fr/viz-bin/VizieR"),
                            ".",
                            html.Br(),
                            "We acknowledge ",
                            "Sternberg Astronomical Institute and personally Alexander Belinski, ",
                            "University of California, Irvine and personally Alberto Krone-Martins, ",
                            "and the Laboratoire de Physique de Clermont Auvergne (LPCA) ",
                            "for the computational and data storage resources provided for this project.",
                            html.Br(),
                            html.Br(),
                            html.Div(
                                [
                                    "The viewer is also available for ",
                                ]
                                + list_join(", ", (html.A(f"ZTF {dr.upper()}", href=f"/{dr}/") for dr in other_drs)),
                            ),
                            html.Br(),
                            "You can find the Viewer description and implementation details in the paper ",
                            html.A(
                                """“The SNAD Viewer: Everything You Want to Know about Your Favorite ZTF Object”,
                                Malanchev et al. 2022""",
                                href="https://ui.adsabs.harvard.edu/abs/2022arXiv221107605M",
                            ),
                            ", BibTeX citation:",
                        ],
                    ),
                    style={"max-width": "1200px"},
                ),
                html.Br(),
                html.Div(
                    [
                        dcc.Markdown(
                            r"""```latex
@ARTICLE{2023PASP..135b4503M,
       author = {{Malanchev}, Konstantin and {Kornilov}, Matwey V. and {Pruzhinskaya}, Maria V. and {Ishida}, Emille E.~O. and {Aleo}, Patrick D. and {Korolev}, Vladimir S. and {Lavrukhina}, Anastasia and {Russeil}, Etienne and {Sreejith}, Sreevarsha and {Volnova}, Alina A. and {Voloshina}, Anastasiya and {Krone-Martins}, Alberto},
        title = "{The SNAD Viewer: Everything You Want to Know about Your Favorite ZTF Object}",
      journal = {\pasp},
     keywords = {Variable stars, Astronomy software, Open source software, Publicly available software, Astronomy web services, 1761, 1855, 1866, 1864, 1856, Astrophysics - Instrumentation and Methods for Astrophysics},
         year = 2023,
        month = feb,
       volume = {135},
       number = {1044},
          eid = {024503},
        pages = {024503},
          doi = {10.1088/1538-3873/acb292},
archivePrefix = {arXiv},
       eprint = {2211.07605},
 primaryClass = {astro-ph.IM},
       adsurl = {https://ui.adsabs.harvard.edu/abs/2023PASP..135b4503M},
      adsnote = {Provided by the SAO/NASA Astrophysics Data System}
}
```""",
                            id="bibtex_citation",
                            style={
                                "overflow": "auto",
                                "background-color": "rgba(34, 17, 76, 0.07)",
                            },
                        ),
                        dcc.Clipboard(
                            target_id="bibtex_citation",
                            style={
                                "position": "absolute",
                                "top": 0,
                                "right": 20,
                                "fontSize": "1.6em",
                            },
                        ),
                    ],
                    style={"width": "50%", "max-width": "800px", "position": "relative"},
                ),
            ],
            no_update,
            no_update,
        ]
    if match := routes.VIEWER_DEFAULT_DR.search(pathname):
        return [
            await get_viewer_layout(f"/{DEFAULT_DR}/view/{match['oid']}", search),
            no_update,
            no_update,
        ]
    if routes.VIEWER.search(pathname):
        return [
            await get_viewer_layout(pathname, search),
            no_update,
            no_update,
        ]
    if search_match := routes.SEARCH.search(pathname):
        coord_or_name = urllib.parse.unquote(search_match["coord_or_name"])
        try:
            coordinates = await sky_coord_from_str(coord_or_name)
        except ValueError:
            return [
                html.Div(
                    [
                        html.H1("404"),
                        html.P(f"Cannot parse coordinate or find an object name {coord_or_name}"),
                    ]
                ),
                coord_or_name,
                no_update,
            ]

        try:
            radius_arcsec = float(search_match["radius_arcsec"])
        except ValueError:
            return [
                html.Div(
                    [
                        html.H1("404"),
                        html.P("Wrong radius format"),
                    ]
                ),
                coord_or_name,
                search_match["radius_arcsec"],
            ]
        dr = search_match["dr"] or DEFAULT_DR
        return [
            await get_search_layout(coordinates, radius_arcsec, dr),
            coord_or_name,
            radius_arcsec,
        ]
    if routes.LOGIN.search(pathname):
        return [
            get_login_layout(pathname, search),
            no_update,
            no_update,
        ]
    if routes.ANOMALIES.search(pathname):
        return [
            get_anomalies_layout(pathname, search),
            no_update,
            no_update,
        ]
    if routes.TAGS.search(pathname):
        return [
            get_tags_layout(pathname, search),
            no_update,
            no_update,
        ]
    if routes.SUBMIT_TNS.search(pathname):
        return [
            await get_submit_tns_layout(pathname, search),
            no_update,
            no_update,
        ]
    return [
        html.H1("404"),
        no_update,
        no_update,
    ]


def parse_args(args):
    parser = argparse.ArgumentParser()
    parser.add_argument("--host", default="127.0.0.1")
    return parser.parse_args(args)


@app.callback(
    Output("oid-search-bar", "style"),
    Output("coord-search-bar", "style"),
    Input("url", "pathname"),
)
def toggle_search_bars(pathname):
    if isinstance(pathname, str) and pathname.startswith("/submit-tns"):
        return {"display": "none"}, {"display": "none"}
    return {}, {}


if __name__ == "__main__":
    args = parse_args(None)
    # Not `app.run(debug=True)`: under the FastAPI backend that re-execs uvicorn as a
    # subprocess by inspecting the caller frame, which is fragile for a `python -m` entry point.
    uvicorn.run(
        "ztf_viewer.__main__:app.server",
        host=args.host,
        port=8050,
        reload=True,
        timeout_keep_alive=75,
    )
