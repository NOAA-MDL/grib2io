"""Xarray integration of chemistry variable identity."""

from pathlib import Path

import grib2io
import pytest

xr = pytest.importorskip("xarray")


def test_naqfc_ozone_uses_only_o3_as_xarray_name():
    path = Path(__file__).parent / "input_data" / "naqfc-20240514-o3.grib2"
    with xr.open_dataset(path, engine="grib2io", save_index=False) as ds:
        assert list(ds.data_vars) == ["O3"]
        assert ds["O3"].attrs["shortName"] == "O3"


def test_readable_naming_filter_and_drop_on_real_naqfc():
    path = Path(__file__).parent / "input_data" / "naqfc-20240514-pm25.grib2"
    with grib2io.open(path, use_index=False, save_index=False) as source:
        name = source[0].shortName
    with xr.open_dataset(path, engine="grib2io", save_index=False) as ds:
        assert list(ds.data_vars) == [name]
        assert ds[name].attrs["shortName"] == name
    with xr.open_dataset(path, engine="grib2io", save_index=False, filters={"shortName": name}) as ds:
        assert list(ds.data_vars) == [name]
    with xr.open_dataset(path, engine="grib2io", save_index=False, drop_variables=[name]) as ds:
        assert not ds.data_vars


def test_human_aerosol_name_is_xarray_key_and_attribute(tmp_path):
    from grib2io import templates

    source = Path(__file__).parent / "input_data" / "naqfc-20240514-pm25.grib2"
    target = tmp_path / "human-aerosol.grib2"
    with grib2io.open(source, use_index=False, save_index=False) as stream:
        original = stream[0]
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
        message.scaledValueOfSecondSize = 55
        message.typeOfFirstFixedSurface = 1
        message.typeOfSecondFixedSurface = 255
        message.bitMapFlag = templates.Grib2Metadata(0, table="6.0")
        message.data = original.data.copy()
        message.pack()
        target.write_bytes(message._msg)

    with xr.open_dataset(target, engine="grib2io", save_index=False) as ds:
        name = "PMTF_aer_dust_dry_0p03um_0p55um"
        assert list(ds.data_vars) == [name]
        assert ds[name].attrs["chemShortName"] == "aer_dust_dry"
        assert ds[name].attrs["chemName"] == "Dust Dry"


def test_unmapped_local_qualifier_collision_is_not_merged(tmp_path):
    from grib2io import templates

    source = Path(__file__).parent / "input_data" / "naqfc-20240514-pm25.grib2"
    target = tmp_path / "unmapped-qualifiers.grib2"
    with grib2io.open(source, use_index=False, save_index=False) as stream:
        original = stream[0]
        with target.open("wb") as output:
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

    with pytest.raises(ValueError, match="Ambiguous chemistry shortName.*exact identities"):
        xr.open_dataset(target, engine="grib2io", save_index=False)


def test_canonical_mode_keeps_same_alias_distinct_for_different_sizes(tmp_path):
    from grib2io import templates

    source_path = Path(__file__).parent / "input_data" / "naqfc-20240514-pm25.grib2"
    target = tmp_path / "different-sizes.grib2"
    names = []
    aliases = []
    with grib2io.open(source_path, use_index=False, save_index=False) as source:
        original = source[0]
        for scale in (1, 2):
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
            message.typeOfAerosol = 62000
            message.typeOfIntervalForAerosolSize = 7
            message.scaleFactorOfFirstSize = scale
            message.scaledValueOfFirstSize = 25
            message.scaleFactorOfSecondSize = scale
            message.scaledValueOfSecondSize = 25
            message.typeOfFirstFixedSurface = 1
            message.typeOfSecondFixedSurface = 255
            message.bitMapFlag = templates.Grib2Metadata(0, table="6.0")
            message.data = original.data.copy()
            names.append(message.canonicalName)
            aliases.append(message.shortName)
            message.pack()
            with target.open("ab") as output:
                output.write(message._msg)
    assert len(set(names)) == 2 and set(aliases) == set(names)
    with xr.open_dataset(target, engine="grib2io", save_index=False) as ds:
        assert set(ds.data_vars) == set(names)
        assert all(ds[name].attrs["shortName"] == name for name in names)
    with xr.open_dataset(target, engine="grib2io", save_index=False, filters={"shortName": aliases[0]}) as ds:
        assert set(ds.data_vars) == {names[0]}
    with xr.open_dataset(target, engine="grib2io", save_index=False, drop_variables=[names[0]]) as ds:
        assert set(ds.data_vars) == {names[1]}


