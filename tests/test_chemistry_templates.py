"""Checks against NCEP GRIB2 PDT 4.40 and 4.76 field order."""

import numpy as np
import pytest

from grib2io import templates


@pytest.mark.parametrize("pdtn", [40, 41, 42, 43, 76, 77, 78, 79])
def test_constituent_at_third_template_entry(pdtn):
    class Message:
        pass

    msg = Message()
    msg.pdtn = pdtn
    msg.section4 = np.arange(60, dtype=np.int64)
    descriptor = templates.ConstituentType()
    assert descriptor.__get__(msg).value == 4
    descriptor.__set__(msg, 300)
    assert msg.section4[4] == 300
    assert msg.section4[11] == 11


@pytest.mark.parametrize("pdtn", [76, 77, 78, 79])
def test_source_sink_follows_constituent(pdtn):
    class Message:
        pass

    msg = Message()
    msg.pdtn = pdtn
    msg.section4 = np.arange(60, dtype=np.int64)
    descriptor = templates.SourceSinkIndicator()
    assert descriptor.__get__(msg).value == 5
    descriptor.__set__(msg, 20)
    assert msg.section4[5] == 20
    assert msg.section4[12] == 12


@pytest.mark.parametrize(
    "pdtn,first",
    [(40, 3), (41, 3), (42, 3), (43, 3), (76, 4), (77, 4), (78, 4), (79, 4), (48, 13), (49, 13), (80, 14), (81, 14)],
)
def test_generating_process_and_forecast_fields(pdtn, first):
    # Entry positions from NCEP PDT 4.40, 4.48, 4.76 and 4.80.
    class Message:
        pass

    msg = Message()
    msg.pdtn = pdtn
    msg.section4 = np.arange(70, dtype=np.int64)
    fields = [
        templates.TypeOfGeneratingProcess(),
        templates.BackgroundGeneratingProcessIdentifier(),
        templates.GeneratingProcess(),
        templates.HoursAfterDataCutoff(),
        templates.MinutesAfterDataCutoff(),
        templates.UnitOfForecastTime(),
        templates.ValueOfForecastTime(),
    ]
    for offset, field in enumerate(fields):
        value = field.__get__(msg)
        assert getattr(value, "value", value) == first + offset + 2
        field.__set__(msg, 500 + offset)
        assert msg.section4[first + offset + 2] == 500 + offset


@pytest.mark.parametrize("pdtn,first", [(48, 8), (49, 8), (80, 9), (81, 9)])
def test_optical_wavelength_fields(pdtn, first):
    class Message:
        pass

    msg = Message()
    msg.pdtn = pdtn
    msg.section4 = np.arange(70, dtype=np.int64)
    fields = [
        templates.TypeOfIntervalForAerosolWavelength(),
        templates.ScaleFactorOfFirstWavelength(),
        templates.ScaledValueOfFirstWavelength(),
        templates.ScaleFactorOfSecondWavelength(),
        templates.ScaledValueOfSecondWavelength(),
    ]
    for offset, field in enumerate(fields):
        value = field.__get__(msg)
        assert getattr(value, "value", value) == first + offset + 2
        field.__set__(msg, 500 + offset)
        assert msg.section4[first + offset + 2] == 500 + offset


@pytest.mark.parametrize("pdtn,length", [(48, 26), (49, 29), (80, 27), (81, 30)])
def test_optical_template_allocation_length(pdtn, length):
    # NCEPLIBS-g2c v2.3.0 product template map lengths.
    assert templates.pdt_class_by_pdtn(pdtn)._len == length


@pytest.mark.parametrize("pdtn", [80, 81])
def test_source_sink_aerosol_size_follows_source_sink(pdtn):
    class Message:
        pass

    msg = Message()
    msg.pdtn = pdtn
    msg.section4 = np.arange(70, dtype=np.int64)
    fields = [
        templates.TypeOfIntervalForAerosolSize(),
        templates.ScaleFactorOfFirstSize(),
        templates.ScaledValueOfFirstSize(),
        templates.ScaleFactorOfSecondSize(),
        templates.ScaledValueOfSecondSize(),
    ]
    for offset, field in enumerate(fields):
        value = field.__get__(msg)
        assert getattr(value, "value", value) == 6 + offset
        field.__set__(msg, 500 + offset)
        assert msg.section4[6 + offset] == 500 + offset
    assert msg.section4[5] == 5


