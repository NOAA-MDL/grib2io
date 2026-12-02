"""Round-trip tests for chemistry metadata and optional coordinates."""

from pathlib import Path

import grib2io
import numpy as np
import pytest


def test_optional_coordinates_survive_repack(tmp_path):
    source = Path(__file__).parent / "input_data" / "naqfc-20240514-o3.grib2"
    target = tmp_path / "coordinates.grib2"
    with grib2io.open(source, use_index=False, save_index=False) as stream:
        message = stream[0].copy()
        message._coordlist = np.array([1.25, 7.5], dtype=np.float32)
        message.pack()
        target.write_bytes(message._msg)
    with grib2io.open(target, use_index=False, save_index=False) as stream:
        decoded = stream[0]
        np.testing.assert_array_equal(decoded._coordlist, [1.25, 7.5])
        decoded.data
        decoded.pack()
        target.write_bytes(decoded._msg)
    with grib2io.open(target, use_index=False, save_index=False) as stream:
        np.testing.assert_array_equal(stream[0]._coordlist, [1.25, 7.5])


def test_old_index_recovers_coordinates_and_detects_changes(tmp_path):
    from grib2io._grib2io import build_index, msgs_from_index

    source = Path(__file__).parent / "input_data" / "naqfc-20240514-o3.grib2"
    target = tmp_path / "coordinates.grib2"
    rewritten = tmp_path / "rewritten.grib2"
    with grib2io.open(source, use_index=False, save_index=False) as stream:
        message = stream[0].copy()
        message._coordlist = np.array([1.25, 7.5], dtype=np.float32)
        message.pack()
        target.write_bytes(message._msg)

    with target.open("rb") as handle:
        index = build_index(handle)
        del index["coordlist"]
        message = msgs_from_index(index, handle)[0]
        np.testing.assert_array_equal(message._coordlist, [1.25, 7.5])

    with grib2io.open(target, use_index=False, save_index=False) as source_stream:
        message = source_stream[0]
        message._coordlist[0] = 3.25
        with grib2io.open(rewritten, "w") as output:
            output.write(message)
    with grib2io.open(rewritten, use_index=False, save_index=False) as stream:
        np.testing.assert_array_equal(stream[0]._coordlist, [3.25, 7.5])


def test_pack_rejects_truncated_template_before_native_call():
    import pytest

    source = Path(__file__).parent / "input_data" / "naqfc-20240514-o3.grib2"
    with grib2io.open(source, use_index=False, save_index=False) as stream:
        message = stream[0].copy()
        message.section4 = message.section4[:6]
        with pytest.raises(ValueError, match="template"):
            message.pack()


def test_multiple_statistical_ranges_survive_read_and_repack(tmp_path):
    source = Path(__file__).parent / "input_data" / "naqfc-20240514-o3.grib2"
    target = tmp_path / "ranges.grib2"
    with grib2io.open(source, use_index=False, save_index=False) as stream:
        message = stream[0].copy()
        message.numberOfTimeRanges = 2
        extra_range = np.array([1, 2, 1, 6, 1, 3], dtype=np.int64)
        message.section4 = np.concatenate((message.section4, extra_range))
        expected = message.section4.copy()
        message.pack()
        target.write_bytes(message._msg)
    with grib2io.open(target, use_index=False, save_index=False) as stream:
        decoded = stream[0]
        np.testing.assert_array_equal(decoded.section4, expected)
        assert decoded.numberOfTimeRanges == 2
        decoded.data
        decoded.pack()
        target.write_bytes(decoded._msg)
    with grib2io.open(target, use_index=False, save_index=False) as stream:
        np.testing.assert_array_equal(stream[0].section4, expected)


def test_pack_rejects_missing_statistical_extension_before_native_call(monkeypatch):
    import pytest
    from grib2io import g2clib

    source = Path(__file__).parent / "input_data" / "naqfc-20240514-o3.grib2"
    with grib2io.open(source, use_index=False, save_index=False) as stream:
        message = stream[0].copy()
        message.numberOfTimeRanges = 2
        monkeypatch.setattr(g2clib, "grib2_create", lambda *args: pytest.fail("native packing was called"))
        with pytest.raises(ValueError, match="time range"):
            message.pack()


