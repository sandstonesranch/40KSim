from wh40kdc import Dataset


def test_embedded_catalogue_includes_the_pinned_11th_edition_mfm_1_6_snapshot():
    dataset = Dataset.embedded()
    versions = {
        (record.get("edition"), record.get("dataslate"))
        for record in dataset.game_versions
    }

    assert ("11th", "2026-10-14") in versions