def test_readable_names_separate_different_statistical_operations(tmp_path):
    source_path = Path(__file__).parent / "input_data" / "naqfc-20240514-pm25.grib2"
    target = tmp_path / "different-operations.grib2"
    names = []
    with grib2io.open(source_path, use_index=False, save_index=False) as source:
        original = source[0]
        values = original.data.copy()
        for operation in (0, 1):
            message = original.copy()
            message.statisticalProcess = operation
            message.data = values.copy()
            names.append(message.canonicalName)
            message.pack()
            with target.open("ab") as output:
                output.write(message._msg)
    with xr.open_dataset(target, engine="grib2io", save_index=False) as ds:
        assert set(ds.data_vars) == set(names)


def test_distinct_chemistry_identities_do_not_merge_across_generating_processes(tmp_path):
    import datetime

    source_path = Path(__file__).parent / "input_data" / "naqfc-20240514-pm25.grib2"
    target = tmp_path / "different-generating-processes.grib2"
    with grib2io.open(source_path, use_index=False, save_index=False) as source, target.open("wb") as output:
        original = source[0]
        for process in (0, 2):
            for lead in (0, 1):
                message = original.copy()
                message.typeOfGeneratingProcess = process
                message.leadTime = original.leadTime + datetime.timedelta(hours=lead)
                message.data = original.data.copy()
                message.pack()
                output.write(message._msg)

    with pytest.raises(ValueError, match="Ambiguous chemistry shortName"):
        xr.open_dataset(target, engine="grib2io", save_index=False)
    with grib2io.open(target, use_index=False, save_index=False) as source:
        short_name = source[0].shortName
        exact_name = source[0].variableIdentity.short_name
        with pytest.raises(ValueError, match="Ambiguous shortName"):
            source[short_name]
        with pytest.raises(ValueError, match="Ambiguous shortName"):
            source.select(canonicalName=short_name)
        assert len(source.select(canonicalName=exact_name)) == 2


def test_nonchemistry_statistical_processes_are_not_merged(tmp_path):
    import datetime

    source_path = Path(__file__).parent / "input_data" / "gfs.t00z.pgrb2.1p00.f024"
    target = tmp_path / "different-statistical-processes.grib2"
    with grib2io.open(source_path, use_index=False, save_index=False) as source, target.open("wb") as output:
        original = next(message for message in source if message.shortName == "TMAX")
        for statistic, lead in ((2, 0), (3, 1)):
            message = original.copy()
            message.statisticalProcess = statistic
            message.leadTime = original.leadTime + datetime.timedelta(hours=lead)
            message.data = original.data.copy()
            message.pack()
            output.write(message._msg)

    with pytest.raises(ValueError, match="filter to a single statisticalProcess"):
        xr.open_dataset(target, engine="grib2io", save_index=False)


def test_duplicate_record_coordinates_are_reported(tmp_path):
    source_path = Path(__file__).parent / "input_data" / "naqfc-20240514-pm25.grib2"
    target = tmp_path / "duplicate.grib2"
    data = source_path.read_bytes()
    target.write_bytes(data + data)
    with pytest.raises(ValueError, match="duplicate.*coordinate"):
        xr.open_dataset(target, engine="grib2io", save_index=False)


