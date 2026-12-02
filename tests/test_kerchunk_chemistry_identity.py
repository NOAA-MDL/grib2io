"""Chemistry grouping in the Kerchunk scanner."""

from pathlib import Path

import grib2io
import pytest

pytest.importorskip("numcodecs")
from grib2io import templates
from grib2io.kerchunk import ReferenceGenerator


def test_naqfc_ozone_uses_only_o3():
    source = Path(__file__).parent / "input_data" / "naqfc-20240514-o3.grib2"
    manifest = ReferenceGenerator(str(source)).generate()
    assert "O3/.zarray" in manifest["refs"]
    assert "OZCON/.zarray" not in manifest["refs"]


def test_remote_ec_codes_sidecar_alias_does_not_hide_public_o3_name():
    import fsspec

    source = Path(__file__).parent / "input_data" / "naqfc-20240514-o3.grib2"
    remote_path = "/chemistry-o3.grib2"
    filesystem = fsspec.filesystem("memory")
    filesystem.pipe(remote_path, source.read_bytes())
    filesystem.pipe(remote_path + ".idx", b"1:0:d=20240514:OZCON:surface:0 hour fcst:\n")

    manifest = ReferenceGenerator("memory://" + remote_path, filters={"shortName": "O3"}).generate()
    assert "O3/.zarray" in manifest["refs"]
    assert "OZCON/.zarray" not in manifest["refs"]


def test_scanner_groups_chemistry_by_canonical_identity(tmp_path):
    source = Path(__file__).parent / "input_data" / "naqfc-20240514-pm25.grib2"
    target = tmp_path / "different-sizes.grib2"
    expected = []
    with grib2io.open(source, use_index=False, save_index=False) as stream, target.open("wb") as output:
        original = stream[0]
        values = original.data.copy()
        for second_size in (55, 56):
            message = grib2io.Grib2Message(
                section0=original.section0.copy(),
                section1=original.section1.copy(),
                section2=original.section2,
                section3=original.section3.copy(),
                section5=original.section5.copy(),
                pdtn=44,
            )
            message.parameterCategory = 13
            message.parameterNumber = 193
            message.typeOfAerosol = 62001
            message.typeOfIntervalForAerosolSize = 7
            message.scaleFactorOfFirstSize = message.scaleFactorOfSecondSize = 8
            message.scaledValueOfFirstSize = 3
            message.scaledValueOfSecondSize = second_size
            message.typeOfFirstFixedSurface = 1
            message.typeOfSecondFixedSurface = 255
            message.bitMapFlag = templates.Grib2Metadata(0, table="6.0")
            message.data = values.copy()
            expected.append(message.canonicalName)
            message.pack()
            output.write(message._msg)
    generator = ReferenceGenerator(str(target))
    groups = {}
    generator._scan_file(str(target), str(target), groups)
    assert len(groups) == 2
    assert set(expected) == {"PMTF_aer_dust_dry_0p03um_0p55um", "PMTF_aer_dust_dry_0p03um_0p56um"}
    assert {key[0] for key in groups} == set(expected)
    manifest = generator.generate()
    assert all(f"{name}/.zarray" in manifest["refs"] for name in expected)


def test_canonical_manifest_rejects_unmapped_local_identity_collision(tmp_path):
    source = Path(__file__).parent / "input_data" / "naqfc-20240514-pm25.grib2"
    target = tmp_path / "unmapped-qualifiers.grib2"
    with grib2io.open(source, use_index=False, save_index=False) as stream, target.open("wb") as output:
        original = stream[0]
        for source_sink in (193, 194):
            message = grib2io.Grib2Message(
                section0=original.section0.copy(),
                section1=original.section1.copy(),
                section2=original.section2,
                section3=original.section3.copy(),
                section5=original.section5.copy(),
                pdtn=76,
            )
            message.section1[:4] = [98, 0, 37, 1]
            message.parameterCategory = 20
            message.parameterNumber = 2
            message.constituentType = 62400
            message.sourceSinkIndicator = source_sink
            message.typeOfFirstFixedSurface = 1
            message.typeOfSecondFixedSurface = 255
            message.bitMapFlag = templates.Grib2Metadata(0, table="6.0")
            message.data = original.data.copy()
            message.pack()
            output.write(message._msg)
    generator = ReferenceGenerator(str(target))
    with pytest.raises(ValueError, match="Readable shortName.*ambiguous"):
        generator.generate()


def test_kerchunk_cli_uses_single_naming_policy(monkeypatch, tmp_path):
    import argparse
    import grib2io.kerchunk
    from grib2io.cli.kerchunk import add_parser

    captured = {}

    class FakeGenerator:
        def __init__(self, files, **kwargs):
            captured.update(kwargs)

        def generate(self):
            return {}

        def to_json(self, path):
            pass

    monkeypatch.setattr(grib2io.kerchunk, "ReferenceGenerator", FakeGenerator)
    parser = argparse.ArgumentParser()
    add_parser(parser.add_subparsers(dest="command", required=True))
    args = parser.parse_args(["kerchunk", str(tmp_path / "input.grib2")])
    assert args.func(args) == 0
    assert "naming" not in captured