@pytest.mark.parametrize("pdtn,first", [(76, 11), (77, 11), (78, 11), (79, 11), (80, 21), (81, 21)])
def test_first_fixed_surface_location(pdtn, first):
    class Message:
        pass

    msg = Message()
    msg.pdtn = pdtn
    msg.section4 = np.arange(70, dtype=np.int64)
    field = templates.TypeOfFirstFixedSurface()
    assert field.__get__(msg).value == first + 2
    field.__set__(msg, 100)
    assert msg.section4[first + 2] == 100


@pytest.mark.parametrize("pdtn,first", [(41, 16), (43, 16), (77, 17), (79, 17), (49, 26), (81, 27)])
def test_ensemble_fields(pdtn, first):
    class Message:
        pass

    msg = Message()
    msg.pdtn = pdtn
    msg.section4 = np.arange(70, dtype=np.int64)
    msg.section4[1] = pdtn
    fields = [
        templates.TypeOfEnsembleForecast(),
        templates.PerturbationNumber(),
        templates.NumberOfEnsembleForecasts(),
    ]
    for offset, field in enumerate(fields):
        value = field.__get__(msg)
        assert getattr(value, "value", value) == first + offset + 2
        field.__set__(msg, 90 + offset)
        assert msg.section4[first + offset + 2] == 90 + offset


@pytest.mark.parametrize("pdtn,year", [(42, 16), (43, 19), (78, 17), (79, 20)])
def test_chemistry_statistical_fields(pdtn, year):
    class Message:
        pass

    msg = Message()
    msg.pdtn = pdtn
    msg.section4 = np.arange(70, dtype=np.int64)
    msg.section4[1] = pdtn
    fields = [
        templates.YearOfEndOfTimePeriod(),
        templates.MonthOfEndOfTimePeriod(),
        templates.DayOfEndOfTimePeriod(),
        templates.HourOfEndOfTimePeriod(),
        templates.MinuteOfEndOfTimePeriod(),
        templates.SecondOfEndOfTimePeriod(),
        templates.NumberOfTimeRanges(),
        templates.NumberOfMissingValues(),
        templates.StatisticalProcess(),
        templates.TypeOfTimeIncrementOfStatisticalProcess(),
        templates.UnitOfTimeRangeOfStatisticalProcess(),
        templates.TimeRangeOfStatisticalProcess(),
        templates.UnitOfTimeRangeOfSuccessiveFields(),
        templates.TimeIncrementOfSuccessiveFields(),
    ]
    for offset, field in enumerate(fields):
        value = field.__get__(msg)
        assert getattr(value, "value", value) == year + offset + 2
        field.__set__(msg, 100 + offset)
        assert msg.section4[year + offset + 2] == 100 + offset


@pytest.mark.parametrize("pdtn,year", [(42, 16), (43, 19), (78, 17), (79, 20)])
def test_chemistry_valid_date_uses_interval_end(pdtn, year):
    import datetime

    class Message:
        refDate = datetime.datetime(2024, 1, 1)
        leadTime = datetime.timedelta(hours=1)

    msg = Message()
    msg.section4 = np.zeros(70, dtype=np.int64)
    msg.section4[1] = pdtn
    msg.section4[year + 2 : year + 8] = [2024, 5, 14, 6, 30, 0]
    assert templates.ValidDate().__get__(msg) == datetime.datetime(2024, 5, 14, 6, 30)


@pytest.mark.parametrize("pdtn,first", [(40, 10), (43, 10), (49, 20), (76, 11), (79, 11), (80, 21), (81, 21)])
def test_fixed_surface_info_uses_template_surface_positions(pdtn, first):
    class Message:
        pass

    msg = Message()
    msg.pdtn = pdtn
    msg.section4 = np.zeros(70, dtype=np.int64)
    msg.section4[first + 2] = 1
    msg.section4[first + 5] = 255
    assert templates.FixedSfc1Info().__get__(msg) == templates.Grib2Metadata(1, table="4.5").definition
    assert templates.FixedSfc2Info().__get__(msg) == [None, None]


