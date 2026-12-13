"""Regression coverage for NOAA NAQFC archive samples."""

from pathlib import Path

import grib2io
import pytest


@pytest.mark.parametrize(
    "filename,category,short_name,units",
    [
        ("naqfc-20240514-o3.grib2", 14, "O3", "ppb"),
        ("naqfc-20240514-pm25.grib2", 13, "PMTF", "µg m-3"),
    ],
)
def test_naqfc_parameter_193(filename, category, short_name, units):
    path = Path(__file__).parent / "input_data" / filename
    with grib2io.open(path, use_index=False, save_index=False) as source:
        message = source[0]
        assert int(message.discipline) == 0
        assert message.parameterCategory == category
        assert message.parameterNumber == 193
        assert message.pdtn == 8
        assert message.shortName == short_name
        assert message.units == units
        assert source.select(shortName=short_name) == [message]


@pytest.mark.parametrize(
    "filename,abbreviation",
    [
        ("naqfc-20240514-o3.grib2", "O3"),
        ("naqfc-20240514-pm25.grib2", "PMTF"),
    ],
)
def test_naqfc_message_exposes_context_aware_parameter_definition(filename, abbreviation):
    path = Path(__file__).parent / "input_data" / filename
    with grib2io.open(path, use_index=False, save_index=False) as source:
        definition = source[0].parameterDefinition
        assert definition.status == "defined"
        assert definition.abbreviation == abbreviation
        assert (definition.center, definition.subcenter, definition.master_version, definition.local_version) == (7, 0, 2, 1)
        assert definition.provenance


def test_naqfc_ozone_uses_o3_as_its_only_name():
    path = Path(__file__).parent / "input_data" / "naqfc-20240514-o3.grib2"
    with grib2io.open(path, use_index=False, save_index=False) as source:
        message = source[0]
        assert message.canonicalName == "O3"
        assert message.shortName == "O3"
        assert source.select(canonicalName="O3") == [message]
        assert source.select(shortName="O3") == [message]
        assert source.select(shortName="OZCON") == []


def test_message_parameter_resolution_does_not_leak_local_code_across_centers():
    path = Path(__file__).parent / "input_data" / "naqfc-20240514-pm25.grib2"
    with grib2io.open(path, use_index=False, save_index=False) as source:
        message = source[0].copy()
        message.section1[0] = 98
        assert message.parameterDefinition.status == "unknown-local"
        assert message.parameterDefinition.abbreviation is None

        registry = grib2io.tables.ParameterRegistry()
        registry.register(0, 13, 193, center=98, local_version=1, description="Producer PM", units="1", abbreviation="XPM", provenance="example")
        definition = message.resolve_parameter(registry)
        assert definition.abbreviation == "XPM"
        assert definition.center == 98


def test_message_can_resolve_chemistry_code_with_its_context():
    path = Path(__file__).parent / "input_data" / "naqfc-20240514-pm25.grib2"
    with grib2io.open(path, use_index=False, save_index=False) as source:
        message = source[0]
        registry = grib2io.tables.CodeTableRegistry()
        registry.register(
            "4.238", 193, center=7, local_version=1, subcenter=0, master_version=2, description="Example local source", provenance="fixture"
        )
        definition = message.resolve_code("4.238", 193, registry=registry)
        assert definition.description == "Example local source"
        assert (definition.center, definition.subcenter, definition.master_version, definition.local_version) == (7, 0, 2, 1)


def test_unknown_producer_does_not_receive_noaa_parameter_193_label_or_units():
    path = Path(__file__).parent / "input_data" / "naqfc-20240514-pm25.grib2"
    with grib2io.open(path, use_index=False, save_index=False) as source:
        message = source[0].copy()
        message.section1[0] = 98
        assert message.parameterDefinition.status == "unknown-local"
        assert message.shortName != "PMTF"
        assert "Particulate matter (fine)" not in message.fullName
        assert message.units != "µg m-3"


def test_existing_gfs_ozone_mixing_ratio_is_scoped_and_preserved():
    path = Path(__file__).parent / "input_data" / "gfs.t00z.pgrb2.1p00.f024"
    with grib2io.open(path, use_index=False, save_index=False) as source:
        message = next(m for m in source if m.parameterCategory == 14 and m.parameterNumber == 192)
        assert message.shortName == "O3MR"
        assert message.parameterDefinition.status == "defined"
        other = message.copy()
        other.section1[0] = 98
        assert other.parameterDefinition.status == "unknown-local"
        assert other.shortName != "O3MR"
