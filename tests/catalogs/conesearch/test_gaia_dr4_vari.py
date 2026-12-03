"""Gaia DR4 supervised variability classification, as shown in the table and the summary."""

from ztf_viewer.catalogs.conesearch import GAIA_DR4_VARIABILITY


async def test_live_rr_lyr_is_classified_rr_lyrae():
    table = await GAIA_DR4_VARIABILITY.find(291.3662, 42.7844, 10.0)

    assert len(table) == 1, "one Ovr row per source, not one per classifier"
    classifications = table[0]["classifications"]
    assert list(classifications) == ["RR Lyrae"]
    assert classifications["RR Lyrae"] > 0.9