@pytest.mark.parametrize("pdtn", [44, 45, 46, 47, 50, 82, 83, 84, 85])
def test_aerosol_template_layout_from_pinned_wmo(pdtn):
    """Cross-check each exposed field against WMO's pinned template."""
    import csv
    from pathlib import Path

    root = Path(__file__).parents[1] / "make_grib2_tables" / "reference" / "wmo-331c0e21"
    with (root / f"GRIB2_Template_4_{pdtn}_ProductDefinitionTemplate_en.csv").open(newline="", encoding="utf-8-sig") as source:
        rows = list(csv.DictReader(source))
    exact = {
        "Aerosol type": "typeOfAerosol",
        "Source or sink": "sourceSinkIndicator",
        "Type of interval for first and second sizes": "typeOfIntervalForAerosolSize",
        "Type of interval for first and second size": "typeOfIntervalForAerosolSize",
        "Scale factor of first size": "scaleFactorOfFirstSize",
        "Scaled value of first size in metres": "scaledValueOfFirstSize",
        "Scale factor of second size": "scaleFactorOfSecondSize",
        "Scaled value of second size in metres": "scaledValueOfSecondSize",
        "Type of generating process": "typeOfGeneratingProcess",
        "Type of first fixed surface": "typeOfFirstFixedSurface",
        "Scale factor of first fixed surface": "scaleFactorOfFirstFixedSurface",
        "Scaled value of first fixed surface": "scaledValueOfFirstFixedSurface",
        "Type of second fixed surface": "typeOfSecondFixedSurface",
        "Scale factor of second fixed surface": "scaleFactorOfSecondFixedSurface",
        "Scaled value of second fixed surface": "scaledValueOfSecondFixedSurface",
        "Background generating process identifier (defined by originating centre)": "backgroundGeneratingProcessIdentifier",
        "Analysis or forecast generating process identifier (defined by originating centre)": "generatingProcess",
        "Forecast generating process identifier (defined by originating centre)": "generatingProcess",
        "Hours after reference time of data cut-off": "hoursAfterDataCutoff",
        "Hours of observational data cut-off after reference time": "hoursAfterDataCutoff",
        "Minutes after reference time of data cut-off": "minutesAfterDataCutoff",
        "Minutes of observational data cut-off after reference time": "minutesAfterDataCutoff",
        "Indicator of unit of time range": "unitOfForecastTime",
        "Forecast time in units defined by octet 31": "valueOfForecastTime",
        "Forecast time in units defined by octet 32": "valueOfForecastTime",
        "Type of ensemble forecast": "typeOfEnsembleForecast",
        "Perturbation number": "perturbationNumber",
        "Number of forecasts in ensemble": "numberOfEnsembleForecasts",
    }
    template = templates.pdt_class_by_pdtn(pdtn)

    class Message:
        pass

    msg = Message()
    msg.pdtn = pdtn
    msg.section4 = np.arange(100, dtype=np.int64)
    msg.section4[1] = pdtn
    for index, row in enumerate(rows):
        attr = exact.get(row["Contents_en"])
        if attr is None:
            continue
        value = getattr(template.__dataclass_fields__[attr].default, "__get__")(msg)
        assert getattr(value, "value", value) == index + 2, (pdtn, attr, index)


@pytest.mark.parametrize("pdtn,length", [(44, 21), (45, 24), (46, 35), (47, 38), (50, 21), (82, 36), (83, 40), (84, 39), (85, 38)])
def test_aerosol_template_base_lengths(pdtn, length):
    assert templates.pdt_class_by_pdtn(pdtn)._len == length


@pytest.mark.parametrize("pdtn", [82, 83, 84, 85])
def test_non_optical_aerosol_templates_have_no_wavelength_fields(pdtn):
    fields = templates.pdt_class_by_pdtn(pdtn).__dataclass_fields__
    assert "firstWavelength" not in fields
    assert "scaledValueOfFirstWavelength" not in fields


def test_pdt85_has_no_source_sink_field():
    assert "sourceSinkIndicator" not in templates.pdt_class_by_pdtn(85).__dataclass_fields__