def test_single_naming_path_handles_mixed_templates(tmp_path):
    from grib2io import templates

    source_path = Path(__file__).parent / "input_data" / "naqfc-20240514-pm25.grib2"
    target = tmp_path / "mixed-templates.grib2"
    names = []
    with grib2io.open(source_path, use_index=False, save_index=False) as source:
        original = source[0]
        values = original.data.copy()
        interval = original.copy()
        interval.data = values.copy()
        aerosol = grib2io.Grib2Message(
            section0=original.section0.copy(),
            section1=original.section1.copy(),
            section2=original.section2,
            section3=original.section3.copy(),
            section5=original.section5.copy(),
            pdtn=44,
        )
        aerosol.parameterCategory = 13
        aerosol.parameterNumber = 193
        aerosol.typeOfAerosol = 62000
        aerosol.typeOfFirstFixedSurface = int(interval.typeOfFirstFixedSurface.value)
        aerosol.typeOfSecondFixedSurface = int(interval.typeOfSecondFixedSurface.value)
        aerosol.scaleFactorOfFirstFixedSurface = interval.scaleFactorOfFirstFixedSurface
        aerosol.scaledValueOfFirstFixedSurface = interval.scaledValueOfFirstFixedSurface
        aerosol.scaleFactorOfSecondFixedSurface = interval.scaleFactorOfSecondFixedSurface
        aerosol.scaledValueOfSecondFixedSurface = interval.scaledValueOfSecondFixedSurface
        aerosol.typeOfGeneratingProcess = interval.typeOfGeneratingProcess.value
        aerosol.unitOfForecastTime = interval.unitOfForecastTime.value
        aerosol.leadTime = interval.leadTime
        aerosol.bitMapFlag = templates.Grib2Metadata(0, table="6.0")
        aerosol.data = values.copy()
        with target.open("wb") as output:
            for message in (interval, aerosol):
                names.append(message.canonicalName)
                message.pack()
                output.write(message._msg)
    with xr.open_dataset(target, engine="grib2io", save_index=False) as ds:
        assert set(ds.data_vars) == set(names)


def test_chemistry_names_do_not_change_other_variable_names():
    path = Path(__file__).parent / "input_data" / "gfs_20221107" / "gfs.t00z.pgrb2.1p00.f012_subset"
    options = dict(engine="grib2io", save_index=False, filters={"productDefinitionTemplateNumber": 0, "typeOfFirstFixedSurface": 1})
    with xr.open_dataset(path, **options) as dataset:
        assert dataset.data_vars


def test_multifile_variable_names_are_stable(tmp_path):
    import datetime
    from grib2io.xarray_backend import open_mfdataset

    source_path = Path(__file__).parent / "input_data" / "naqfc-20240514-pm25.grib2"
    paths = []
    with grib2io.open(source_path, use_index=False, save_index=False) as source:
        original = source[0]
        values = original.data.copy()
        for index in range(2):
            message = original.copy()
            message.leadTime = original.leadTime + datetime.timedelta(hours=index)
            message.data = values.copy()
            message.pack()
            target = tmp_path / f"{index}.grib2"
            target.write_bytes(message._msg)
            paths.append(str(target))
        canonical = original.canonicalName
    with open_mfdataset(paths, save_index=False) as ds:
        assert set(ds.data_vars) == {canonical}
        assert ds.sizes["leadTime"] == 2


def test_xarray_write_reopens_with_same_identity(tmp_path):
    path = Path(__file__).parent / "input_data" / "naqfc-20240514-pm25.grib2"
    target = tmp_path / "xarray-write.grib2"
    with xr.open_dataset(path, engine="grib2io", save_index=False) as dataset:
        canonical = next(iter(dataset.data_vars))
        dataset[canonical].grib2io.to_grib2(target)
    with grib2io.open(target, use_index=False, save_index=False) as stream:
        import numpy as np

        with grib2io.open(path, use_index=False, save_index=False) as original:
            assert stream[0].canonicalName == canonical
            np.testing.assert_allclose(stream[0].data, original[0].data, atol=0.02, rtol=0, equal_nan=True)


def test_xarray_write_preserves_optional_product_coordinates(tmp_path):
    import numpy as np

    path = Path(__file__).parent / "input_data" / "naqfc-20240514-pm25.grib2"
    source_path = tmp_path / "coordinates.grib2"
    target = tmp_path / "coordinates-written.grib2"
    with grib2io.open(path, use_index=False, save_index=False) as stream:
        message = stream[0].copy()
        message.data = stream[0].data.copy()
        message._coordlist = np.asarray([1.25, 7.5], dtype=np.float32)
        message.pack()
        source_path.write_bytes(message._msg)
    with xr.open_dataset(source_path, engine="grib2io", save_index=False) as dataset:
        name = next(iter(dataset.data_vars))
        dataset[name].grib2io.to_grib2(target)
    with grib2io.open(target, use_index=False, save_index=False) as stream:
        np.testing.assert_array_equal(stream[0]._coordlist, [1.25, 7.5])