def test_pdt40_constituent_and_forecast_survive_native_repack(tmp_path):
    from grib2io import templates

    source = Path(__file__).parent / "input_data" / "naqfc-20240514-o3.grib2"
    target = tmp_path / "constituent.grib2"
    with grib2io.open(source, use_index=False, save_index=False) as stream:
        original = stream[0]
        values = original.data.copy()
        message = grib2io.Grib2Message(
            section0=original.section0.copy(),
            section1=original.section1.copy(),
            section2=original.section2,
            section3=original.section3.copy(),
            section5=original.section5.copy(),
            pdtn=40,
        )
        message.parameterCategory = 20
        message.parameterNumber = 2
        message.constituentType = 3
        message.unitOfForecastTime = 1
        message.valueOfForecastTime = 6
        message.typeOfFirstFixedSurface = 1
        message.typeOfSecondFixedSurface = 255
        message.bitMapFlag = templates.Grib2Metadata(0, table="6.0")
        message.data = values
        message.pack()
        target.write_bytes(message._msg)

    with grib2io.open(target, use_index=False, save_index=False) as stream:
        message = stream[0]
        assert message.pdtn == 40
        assert message.constituentType.value == 3
        assert message.valueOfForecastTime == 6
        assert message.typeOfFirstFixedSurface.value == 1
        np.testing.assert_allclose(message.data, values, rtol=0, atol=0.02, equal_nan=True)


def test_chemical_pdt43_and_79_native_metadata_roundtrip(tmp_path):
    from grib2io import g2clib, templates

    source = Path(__file__).parent / "input_data" / "naqfc-20240514-o3.grib2"
    with grib2io.open(source, use_index=False, save_index=False) as stream:
        original = stream[0]
        values = original.data.copy()
        pdtns = (43,) if g2clib.__version__ == "1.7.0" else (43, 79)
        for pdtn in pdtns:
            message = grib2io.Grib2Message(
                section0=original.section0.copy(),
                section1=original.section1.copy(),
                section2=original.section2,
                section3=original.section3.copy(),
                section5=original.section5.copy(),
                pdtn=pdtn,
            )
            message.parameterCategory = 20
            message.parameterNumber = 2
            message.constituentType = 3
            if pdtn == 79:
                message.sourceSinkIndicator = 12
            message.unitOfForecastTime = 1
            message.valueOfForecastTime = 6
            message.typeOfFirstFixedSurface = 1
            message.typeOfSecondFixedSurface = 255
            message.typeOfEnsembleForecast = 2
            message.perturbationNumber = 4
            message.numberOfEnsembleForecasts = 20
            message.yearOfEndOfTimePeriod = 2024
            message.monthOfEndOfTimePeriod = 5
            message.dayOfEndOfTimePeriod = 14
            message.hourOfEndOfTimePeriod = 12
            message.numberOfTimeRanges = 1
            message.statisticalProcess = 0
            message.unitOfTimeRangeOfStatisticalProcess = 1
            message.timeRangeOfStatisticalProcess = 6
            message.bitMapFlag = templates.Grib2Metadata(0, table="6.0")
            message.data = values
            message.pack()
            target = tmp_path / f"pdt{pdtn}.grib2"
            target.write_bytes(message._msg)
            with grib2io.open(target, use_index=False, save_index=False) as reopened:
                actual = reopened[0]
                assert actual.constituentType.value == 3
                if pdtn == 79:
                    assert actual.sourceSinkIndicator.value == 12
                assert actual.valueOfForecastTime == 6
                assert actual.typeOfEnsembleForecast.value == 2
                assert actual.perturbationNumber == 4
                assert actual.numberOfEnsembleForecasts == 20
                assert actual.numberOfTimeRanges == 1
                assert actual.timeRangeOfStatisticalProcess == 6
                assert actual.yearOfEndOfTimePeriod == 2024
                np.testing.assert_allclose(actual.data, values, rtol=0, atol=0.02, equal_nan=True)