@pytest.mark.parametrize("pdtn,year", [(46, 21), (47, 24), (82, 22), (83, 25), (84, 25), (85, 24)])
def test_aerosol_statistical_fields(pdtn, year):
    class Message:
        pass

    msg = Message()
    msg.pdtn = pdtn
    msg.section4 = np.arange(80, dtype=np.int64)
    msg.section4[1] = pdtn
    fields = [
        templates.YearOfEndOfTimePeriod(),
        templates.MonthOfEndOfTimePeriod(),
        templates.DayOfEndOfTimePeriod(),
        templates.HourOfEndOfTimePeriod(),
        templates.MinuteOfEndOfTimePeriod(),
        templates.SecondOfEndOfTimePeriod(),
        templates.NumberOfTimeRanges(),
        templates.NumberOfMissingValues(),
        templates.StatisticalProcess(),
        templates.TypeOfTimeIncrementOfStatisticalProcess(),
        templates.UnitOfTimeRangeOfStatisticalProcess(),
        templates.TimeRangeOfStatisticalProcess(),
        templates.UnitOfTimeRangeOfSuccessiveFields(),
        templates.TimeIncrementOfSuccessiveFields(),
    ]
    for offset, field in enumerate(fields):
        value = field.__get__(msg)
        assert getattr(value, "value", value) == year + offset + 2
        field.__set__(msg, 100 + offset)
        assert msg.section4[year + offset + 2] == 100 + offset


def test_pdt85_exposes_statistical_fields():
    fields = templates.pdt_class_by_pdtn(85).__dataclass_fields__
    assert "yearOfEndOfTimePeriod" in fields
    assert "numberOfTimeRanges" in fields
    assert "statisticalProcess" in fields


@pytest.mark.parametrize("pdtn,year", [(46, 21), (47, 24), (82, 22), (83, 25), (84, 25), (85, 24)])
def test_aerosol_interval_valid_date(pdtn, year):
    import datetime

    class Message:
        refDate = datetime.datetime(2024, 1, 1)
        leadTime = datetime.timedelta(hours=1)

    msg = Message()
    msg.section4 = np.zeros(80, dtype=np.int64)
    msg.section4[1] = pdtn
    msg.section4[year + 2 : year + 8] = [2024, 5, 14, 6, 30, 0]
    assert templates.ValidDate().__get__(msg) == datetime.datetime(2024, 5, 14, 6, 30)


@pytest.mark.parametrize("pdtn,length", [(40, 16), (41, 19), (42, 30), (43, 33), (76, 17), (77, 20), (78, 31), (79, 34)])
def test_chemical_template_base_lengths(pdtn, length):
    assert templates.pdt_class_by_pdtn(pdtn)._len == length


@pytest.mark.parametrize("pdtn", [57, 68])
def test_distribution_templates_are_not_silently_mapped_to_another_layout(pdtn):
    with pytest.raises(KeyError):
        templates.pdt_class_by_pdtn(pdtn)


@pytest.mark.parametrize("pdtn,first", [(40, 10), (43, 10), (44, 15), (47, 15), (49, 20), (76, 11), (79, 11), (80, 21), (82, 16), (83, 16), (85, 15)])
def test_level_string_uses_correct_template_position(pdtn, first):
    from grib2io import tables

    template = np.zeros(80, dtype=np.int64)
    template[first] = 1
    template[first + 3] = 255
    assert tables.get_wgrib2_level_string(pdtn, template) == tables.get_wgrib2_level_string(0, np.array([0] * 9 + [1, 0, 0, 255, 0, 0]))


def test_pdt58_parameter_resize_preserves_following_fields():
    template = templates.pdt_class_by_pdtn(58)()
    template.pdtn = 58
    template.section4 = np.zeros(template._len + 2, dtype=np.int64)
    template.section4[1] = 58
    template.valueOfForecastTime = 6
    template.typeOfFirstFixedSurface = 1
    template.typeOfSecondFixedSurface = 255
    template.perturbationNumber = 4
    template.distributionParameters = [(2, 125), (-3, 250)]
    assert template.distributionParameters == [(2, 125), (-3, 250)]
    assert template.valueOfForecastTime == 6
    assert template.typeOfFirstFixedSurface.value == 1
    assert template.perturbationNumber == 4
    template.distributionParameters = []
    assert template.distributionParameters == []
    assert template.valueOfForecastTime == 6
    assert template.typeOfFirstFixedSurface.value == 1
    assert template.perturbationNumber == 4


