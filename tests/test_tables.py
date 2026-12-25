import pytest

from grib2io import tables


@pytest.mark.parametrize(
    "value, expected",
    [
        (0, "Meteorological Products"),
        (5, "Reserved"),
        (9, "Reserved"),
        (10, "Oceanographic Products"),
        (15, "Reserved"),
        (21, "Reserved"),
        (26, "Reserved"),
        (100, "Reserved"),
        (190, "Reserved"),
        (192, "Reserved for Local Use"),
        (254, "Reserved for Local Use"),
        (255, "Missing"),
    ],
)
def test_get_value_from_table_ranges(value, expected):
    # Table 0.0 has the range keys '5-9', '11-19', '21-190' and '192-254'.
    assert tables.get_value_from_table(value, "0.0") == expected
    assert tables.get_value_from_table(str(value), "0.0") == expected


def test_get_value_from_table_matches_expanded_table():
    for value in range(256):
        expanded = tables.get_value_from_table(value, "0.0", expand=True)
        assert tables.get_value_from_table(value, "0.0") == expanded


def test_get_value_from_table_not_found():
    assert tables.get_value_from_table(300, "0.0") is None