def test_aerosol_template_native_metadata_roundtrip(tmp_path):
    from grib2io import g2clib, templates

    source = Path(__file__).parent / "input_data" / "naqfc-20240514-o3.grib2"
    with grib2io.open(source, use_index=False, save_index=False) as stream:
        original = stream[0]
        values = original.data.copy()
        pdtns = (44, 45, 46, 47, 48) if g2clib.__version__ == "1.7.0" else (44, 45, 46, 47, 48, 49, 80, 81, 82, 83, 84, 85)
        for pdtn in pdtns:
            message = grib2io.Grib2Message(
                section0=original.section0.copy(),
                section1=original.section1.copy(),
                section2=original.section2,
                section3=original.section3.copy(),
                section5=original.section5.copy(),
                pdtn=pdtn,
            )
            message.parameterCategory = 20
            message.parameterNumber = 2
            message.typeOfAerosol = 62000
            if pdtn in (80, 81, 82, 83, 84):
                message.sourceSinkIndicator = 12
            message.typeOfIntervalForAerosolSize = 1
            message.scaleFactorOfFirstSize = 6
            message.scaledValueOfFirstSize = 2
            message.unitOfForecastTime = 1
            message.valueOfForecastTime = 6
            message.typeOfFirstFixedSurface = 1
            message.typeOfSecondFixedSurface = 255
            if pdtn in (45, 47, 49, 81, 83, 84, 85):
                message.typeOfEnsembleForecast = 2
                message.perturbationNumber = 4
                message.numberOfEnsembleForecasts = 20
            if pdtn in (46, 47, 82, 83, 84, 85):
                message.yearOfEndOfTimePeriod = 2024
                message.monthOfEndOfTimePeriod = 5
                message.dayOfEndOfTimePeriod = 14
                message.hourOfEndOfTimePeriod = 12
                message.numberOfTimeRanges = 1
                message.statisticalProcess = 0
                message.unitOfTimeRangeOfStatisticalProcess = 1
                message.timeRangeOfStatisticalProcess = 6
            if pdtn in (48, 49, 80, 81):
                message.scaleFactorOfFirstWavelength = 9
                message.scaledValueOfFirstWavelength = 550
            message.bitMapFlag = templates.Grib2Metadata(0, table="6.0")
            message.data = values
            message.pack()
            target = tmp_path / f"aerosol-pdt{pdtn}.grib2"
            target.write_bytes(message._msg)
            with grib2io.open(target, use_index=False, save_index=False) as reopened:
                actual = reopened[0]
                assert actual.typeOfAerosol.value == 62000, pdtn
                if pdtn in (80, 81, 82, 83, 84):
                    assert actual.sourceSinkIndicator.value == 12, pdtn
                assert actual.typeOfIntervalForAerosolSize.value == 1, pdtn
                assert actual.scaleFactorOfFirstSize == 6, pdtn
                assert actual.scaledValueOfFirstSize == 2, pdtn
                assert actual.valueOfForecastTime == 6, pdtn
                assert actual.typeOfFirstFixedSurface.value == 1, pdtn
                if pdtn in (45, 47, 49, 81, 83, 84, 85):
                    assert actual.perturbationNumber == 4, pdtn
                if pdtn in (46, 47, 82, 83, 84, 85):
                    assert actual.timeRangeOfStatisticalProcess == 6, pdtn
                if pdtn in (48, 49, 80, 81):
                    assert actual.scaledValueOfFirstWavelength == 550, pdtn
                np.testing.assert_allclose(actual.data, values, rtol=0, atol=0.02, equal_nan=True)


def test_g2c_230_rejects_pdt50_before_native_pack(monkeypatch):
    import pytest
    from grib2io import g2clib

    if g2clib.__version__ != "2.3.0":
        pytest.skip("This test targets the g2c 2.3.0 PDT 4.50 map")
    source = Path(__file__).parent / "input_data" / "naqfc-20240514-o3.grib2"
    with grib2io.open(source, use_index=False, save_index=False) as stream:
        original = stream[0]
        message = grib2io.Grib2Message(
            section0=original.section0.copy(),
            section1=original.section1.copy(),
            section2=original.section2,
            section3=original.section3.copy(),
            section5=original.section5.copy(),
            pdtn=50,
        )
        monkeypatch.setattr(g2clib, "grib2_create", lambda *args: pytest.fail("native packing was called"))
        with pytest.raises(ValueError, match="4.50.*2.3.0"):
            message.pack()