def test_pdt58_parameter_setter_rejects_invalid_values_without_mutation():
    template = templates.pdt_class_by_pdtn(58)()
    template.pdtn = 58
    template.section4 = np.zeros(template._len + 2, dtype=np.int64)
    template.section4[1] = 58
    expected = template.section4.copy()
    for invalid in [[(128, 1)], [(1, 2147483648)], [(1.5, 2)], [(True, 2)], [(1,)]]:
        with pytest.raises(ValueError):
            template.distributionParameters = invalid
        np.testing.assert_array_equal(template.section4, expected)


def test_pdt58_distribution_metadata_rejects_out_of_range_values():
    template = templates.pdt_class_by_pdtn(58)()
    template.pdtn = 58
    template.section4 = np.zeros(template._len + 2, dtype=np.int64)
    template.section4[1] = 58
    expected = template.section4.copy()
    for attr, value in [
        ("numberOfDistributionModes", 65536),
        ("distributionModeNumber", -1),
        ("typeOfDistributionFunction", 65536),
        ("typeOfEnsembleForecast", 256),
        ("valueOfForecastTime", 2147483648),
    ]:
        with pytest.raises(ValueError):
            setattr(template, attr, value)
        np.testing.assert_array_equal(template.section4, expected)


def test_chemistry_lead_and_duration_setters_respect_encoded_time_units():
    import datetime
    import grib2io

    message = grib2io.Grib2Message(gdtn=0, pdtn=42, drtn=0)
    message.unitOfForecastTime = 0  # minutes
    message.unitOfTimeRangeOfStatisticalProcess = 0
    message.numberOfTimeRanges = 1
    message.timeRangeOfStatisticalProcess = 30
    message.leadTime = datetime.timedelta(minutes=90)
    assert message.valueOfForecastTime == 60
    assert message.leadTime == datetime.timedelta(minutes=90)
    message.duration = datetime.timedelta(minutes=45)
    assert message.timeRangeOfStatisticalProcess == 45
    assert message.valueOfForecastTime == 45
    assert message.leadTime == datetime.timedelta(minutes=90)


def test_distribution_interval_lead_setter_updates_end_time():
    import datetime
    import grib2io

    message = grib2io.Grib2Message(gdtn=0, pdtn=67, drtn=0)
    message.unitOfForecastTime = 1
    message.unitOfTimeRangeOfStatisticalProcess = 1
    message.numberOfTimeRanges = 1
    message.timeRangeOfStatisticalProcess = 6
    message.leadTime = datetime.timedelta(hours=12)
    assert message.valueOfForecastTime == 6
    assert message.validDate == message.refDate + datetime.timedelta(hours=12)


@pytest.mark.parametrize("pdtn", [42, 67])
def test_unrepresentable_duration_does_not_mutate_message(pdtn):
    import datetime
    import grib2io

    message = grib2io.Grib2Message(gdtn=0, pdtn=pdtn, drtn=0)
    message.unitOfForecastTime = 1
    message.unitOfTimeRangeOfStatisticalProcess = 0
    message.numberOfTimeRanges = 1
    message.timeRangeOfStatisticalProcess = 60
    message.leadTime = datetime.timedelta(hours=3)
    before = message.section4.copy()
    with pytest.raises(ValueError):
        message.duration = datetime.timedelta(minutes=30)
    np.testing.assert_array_equal(message.section4, before)


@pytest.mark.parametrize("pdtn", [57, 68])
def test_unsupported_distribution_construction_explains_template(pdtn):
    import grib2io

    with pytest.raises(KeyError, match=f"4\\.{pdtn}.*unsupported"):
        grib2io.Grib2Message(gdtn=0, pdtn=pdtn, drtn=0)


def test_aerosol_ensemble_pdt45_is_point_in_time():
    import datetime
    import grib2io

    message = grib2io.Grib2Message(gdtn=0, pdtn=45, drtn=0)
    message.unitOfForecastTime = 1
    message.valueOfForecastTime = 3
    assert message.duration == datetime.timedelta(0)
    assert message.leadTime == datetime.timedelta(hours=3)
