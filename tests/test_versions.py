from app.versions import is_newer, sort_versions, version_key


def test_numeric_ordering():
    versions = ["9.9", "10.0", "9.10", "10.0.1", "2.6.2", "2.10.0"]
    assert sort_versions(versions) == [
        "10.0.1",
        "10.0",
        "9.10",
        "9.9",
        "2.10.0",
        "2.6.2",
    ]


def test_point_release_ordering():
    assert version_key("24.04.5.1") > version_key("24.04.5")
    assert version_key("26.04.1") > version_key("26.04")
    assert version_key("2026.12.01") > version_key("2026.11.30")


def test_prereleases_sort_below_final():
    assert version_key("45") > version_key("45 Beta")
    assert version_key("45 Beta") > version_key("45 Alpha")
    assert version_key("46 Beta") > version_key("45")
    assert version_key("8.0") > version_key("8.0-RC2")
    assert version_key("8.0-RC2") > version_key("8.0-RC1")


def test_rolling_dates():
    assert version_key("2026.12.01") > version_key("2026.10.01")
    assert is_newer("2026.12.01", "2026.11.01")
    assert not is_newer("2026.11.01", "2026.12.01")


def test_object_sorting():
    class Row:
        def __init__(self, version):
            self.version = version

    rows = [Row("1.0"), Row("2.0"), Row("1.5")]
    assert [row.version for row in sort_versions(rows)] == ["2.0", "1.5", "1.0"]