def test_g2c_230_rejects_pdt50_before_native_unpack(tmp_path, monkeypatch):
    import pytest
    from grib2io import g2clib

    if g2clib.__version__ != "2.3.0":
        pytest.skip("This test targets the g2c 2.3.0 PDT 4.50 map")
    source = Path(__file__).parent / "input_data" / "naqfc-20240514-o3.grib2"
    data = bytearray(source.read_bytes())
    position = 16
    while data[position + 4] != 4:
        position += int.from_bytes(data[position : position + 4], "big")
    data[position + 7 : position + 9] = (50).to_bytes(2, "big")
    target = tmp_path / "pdt50.grib2"
    target.write_bytes(data)
    monkeypatch.setattr(g2clib, "unpack4", lambda *args: pytest.fail("native unpacking was called"))
    with pytest.raises(ValueError, match="4.50.*2.3.0"):
        grib2io.open(target, use_index=False, save_index=False)


def test_g2c_230_rejects_cached_pdt50_index():
    import pytest
    from grib2io import g2clib
    from grib2io._grib2io import build_index, msgs_from_index

    if g2clib.__version__ != "2.3.0":
        pytest.skip("This test targets the g2c 2.3.0 PDT 4.50 map")
    source = Path(__file__).parent / "input_data" / "naqfc-20240514-o3.grib2"
    with source.open("rb") as handle:
        index = build_index(handle)
        index["section4"][0][1] = 50
        with pytest.raises(ValueError, match="4.50.*2.3.0"):
            msgs_from_index(index, handle)


def test_distribution_pdt_is_rejected_before_native_unpack(tmp_path, monkeypatch):
    import pytest
    from grib2io import g2clib

    source = Path(__file__).parent / "input_data" / "naqfc-20240514-o3.grib2"
    original = source.read_bytes()
    for pdtn in (57, 68):
        data = bytearray(original)
        position = 16
        while data[position + 4] != 4:
            position += int.from_bytes(data[position : position + 4], "big")
        data[position + 7 : position + 9] = pdtn.to_bytes(2, "big")
        target = tmp_path / f"pdt{pdtn}.grib2"
        target.write_bytes(data)
        monkeypatch.setattr(g2clib, "unpack4", lambda *args: pytest.fail("native unpacking was called"))
        with pytest.raises(ValueError, match=f"template 4.{pdtn}"):
            grib2io.open(target, use_index=False, save_index=False)


def test_offsets_index_does_not_silently_skip_unsupported_templates(tmp_path):
    import pytest
    from grib2io._grib2io import build_index

    source = Path(__file__).parent / "input_data" / "naqfc-20240514-o3.grib2"
    data = bytearray(source.read_bytes())
    position = 16
    while data[position + 4] != 4:
        position += int.from_bytes(data[position : position + 4], "big")
    data[position + 7 : position + 9] = (57).to_bytes(2, "big")
    target = tmp_path / "pdt57.grib2"
    target.write_bytes(data)
    with target.open("rb") as stream:
        with pytest.raises(ValueError, match="template 4.57"):
            build_index(stream, offsets=[0])


@pytest.mark.parametrize("parameters", [[], [(2, 125)], [(2, 125), (-3, 250)]])
def test_distribution_pdt58_roundtrips_parameter_list_and_metadata(tmp_path, parameters):
    from grib2io import templates

    source = Path(__file__).parent / "input_data" / "naqfc-20240514-o3.grib2"
    target = tmp_path / "distribution58.grib2"
    with grib2io.open(source, use_index=False, save_index=False) as stream:
        original = stream[0]
        values = original.data.copy()
        message = grib2io.Grib2Message(
            section0=original.section0.copy(),
            section1=original.section1.copy(),
            section2=original.section2,
            section3=original.section3.copy(),
            section5=original.section5.copy(),
            pdtn=58,
        )
        message.parameterCategory = 20
        message.parameterNumber = 2
        message.constituentType = 3
        message.numberOfDistributionModes = 2
        message.distributionModeNumber = 1
        distribution_type = {0: 0, 1: 1, 2: 3}[len(parameters)]
        message.typeOfDistributionFunction = distribution_type
        message.distributionParameters = parameters
        message.unitOfForecastTime = 1
        message.valueOfForecastTime = 6
        message.typeOfFirstFixedSurface = 1
        message.typeOfSecondFixedSurface = 255
        message.typeOfEnsembleForecast = 2
        message.perturbationNumber = 4
        message.numberOfEnsembleForecasts = 20
        message.bitMapFlag = templates.Grib2Metadata(0, table="6.0")
        message.data = values
        message.pack()
        target.write_bytes(message._msg)
    with grib2io.open(target, use_index=False, save_index=False) as reopened:
        actual = reopened[0]
        assert actual.constituentType.value == 3
        assert actual.numberOfDistributionModes == 2
        assert actual.distributionModeNumber == 1
        assert actual.distributionParameters == parameters
        assert actual.typeOfDistributionFunction.value == distribution_type
        assert actual.valueOfForecastTime == 6
        assert actual.typeOfFirstFixedSurface.value == 1
        assert actual.typeOfEnsembleForecast.value == 2
        assert actual.perturbationNumber == 4
        assert actual.numberOfEnsembleForecasts == 20
        assert actual.leadTime.total_seconds() == 21600
        assert actual.level == "surface"
        np.testing.assert_allclose(actual.data, values, rtol=0, atol=0.02, equal_nan=True)