def test_xarray_rejects_varying_optional_product_coordinates(tmp_path):
    import datetime
    import numpy as np

    path = Path(__file__).parent / "input_data" / "naqfc-20240514-pm25.grib2"
    target = tmp_path / "varying-coordinates.grib2"
    with grib2io.open(path, use_index=False, save_index=False) as stream, target.open("wb") as output:
        original = stream[0]
        values = original.data.copy()
        for offset in (0, 1):
            message = original.copy()
            message.data = values.copy()
            message.leadTime = original.leadTime + datetime.timedelta(hours=offset)
            message._coordlist = np.asarray([1.0 + offset], dtype=np.float32)
            message.pack()
            output.write(message._msg)
    with pytest.raises(ValueError, match="product coordinates"):
        xr.open_dataset(target, engine="grib2io", save_index=False)


def test_xarray_write_preserves_multiple_statistical_ranges(tmp_path):
    import numpy as np

    source = Path(__file__).parent / "input_data" / "naqfc-20240514-pm25.grib2"
    source_path = tmp_path / "multiple-ranges.grib2"
    target = tmp_path / "multiple-ranges-written.grib2"
    with grib2io.open(source, use_index=False, save_index=False) as stream:
        message = stream[0].copy()
        message.data = stream[0].data.copy()
        message.numberOfTimeRanges = 2
        message.section4 = np.concatenate((message.section4, np.array([1, 2, 1, 6, 1, 3])))
        expected = message.section4.copy()
        message.pack()
        source_path.write_bytes(message._msg)
    with xr.open_dataset(source_path, engine="grib2io", save_index=False) as dataset:
        name = next(iter(dataset.data_vars))
        dataset[name].grib2io.to_grib2(target)
    with grib2io.open(target, use_index=False, save_index=False) as stream:
        np.testing.assert_array_equal(stream[0].section4, expected)
        assert stream[0].canonicalName == name


def test_ensemble_keeps_forecast_type_as_record_coordinate(tmp_path):
    from grib2io import templates

    source = Path(__file__).parent / "input_data" / "naqfc-20240514-pm25.grib2"
    target = tmp_path / "ensemble-types.grib2"
    with grib2io.open(source, use_index=False, save_index=False) as stream, target.open("wb") as output:
        original = stream[0]
        values = original.data.copy()
        names = []
        for ensemble_type in (2, 3):
            message = grib2io.Grib2Message(
                section0=original.section0.copy(),
                section1=original.section1.copy(),
                section2=original.section2,
                section3=original.section3.copy(),
                section5=original.section5.copy(),
                pdtn=45,
            )
            message.parameterCategory = 13
            message.parameterNumber = 193
            message.typeOfAerosol = 62000
            message.typeOfFirstFixedSurface = 1
            message.typeOfSecondFixedSurface = 255
            message.typeOfEnsembleForecast = ensemble_type
            message.perturbationNumber = 1
            message.numberOfEnsembleForecasts = 20
            message.bitMapFlag = templates.Grib2Metadata(0, table="6.0")
            message.data = values.copy()
            names.append(message.canonicalName)
            message.pack()
            output.write(message._msg)
    assert names[0] == names[1]
    rewritten = tmp_path / "ensemble-types-written.grib2"
    with xr.open_dataset(target, engine="grib2io", save_index=False) as ds:
        assert ds[names[0]].sizes["typeOfEnsembleForecast"] == 2
        assert set(ds["typeOfEnsembleForecast"].values) == {2, 3}
        ds[names[0]].grib2io.to_grib2(rewritten)
    with grib2io.open(rewritten, use_index=False, save_index=False) as stream:
        assert {message.typeOfEnsembleForecast.value for message in stream} == {2, 3}
        assert all(message.canonicalName == names[0] for message in stream)
