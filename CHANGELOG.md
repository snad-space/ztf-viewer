# Changelog

All notable changes to [ZTF SNAD Viewer](http://ztf.snad.space) will be documented in this file.

Version schema is `year.month.num_release`

## [Unreleased]

### Added

- Bot protection with [Anubis](https://anubis.techaro.lol) in front of the viewer, blocking AI and SEO crawlers and a distributed headless crawler
- `/robots.txt`, keeping crawlers to the front page

## [2026.12.0] 2026 December 10

### Changed

- TESS light curves are in AB magnitudes https://github.com/snad-space/ztf-viewer/issues/799
- Gaia light curves come from Gaia DR4 epoch photometry, in AB magnitudes https://github.com/snad-space/ztf-viewer/pull/812
- "Gaia DR3" table is replaced with "Gaia DR4" https://github.com/snad-space/ztf-viewer/pull/814
- SIMBAD, VizieR catalogs and name resolving fall over to CfA and IDIA mirrors when CDS is down https://github.com/snad-space/ztf-viewer/pull/811

### Added

- SkyMapper DR4 light curves https://github.com/snad-space/ztf-viewer/pull/800
- MACHO light curves https://github.com/snad-space/ztf-viewer/pull/801
- "Gaia DR4 Variability" table, its best class goes to the summary https://github.com/snad-space/ztf-viewer/pull/814

## [2026.11.0] 2026 November 2

### Changed

- Alert light curves come from Fink/ZTF and Fink/LSST instead of Antares, with both difference and apparent photometry
- "Fink" is renamed to "Fink/ZTF" on the object page

### Fixed

- Zubercal light curves drop detections flagged by either Zubercal's calibration flag or the pipeline's infobits https://github.com/snad-space/ztf-viewer/issues/791

## [2026.9.1] 2026 September 24

### Changed

- "Neighbours" is a single list of every OID around https://github.com/snad-space/ztf-viewer/issues/440

### Added

- Sections and the plot say when they are loading or updating https://github.com/snad-space/ztf-viewer/issues/377
- "Download cutout" saves the FITS crop shown on the page https://github.com/snad-space/ztf-viewer/issues/340
- A shared link previews as a card in social media and messengers https://github.com/snad-space/ztf-viewer/issues/98

## [2026.9.0] 2026 September 13

### Changed

- Simbad cone searches are rate-limited to avoid getting us blacklisted https://github.com/snad-space/ztf-viewer/issues/51
- Astro-COLIBRI reaches the summary only within 5″, its cross-match table keeps the full radius https://github.com/snad-space/ztf-viewer/issues/317

### Removed

- MARS from "Search in brokers", the broker is retired https://github.com/snad-space/ztf-viewer/issues/382

### Fixed

- Simbad cross-match works again (broken by astroquery ≥0.4.8) https://github.com/snad-space/ztf-viewer/pull/741
- Simbad rows are no longer duplicated per measurement, and "Variable type" and period are back https://github.com/snad-space/ztf-viewer/pull/741
- Light-curve tooltip no longer repeats the photometric error https://github.com/snad-space/ztf-viewer/issues/745
- Folded plot shows asymmetric diff mag errors https://github.com/snad-space/ztf-viewer/issues/745
- Search radius fields accept three decimal digits, matching the placeholder they show https://github.com/snad-space/ztf-viewer/pull/748
- SDSS DR16 Quasars "redshift source" is spelled out instead of a raw code https://github.com/snad-space/ztf-viewer/issues/375
- Gaia light-curve points get their intended colours again https://github.com/snad-space/ztf-viewer/pull/754
- Pan-STARRS objects with no detections are marked as such https://github.com/snad-space/ztf-viewer/issues/150
- Bayestar extinction is shown again https://github.com/snad-space/ztf-viewer/pull/758
- Peak absolute magnitude ignores unreliable Gaia parallax distances https://github.com/snad-space/ztf-viewer/pull/759

### Added

- A cross-hair marks the observation whose FITS image is shown https://github.com/snad-space/ztf-viewer/issues/719
- The URL tracks the MJD range, selected external light curves and FITS observation, so a copied link reproduces the page https://github.com/snad-space/ztf-viewer/issues/329
- A note explains why a cone search lists a star under several OIDs https://github.com/snad-space/ztf-viewer/issues/559
- Features are downloadable as CSV https://github.com/snad-space/ztf-viewer/issues/71
- Downloadable plots follow the brightness selected on the page https://github.com/snad-space/ztf-viewer/issues/121
- Downloadable plots include the external light curves checked on the page https://github.com/snad-space/ztf-viewer/issues/137
- Summary shows the peak absolute magnitude https://github.com/snad-space/ztf-viewer/issues/34
- Per-page browser titles https://github.com/snad-space/ztf-viewer/issues/99
- Zubercal DR20 and TESS light curves, downloadable as CSV https://github.com/snad-space/ztf-viewer/pull/760 https://github.com/snad-space/ztf-viewer/pull/761

## [2026.8.1] 2026 August 28

### Added

- `?fits=first|last|peak` query parameter to load a FITS image on page load https://github.com/snad-space/ztf-viewer/issues/400

### Changed

- Switched the web server backend from Flask to FastAPI/Starlette, served by uvicorn, with Dash callbacks running as native coroutines

### Fixed

- X-axis offset text no longer collides with the "MJD" label on downloadable plots with a small time range https://github.com/snad-space/ztf-viewer/issues/173

## [2026.8.0] 2026 August 14

### Added

- `/health` endpoint for container/orchestration health checks

### Changed

- Update Dash to v3.4.0 https://github.com/snad-space/ztf-viewer/issues/518
- Upgrade to Python 3.14, the version used for development, `python:3.14-bookworm` is the base image now
- Use https://dustmaps.snad.space for dustmap queries

## [2026.6.0] 2026 June 25

### Added

- Support of ZTF DR24 https://github.com/snad-space/ztf-viewer/pull/593

### Fixes

- Fix external JS9 viewer by switching to js9.org https://github.com/snad-space/ztf-viewer/pull/590

## [2026.5.1] 2026 May 5

### Fixes

- Improvements of the reference magnitude panel behaviour https://github.com/snad-space/ztf-viewer/pull/584

## [2026.4.0] 2026 April 21

### Added

- Supernova light curve fitting https://github.com/snad-space/ztf-viewer/pull/544
- Otter transient database cross-match catalog https://github.com/snad-space/ztf-viewer/pull/558
- CSV download links for Pan-STARRS and Gaia auxiliary light curves https://github.com/snad-space/ztf-viewer/pull/573

### Changed

- Extinction is now computed using CSFD dust map (Chiang 2023) instead of SFD https://github.com/snad-space/ztf-viewer/pull/581
- Model fitting panel: references are always shown, layout improved https://github.com/snad-space/ztf-viewer/pull/579

### Fixed

- Pan-STARRS light curve fetching https://github.com/snad-space/ztf-viewer/pull/569
- SkyBot crash when no minor planets found https://github.com/snad-space/ztf-viewer/pull/570 https://github.com/snad-space/ztf-viewer/issues/564
- ALeRCE crash with non-standard classifier version strings https://github.com/snad-space/ztf-viewer/pull/576
- Extinction: hide summary field when 3D dust map data is unavailable https://github.com/snad-space/ztf-viewer/pull/578

## [2026.3.0] 2026 March 12

### Changed

- Updated acknowledgments text https://github.com/snad-space/ztf-viewer/pull/549

## [2025.11.0] 2025 November 10

### Fixed

- Fink domain names changed https://github.com/snad-space/ztf-viewer/pull/533

## [2025.3.4] 2025 March 27

### Fixed

- Fink links fixed https://github.com/snad-space/ztf-viewer/pull/493

## [2025.3.3] 2025 March 12

### Fixed

- Gaia light curve loading https://github.com/snad-space/ztf-viewer/pull/491

## [2025.3.2] 2025 March 7

### Changed

- More aggressive timeout for external catalogs https://github.com/snad-space/ztf-viewer/pull/488

## [2025.3.1] 2025 March 6

### Changed

- Smaller gunicorn timeout, should fix timeout error

### Fixed

- Few bugs

## [2025.3.0] 2025 March 6

### Changed

- ZTF DR23 is the default data release now https://github.com/snad-space/ztf-viewer/pull/484

### Fixed

- Fix PS1 light curve representation https://github.com/snad-space/ztf-viewer/pull/474 https://github.com/snad-space/ztf-viewer/issues/473

## [2025.2.0] 2025 February 17

### Changed

- ZTF DR23, it is not default data release yet https://github.com/snad-space/ztf-viewer/pull/469

### Fixed

- Fink API URLs are changed to the up-to-date ones https://github.com/snad-space/ztf-viewer/pull/461

## [2024.7.0] 2024 July 11

### Added

- CSV file (link under the graph) now includes reference magnitude and error, thanks @GaneevRizvan for their first contribution https://github.com/snad-space/ztf-viewer/pull/401

## [2024.1.0] 2024 January 15

### Added

- Viewer looks for the minor planets when observation is clicked. The result is shown bellow the FITS viewer. https://github.com/snad-space/ztf-viewer/pull/368

### Added

- Input fields for custom min/max MJD limits https://github.com/snad-space/ztf-viewer/pull/367
- Object pages now support query parameters: `?min_mjd=58800&max_mjd=59000` https://github.com/snad-space/ztf-viewer/pull/367

### Changed

- ZTF DR17 is the default DR now

## [2023.5.0] 2023 May 30

### Added

- ZTF DR17, it is not default data release yet

## [2023.4.1] 2023 April 27

### Fixed

- Pan-STARRS Stack catalog https://github.com/snad-space/ztf-viewer/pull/311

## [2023.4.0] 2023 April 10

### Changed

- Load cutouts images into the FITS viewer: ~800KB instead of ~39MB https://github.com/snad-space/ztf-viewer/issues/300 https://github.com/snad-space/ztf-viewer/pull/301

## [2023.3.0] 2023 March 15

### Added

- Acknowledgements section on the home page

### Changed

- Increase number of decimal digits for period in downloadable plots from three to six https://github.com/snad-space/ztf-viewer/issues/272 https://github.com/snad-space/ztf-viewer/pull/274
- Update Viewer paper citation with the journal reference

## [2023.1.0] 2023 January 14

### Changed

- ZTF DR13 is the default data release

## [2022.11.5] 2022 November 25

### Added

- [Astro-COLIBRI](https://astro-colibri.science) multi-messanger platform as a cross-matching catalog https://github.com/snad-space/ztf-viewer/issues/237 https://github.com/snad-space/ztf-viewer/pull/251
- Search-cone input field can resolve TNS and ZTF alert names, try "AT2018lyv" or "ZTF18aagrczj" https://github.com/snad-space/ztf-viewer/pull/253 https://github.com/snad-space/ztf-viewer/issues/236

### Fixed

- Pan-STARRS forced photometry processing for no matches
- Invalid OID submitted via search field causes 404 error now https://github.com/snad-space/ztf-viewer/issues/250 https://github.com/snad-space/ztf-viewer/pull/255

## [2022.11.4] 2022 November 18

### Fixed

- The light-curve figure was broken https://github.com/snad-space/ztf-viewer/pull/248

## [2022.11.3] 2022 November 17

### Added

- BibTeX item for the new paper at the home page

### Changed

- Update paper link in the footer to the new paper

## [2022.11.2] 2022 November 10

### Added

- SPICY catalog cross-matching ([Vizier](https://vizier.cds.unistra.fr/viz-bin/VizieR?-source=J/ApJS/254/33)) https://github.com/snad-space/ztf-viewer/pull/233 https://github.com/snad-space/ztf-viewer/pull/234

## [2022.11.1] 2022 November 9

### Added

- ZTF DR13 is added. Note that DR8 is still the default, since we do not have DR13 UCI installation yet

### Fixed

- https://github.com/snad-space/ztf-viewer/issues/144 Convert Pan-Starrs light curve time moments to the same time scale as ZTF https://github.com/snad-space/ztf-viewer/pull/228
- https://github.com/snad-space/ztf-viewer/issues/172 Convert Gaia DR3 times to the same time scale as ZTF https://github.com/snad-space/ztf-viewer/pull/228

## [2022.11.0] 2022 November 2

### Added

- `stamp_classifier` for Alerce https://github.com/snad-space/ztf-viewer/pull/209
- https://github.com/snad-space/ztf-viewer/issues/210 "ML Classifications" section of the Summary with probability classifications from: Alerce (light-curve and stamp classifiers), Fink (binary KN, SN ang μLens classifiers), and Gaia DR3 (ternary galaxy — quasar — single star classifier). https://github.com/snad-space/ztf-viewer/issues/219

### Changed
- Search radius for broker links in the Summary section is now 3 arcsec https://github.com/snad-space/ztf-viewer/issues/217 https://github.com/snad-space/ztf-viewer/pull/218
- Set fixed time-outs for most catalog queries
- Implement 5-minute silence period for unavailable catalogs: if some catalog is found to not work properly, we are not calling it within 5 minutes

### Fixed

- https://github.com/snad-space/ztf-viewer/issues/208 Alerce table has shown no classifications. Fixed by https://github.com/snad-space/ztf-viewer/pull/209

## [2022.9.0] 2022 September 2

### Fixed

- 500 error when downloading some PDF figures with a large number of points

### Changed
- Aladin field of view is changed from 4.35' to 7.27' to make it close to ZTF FITS one https://github.com/snad-space/ztf-viewer/pull/199

## [2022.7.3] 2022 July 25

### Fixed

- Better handling situations when cross-matched catalogs are not available
- Fix Pan-STARRS table to not load in some cases

## [2022.7.2] 2022 July 21

### Fixed

- Gaia light curve loading for some edge-cases
- Antares light curve loading

## [2022.7.1] 2022 July 17

### Fixed

- Pan-STARRS magnitude errors equation
- Description of Gaia light curves said that magnitudes are in Vega system, while we use AB.
- List new catalogs on the index page: SDSS DR16 QSO, PanSTARRS DR2, Gaia DR3.

## [2022.7.0] 2022 July 10

### Added

- Gaia DR3 light curves
- Gaia DR3 table which includes astrometry and spectral derivatives

## [2022.5.2] 2022 May 20

### Added

- New catalog: Pan-STARRS DR2 stacked PSF mags
- Pan-STARRS DR2 PSF light curves for the graph
- "Open in JS9" link to a full-functional installation of the JS9 FITS viewer

### Known issues

- Pan-STARRS MJD is different from ZTF's one https://github.com/snad-space/ztf-viewer/issues/144
- "Open in JS9" link doesn't draw a point in the object location, it looks like it is not supported by JS9 query parameters interface

## [2022.5.1] 2022 May 12

### Changed

- Highlight that Antares is diff-photometry https://github.com/snad-space/ztf-viewer/pull/140

### Fixed

- Support the latest `light-curve-feature` API v2022.5.1

## [2022.5.0] 2022 May 5

### Added

- This `CHANGELOG.md` file
- Reference catalog magnitude, error and flags are added to the **Metadata**
- Magnitude / flux / differential magnitude / diff flux switching
- Show the closest Antares object
- Show the viewer version in the footer

### Fixed

- Fink link is not working https://github.com/snad-space/ztf-viewer/issues/129
- Sort vizier matches by separation https://github.com/snad-space/ztf-viewer/issues/92

### Changed

- All plot tools moved bellow the graph

### Known issues

- Downloadable plots don't support new flux / diff mag / diff flux variants yet https://github.com/snad-space/ztf-viewer/issues/121
- Downloadable plots don't include the closest Antares object https://github.com/snad-space/ztf-viewer/issues/137
- Closest Antares object can be missed due to a (reported) bug in Antares