def test_pdt58_rejects_truncated_parameter_list_before_native_unpack(tmp_path, monkeypatch):
    import pytest
    from grib2io import g2clib

    source = Path(__file__).parent / "input_data" / "naqfc-20240514-o3.grib2"
    data = bytearray(source.read_bytes())
    position = 16
    while data[position + 4] != 4:
        position += int.from_bytes(data[position : position + 4], "big")
    data[position + 7 : position + 9] = (58).to_bytes(2, "big")
    data[position + 19] = 255
    target = tmp_path / "truncated-pdt58.grib2"
    target.write_bytes(data)
    monkeypatch.setattr(g2clib, "unpack4", lambda *args: pytest.fail("native unpacking was called"))
    with pytest.raises(ValueError, match="Incomplete product definition template 4.58"):
        grib2io.open(target, use_index=False, save_index=False)


@pytest.mark.parametrize("parameters", [[], [(2, 125)], [(2, 125), (-3, 250)]])
def test_distribution_pdt67_single_range_native_roundtrip(tmp_path, parameters):
    from grib2io import templates

    source = Path(__file__).parent / "input_data" / "naqfc-20240514-o3.grib2"
    target = tmp_path / "distribution67.grib2"
    with grib2io.open(source, use_index=False, save_index=False) as stream:
        original = stream[0]
        values = original.data.copy()
        message = grib2io.Grib2Message(
            section0=original.section0.copy(),
            section1=original.section1.copy(),
            section2=original.section2,
            section3=original.section3.copy(),
            section5=original.section5.copy(),
            pdtn=67,
        )
        message.parameterCategory = 20
        message.parameterNumber = 2
        message.constituentType = 3
        message.numberOfDistributionModes = 2
        message.distributionModeNumber = 1
        message.typeOfDistributionFunction = {0: 0, 1: 1, 2: 3}[len(parameters)]
        message.distributionParameters = parameters
        message.unitOfForecastTime = 1
        message.valueOfForecastTime = 6
        message.typeOfFirstFixedSurface = 1
        message.typeOfSecondFixedSurface = 255
        message.yearOfEndOfTimePeriod = 2024
        message.monthOfEndOfTimePeriod = 5
        message.dayOfEndOfTimePeriod = 14
        message.hourOfEndOfTimePeriod = 12
        message.numberOfTimeRanges = 1
        message.statisticalProcess = 0
        message.unitOfTimeRangeOfStatisticalProcess = 1
        message.timeRangeOfStatisticalProcess = 6
        message.bitMapFlag = templates.Grib2Metadata(0, table="6.0")
        message.data = values
        message.pack()
        target.write_bytes(message._msg)
    with grib2io.open(target, use_index=False, save_index=False) as stream:
        actual = stream[0]
        assert actual.constituentType.value == 3
        assert actual.distributionParameters == parameters
        assert actual.valueOfForecastTime == 6
        assert actual.numberOfTimeRanges == 1
        assert actual.timeRangeOfStatisticalProcess == 6
        assert actual.yearOfEndOfTimePeriod == 2024
        assert actual.duration.total_seconds() == 21600
        assert actual.leadTime.total_seconds() == 43200
        assert actual.level == "surface"
        np.testing.assert_allclose(actual.data, values, rtol=0, atol=0.02, equal_nan=True)


def test_distribution_pdt67_rejects_multiple_time_ranges_before_native_pack(monkeypatch):
    from grib2io import templates
    from grib2io import _grib2io

    message = grib2io.Grib2Message(gdtn=0, pdtn=67, drtn=0)
    message.numberOfTimeRanges = 2
    monkeypatch.setattr(_grib2io.g2clib, "grib2_create", lambda *args: pytest.fail("native packing was called"))
    with pytest.raises(_grib2io.UnsupportedProductDefinitionTemplateError, match="exactly one"):
        message.pack()


def test_distribution_pdt67_rejects_multiple_time_ranges_before_native_unpack(tmp_path, monkeypatch):
    from grib2io import _grib2io

    source = Path(__file__).parent / "input_data" / "naqfc-20240514-o3.grib2"
    target = tmp_path / "multiple-ranges.grib2"
    with grib2io.open(source, use_index=False, save_index=False) as stream:
        original = stream[0]
        message = grib2io.Grib2Message(
            section0=original.section0.copy(),
            section1=original.section1.copy(),
            section2=original.section2,
            section3=original.section3.copy(),
            section5=original.section5.copy(),
            pdtn=67,
        )
        message.numberOfTimeRanges = 1
        message.bitMapFlag = grib2io.templates.Grib2Metadata(0, table="6.0")
        message.data = original.data.copy()
        message.pack()
        data = bytearray(message._msg)
    # Find section 4 by traversing section lengths, rather than matching payload bytes.
    position = 16
    while data[position + 4] != 4:
        position += int.from_bytes(data[position : position + 4], "big")
    data[position + 50] = 2
    target.write_bytes(data)
    monkeypatch.setattr(_grib2io.g2clib, "unpack4", lambda *args: pytest.fail("native unpacking was called"))
    with pytest.raises(_grib2io.UnsupportedProductDefinitionTemplateError, match="exactly one"):
        grib2io.open(target, use_index=False, save_index=False)


@pytest.mark.parametrize("pdtn", [41, 42, 76, 77, 78])
def test_remaining_chemical_template_metadata_roundtrips(tmp_path, pdtn):
    from grib2io import templates

    source = Path(__file__).parent / "input_data" / "naqfc-20240514-o3.grib2"
    target = tmp_path / f"chemical-{pdtn}.grib2"
    with grib2io.open(source, use_index=False, save_index=False) as stream:
        original = stream[0]
        message = grib2io.Grib2Message(
            section0=original.section0.copy(),
            section1=original.section1.copy(),
            section2=original.section2,
            section3=original.section3.copy(),
            section5=original.section5.copy(),
            pdtn=pdtn,
        )
        message.parameterCategory = 20
        message.parameterNumber = 2
        message.constituentType = 3
        if pdtn in (76, 77, 78):
            message.sourceSinkIndicator = 12
        message.unitOfForecastTime = 1
        message.valueOfForecastTime = 6
        message.typeOfFirstFixedSurface = 1
        message.typeOfSecondFixedSurface = 255
        if pdtn in (41, 77):
            message.typeOfEnsembleForecast = 2
            message.perturbationNumber = 4
            message.numberOfEnsembleForecasts = 20
        if pdtn in (42, 78):
            message.yearOfEndOfTimePeriod = 2024
            message.monthOfEndOfTimePeriod = 5
            message.dayOfEndOfTimePeriod = 14
            message.hourOfEndOfTimePeriod = 12
            message.numberOfTimeRanges = 1
            message.statisticalProcess = 0
            message.unitOfTimeRangeOfStatisticalProcess = 1
            message.timeRangeOfStatisticalProcess = 6
        message.bitMapFlag = templates.Grib2Metadata(0, table="6.0")
        message.data = original.data.copy()
        expected = message.section4.copy()
        message.pack()
        target.write_bytes(message._msg)
    with grib2io.open(target, use_index=False, save_index=False) as stream:
        np.testing.assert_array_equal(stream[0].section4, expected)


@pytest.mark.parametrize("coordinates", [np.zeros((2, 2), dtype=np.float32), np.zeros(65536, dtype=np.float32)])
def test_invalid_optional_coordinates_rejected_before_native_packing(monkeypatch, coordinates):
    from grib2io import g2clib

    message = grib2io.Grib2Message(gdtn=0, pdtn=40, drtn=0)
    message._coordlist = coordinates
    monkeypatch.setattr(g2clib, "grib2_create", lambda *args: pytest.fail("native packing was called"))
    with pytest.raises(ValueError, match="coordinate"):
        message.pack()


def test_canonical_name_creation_writes_and_reopens_constituent(tmp_path):
    from grib2io import templates

    source = Path(__file__).parent / "input_data" / "naqfc-20240514-pm25.grib2"
    target = tmp_path / "created-from-name.grib2"
    with grib2io.open(source, use_index=False, save_index=False) as stream:
        original = stream[0]
        prototype = grib2io.Grib2Message(
            section0=original.section0.copy(),
            section1=original.section1.copy(),
            section2=original.section2,
            section3=original.section3.copy(),
            section5=original.section5.copy(),
            pdtn=76,
        )
        prototype.parameterCategory = 20
        prototype.parameterNumber = 2
        prototype.constituentType = 3
        prototype.sourceSinkIndicator = 12
        prototype.typeOfFirstFixedSurface = 1
        prototype.typeOfSecondFixedSurface = 255
        name = prototype.canonicalName
        identity_name = prototype.variableIdentity.short_name
        message = grib2io.Grib2Message(
            section0=original.section0.copy(),
            section1=original.section1.copy(),
            section2=original.section2,
            section3=original.section3.copy(),
            section5=original.section5.copy(),
            pdtn=76,
        )
        message.shortName = identity_name
        message.unitOfForecastTime = 1
        message.valueOfForecastTime = 6
        message.bitMapFlag = templates.Grib2Metadata(0, table="6.0")
        message.data = original.data.copy()
        message.pack()
        target.write_bytes(message._msg)
    with grib2io.open(target, use_index=False, save_index=False) as stream:
        assert stream[0].canonicalName == name


@pytest.mark.parametrize(
    "pdtn,parameter,expected_units",
    [
        (76, 0, "kg m-3"),
        (76, 2, "kg/kg"),
        (76, 3, "kg m-2 s-1"),
        (76, 6, "kg m-2 s-1"),
        (76, 7, "kg m-2 s-1"),
        (80, 102, "Numeric"),
    ],
)
def test_canonical_creation_chemistry_workflows_roundtrip(tmp_path, pdtn, parameter, expected_units):
    from grib2io import templates

    source = Path(__file__).parent / "input_data" / "naqfc-20240514-pm25.grib2"
    target = tmp_path / f"workflow-{pdtn}-{parameter}.grib2"
    with grib2io.open(source, use_index=False, save_index=False) as stream:
        original = stream[0]
        prototype = grib2io.Grib2Message(
            section0=original.section0.copy(),
            section1=original.section1.copy(),
            section2=original.section2,
            section3=original.section3.copy(),
            section5=original.section5.copy(),
            pdtn=pdtn,
        )
        prototype.section1[2] = 37
        prototype.parameterCategory = 20
        prototype.parameterNumber = parameter
        prototype.sourceSinkIndicator = 12
        prototype.typeOfFirstFixedSurface = 1
        prototype.typeOfSecondFixedSurface = 255
        if pdtn == 76:
            prototype.constituentType = 3
        else:
            prototype.typeOfAerosol = 62000
            prototype.typeOfIntervalForAerosolWavelength = 1
            prototype.scaleFactorOfFirstWavelength = 9
            prototype.scaledValueOfFirstWavelength = 550
        name = prototype.canonicalName
        identity_name = prototype.variableIdentity.short_name
        message = grib2io.Grib2Message(
            section0=original.section0.copy(),
            section1=original.section1.copy(),
            section2=original.section2,
            section3=original.section3.copy(),
            section5=original.section5.copy(),
            pdtn=pdtn,
        )
        message.shortName = identity_name
        message.unitOfForecastTime = 1
        message.valueOfForecastTime = 6
        message.bitMapFlag = templates.Grib2Metadata(0, table="6.0")
        expected_values = original.data.copy()
        message.data = expected_values
        message.pack()
        target.write_bytes(message._msg)
    with grib2io.open(target, use_index=False, save_index=False) as stream:
        decoded = stream[0]
        assert decoded.canonicalName == name
        assert decoded.parameterDefinition.units == expected_units
        np.testing.assert_allclose(decoded.data, expected_values, atol=0.02, rtol=0, equal_nan=True)


def test_canonical_creation_statistical_ensemble_roundtrips(tmp_path):
    import datetime
    from grib2io import templates

    source = Path(__file__).parent / "input_data" / "naqfc-20240514-pm25.grib2"
    target = tmp_path / "statistical-ensemble.grib2"
    with grib2io.open(source, use_index=False, save_index=False) as stream:
        original = stream[0]

        def new_message():
            return grib2io.Grib2Message(
                section0=original.section0.copy(),
                section1=original.section1.copy(),
                section2=original.section2,
                section3=original.section3.copy(),
                section5=original.section5.copy(),
                pdtn=43,
            )

        prototype = new_message()
        prototype.parameterCategory = 20
        prototype.parameterNumber = 2
        prototype.constituentType = 3
        prototype.typeOfFirstFixedSurface = 1
        prototype.typeOfSecondFixedSurface = 255
        prototype.numberOfTimeRanges = 1
        prototype.statisticalProcess = 1
        name = prototype.canonicalName
        identity_name = prototype.variableIdentity.short_name
        message = new_message()
        message.shortName = identity_name
        message.unitOfForecastTime = 1
        message.unitOfTimeRangeOfStatisticalProcess = 1
        message.timeRangeOfStatisticalProcess = 6
        message.leadTime = datetime.timedelta(hours=12)
        message.typeOfEnsembleForecast = 3
        message.perturbationNumber = 4
        message.numberOfEnsembleForecasts = 20
        message.bitMapFlag = templates.Grib2Metadata(0, table="6.0")
        message.data = original.data.copy()
        message.pack()
        target.write_bytes(message._msg)
    with grib2io.open(target, use_index=False, save_index=False) as stream:
        decoded = stream[0]
        assert decoded.canonicalName == name
        assert decoded.typeOfEnsembleForecast.value == 3
        assert decoded.perturbationNumber == 4
        assert decoded.duration == datetime.timedelta(hours=6)
        assert decoded.leadTime == datetime.timedelta(hours=12)


@pytest.mark.parametrize("count", [0, 256])
def test_pack_rejects_invalid_statistical_range_count_before_native(monkeypatch, count):
    from grib2io import g2clib

    message = grib2io.Grib2Message(gdtn=0, pdtn=42, drtn=0)
    message.numberOfTimeRanges = count
    monkeypatch.setattr(g2clib, "grib2_create", lambda *args: pytest.fail("native packing was called"))
    with pytest.raises(ValueError, match="range count"):
        message.pack()


@pytest.mark.parametrize("pdtn", [49, 50, 58, 67, 76, 77, 78, 79, 80, 81, 82, 83, 84, 85])
def test_g2c_170_rejects_unavailable_template_before_native_pack(monkeypatch, pdtn):
    from grib2io import g2clib

    message = grib2io.Grib2Message(gdtn=0, pdtn=pdtn, drtn=0)
    monkeypatch.setattr(g2clib, "__version__", "1.7.0")
    monkeypatch.setattr(g2clib, "grib2_create", lambda *args: pytest.fail("native packing was called"))
    with pytest.raises(ValueError, match=f"4\\.{pdtn}.*1\\.7\\.0"):
        message.pack()


def test_g2c_170_rejects_unavailable_template_before_native_unpack(tmp_path, monkeypatch):
    from grib2io import g2clib

    source = Path(__file__).parent / "input_data" / "naqfc-20240514-pm25.grib2"
    raw = bytearray(source.read_bytes())
    position = 16
    while raw[position + 4] != 4:
        position += int.from_bytes(raw[position : position + 4], "big")
    raw[position + 7 : position + 9] = (79).to_bytes(2, "big")
    target = tmp_path / "unsupported170.grib2"
    target.write_bytes(raw)
    monkeypatch.setattr(g2clib, "__version__", "1.7.0")
    monkeypatch.setattr(g2clib, "unpack4", lambda *args: pytest.fail("native unpacking was called"))
    with pytest.raises(ValueError, match="4\\.79.*1\\.7\\.0"):
        grib2io.open(target, use_index=False, save_index=False)


def test_g2c_170_rejects_unavailable_template_in_cached_index(monkeypatch):
    from grib2io import g2clib
    from grib2io._grib2io import build_index, msgs_from_index

    source = Path(__file__).parent / "input_data" / "naqfc-20240514-o3.grib2"
    with source.open("rb") as handle:
        index = build_index(handle)
    index["section4"][0][1] = 79
    monkeypatch.setattr(g2clib, "__version__", "1.7.0")
    with pytest.raises(ValueError, match="4\\.79.*1\\.7\\.0"):
        msgs_from_index(index)
