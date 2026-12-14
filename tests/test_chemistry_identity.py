"""Contract tests for the reversible, order-independent identity encoding."""

import pytest

from grib2io.chemistry_identity import VariableIdentity, scaled_decimal


def test_exact_decimal_normalization_and_missing():
    assert scaled_decimal(2, 125) == scaled_decimal(3, 1250)
    assert scaled_decimal(-1, 0) == scaled_decimal(4, 0)
    assert scaled_decimal(None, None) != scaled_decimal(0, 0)
    assert scaled_decimal(1, None) != scaled_decimal(None, None)


def test_identity_roundtrip_and_mapping_order_independence():
    a = VariableIdentity.from_mapping({"parameter": [0, 13, 193], "size": scaled_decimal(2, 125)})
    b = VariableIdentity.from_mapping({"size": scaled_decimal(3, 1250), "parameter": [0, 13, 193]})
    assert a == b
    assert a.short_name == b.short_name
    assert VariableIdentity.from_short_name(a.short_name) == a
    assert a.short_name.isidentifier()


@pytest.mark.parametrize(
    ("aerosol", "limit", "name"),
    [
        (62000, 10, "colmassTotalPM10"),
        (62000, 2.5, "colmassTotalPM25"),
        (62001, 2.5, "colmassDUPM25"),
        (62008, 2.5, "colmassSSPM25"),
        (62006, 2.5, "colmassSO4DryPM25"),
        (62009, 0.0236, "colmassBC_below_first_0p0236um"),
        (62010, 0.0424, "colmassOC_below_first_0p0424um"),
    ],
)
def test_ncep_aerosol_column_mass_uses_readable_compact_names(aerosol, limit, name):
    import grib2io

    message = grib2io.Grib2Message(gdtn=0, pdtn=48, drtn=0)
    message.section1[:4] = [7, 0, 37, 1]
    message.parameterCategory = 20
    message.parameterNumber = 1
    message.typeOfFirstFixedSurface = 10
    message.typeOfSecondFixedSurface = 255
    message.typeOfGeneratingProcess = 2
    message.typeOfAerosol = aerosol
    message.typeOfIntervalForAerosolSize = 0
    scale, value = {10: (6, 10), 2.5: (7, 25), 0.0236: (10, 236), 0.0424: (10, 424)}[limit]
    message.scaleFactorOfFirstSize = scale
    message.scaledValueOfFirstSize = value
    assert message.canonicalName == name

    restored = grib2io.Grib2Message(gdtn=0, pdtn=48, drtn=0)
    restored.section1[:4] = [7, 0, 37, 1]
    restored.typeOfFirstFixedSurface = 10
    restored.typeOfSecondFixedSurface = 255
    restored.typeOfGeneratingProcess = 2
    restored.typeOfIntervalForAerosolWavelength = 255
    restored.shortName = name
    assert restored.canonicalName == name
    assert restored.parameterCategory == 20
    assert restored.parameterNumber == 1
    assert restored.typeOfAerosol.value == aerosol


def test_distinct_identity_names_are_not_allocated_by_order():
    keys = [
        VariableIdentity.from_mapping({"parameter": [0, category, 193], "species": species}) for category in (13, 14, 20) for species in (0, 1, 65535)
    ]
    assert len({key.short_name for key in keys}) == len(keys)
    assert [key.short_name for key in reversed(keys)] == list(reversed([key.short_name for key in keys]))


@pytest.mark.parametrize("value", ["other", "chem1_x", "chem1_zzzz"])
def test_invalid_canonical_names_rejected(value):
    with pytest.raises(ValueError):
        VariableIdentity.from_short_name(value)


def test_message_identity_uses_raw_qualifiers_and_excludes_record_coordinates():
    import grib2io
    from grib2io.chemistry_identity import identity_from_message

    first = grib2io.Grib2Message(gdtn=0, pdtn=44, drtn=0)
    first.section1[:4] = [7, 0, 37, 1]
    first.parameterCategory = 13
    first.parameterNumber = 193
    first.typeOfAerosol = 62000
    first.typeOfIntervalForAerosolSize = 1
    first.scaleFactorOfFirstSize = 2
    first.scaledValueOfFirstSize = 125
    second = first.copy()
    second.scaleFactorOfFirstSize = 3
    second.scaledValueOfFirstSize = 1250
    second.valueOfForecastTime = 10
    second.scaledValueOfFirstFixedSurface = 50
    assert identity_from_message(first) == identity_from_message(second)
    second.typeOfAerosol = 62001
    assert identity_from_message(first) != identity_from_message(second)
    second.typeOfAerosol = 62000
    second.section1[0] = 8
    assert identity_from_message(first) != identity_from_message(second)


def test_identity_separates_raw_missing_from_absent_qualifiers():
    import grib2io
    from grib2io.chemistry_identity import identity_from_message

    aerosol = grib2io.Grib2Message(gdtn=0, pdtn=44, drtn=0)
    chemical = grib2io.Grib2Message(gdtn=0, pdtn=40, drtn=0)
    aerosol.typeOfAerosol = 65535
    chemical.constituentType = 65535
    assert identity_from_message(aerosol) != identity_from_message(chemical)


@pytest.mark.parametrize("pdtn", [40, 41, 42, 43, 44, 45, 46, 47, 48, 49, 58, 67, 76, 77, 78, 79, 80, 81, 82, 83, 84, 85])
def test_each_supported_chemistry_template_can_form_identity(pdtn):
    import grib2io
    from grib2io.chemistry_identity import identity_from_message

    message = grib2io.Grib2Message(gdtn=0, pdtn=pdtn, drtn=0)
    if "numberOfTimeRanges" in message.__dataclass_fields__:
        message.numberOfTimeRanges = 1
    identity = identity_from_message(message)
    assert identity.as_mapping()["template"] == pdtn
    assert identity == VariableIdentity.from_short_name(identity.short_name)


@pytest.mark.parametrize("pdtn", [42, 43, 46, 47, 67, 78, 79, 82, 83, 84, 85])
def test_statistical_operation_contributes_to_identity(pdtn):
    import grib2io
    from grib2io import templates
    from grib2io.chemistry_identity import identity_from_message

    message = grib2io.Grib2Message(gdtn=0, pdtn=pdtn, drtn=0)
    message.numberOfTimeRanges = 1
    changed = message.copy()
    offset = (28 if pdtn == 67 else templates.StatisticalProcess._key[pdtn]) + 2
    changed.section4[offset] = 1
    assert identity_from_message(message) != identity_from_message(changed)


def test_statistical_range_order_matters_but_duration_is_a_coordinate():
    import grib2io
    import numpy as np
    from grib2io import templates
    from grib2io.chemistry_identity import identity_from_message

    message = grib2io.Grib2Message(gdtn=0, pdtn=42, drtn=0)
    message.numberOfTimeRanges = 2
    start = templates.StatisticalProcess._key[42] + 2
    message.section4[start : start + 6] = [0, 1, 1, 6, 1, 3]
    message.section4 = np.concatenate((message.section4, np.array([1, 2, 1, 12, 1, 6])))
    changed = message.copy()
    changed.section4[start + 3] = 24
    assert identity_from_message(message) == identity_from_message(changed)
    changed.section4[start : start + 6], changed.section4[start + 6 : start + 12] = (
        changed.section4[start + 6 : start + 12].copy(),
        changed.section4[start : start + 6].copy(),
    )
    assert identity_from_message(message) != identity_from_message(changed)


def test_local_qualifier_adds_producer_context():
    import grib2io
    from grib2io.chemistry_identity import identity_from_message

    message = grib2io.Grib2Message(gdtn=0, pdtn=44, drtn=0)
    message.section1[:4] = [7, 0, 37, 1]
    message.typeOfAerosol = 63001
    changed = message.copy()
    changed.section1[0] = 8
    assert identity_from_message(message) != identity_from_message(changed)
    message.typeOfAerosol = changed.typeOfAerosol = 10
    assert identity_from_message(message) == identity_from_message(changed)


def test_real_naqfc_records_expose_and_select_canonical_name():
    from pathlib import Path
    import grib2io

    folder = Path(__file__).parent / "input_data"
    identities = []
    for name, readable_name in (
        ("naqfc-20240514-o3.grib2", "O3"),
        ("naqfc-20240514-pm25.grib2", "PMTF"),
    ):
        with grib2io.open(folder / name, use_index=False, save_index=False) as source:
            message = source[0]
            identities.append(message.variableIdentity)
            assert message.canonicalName == readable_name
            assert VariableIdentity.from_short_name(message.variableIdentity.short_name) == message.variableIdentity
            assert source.select(canonicalName=message.canonicalName) == [message]
            assert source[message.canonicalName] == [message]
            assert source.select(canonicalName=message.variableIdentity.short_name) == [message]
            assert source[message.variableIdentity.short_name] == [message]
    assert identities[0] != identities[1]


def test_message_names_use_human_chemistry_concepts_and_keep_exact_identity():
    import grib2io

    aerosol = grib2io.Grib2Message(gdtn=0, pdtn=44, drtn=0)
    aerosol.section1[:4] = [7, 0, 2, 1]
    aerosol.parameterCategory = 13
    aerosol.parameterNumber = 193
    aerosol.typeOfAerosol = 62001
    aerosol.typeOfIntervalForAerosolSize = 7
    aerosol.scaleFactorOfFirstSize = 8
    aerosol.scaledValueOfFirstSize = 3
    aerosol.scaleFactorOfSecondSize = 8
    aerosol.scaledValueOfSecondSize = 55

    assert aerosol.chemShortName == "aer_dust_dry"
    assert aerosol.chemName == "Dust Dry"
    assert aerosol.canonicalName == "PMTF_aer_dust_dry_0p03um_0p55um"
    identity = aerosol.variableIdentity
    assert identity.short_name.startswith("chem1_")
    assert VariableIdentity.from_short_name(identity.short_name) == identity


def test_constituent_message_names_use_ncep_formula_or_name():
    import grib2io

    message = grib2io.Grib2Message(gdtn=0, pdtn=40, drtn=0)
    message.section1[:4] = [7, 0, 37, 1]
    message.parameterCategory = 20
    message.parameterNumber = 2
    message.constituentType = 62400
    assert message.chemShortName == "dst_calc"
    assert message.chemName == "Calcite"
    assert message.canonicalName == "mmrdst_calc"


@pytest.mark.parametrize("code", [13, 62004, 62400])
def test_underscore_species_names_can_be_applied(code):
    import grib2io

    source = grib2io.Grib2Message(gdtn=0, pdtn=40, drtn=0)
    source.section1[:4] = [7, 0, 37, 1]
    source.parameterCategory = 20
    source.parameterNumber = 3
    source.constituentType = code
    name = source.canonicalName

    restored = grib2io.Grib2Message(gdtn=0, pdtn=40, drtn=0)
    restored.section1[:4] = [7, 0, 37, 1]
    restored.shortName = name
    assert restored.canonicalName == name
    assert restored.constituentType == code


def test_unknown_local_concepts_are_not_mapped_from_another_center():
    import grib2io

    source = grib2io.Grib2Message(gdtn=0, pdtn=40, drtn=0)
    source.section1[:4] = [98, 0, 37, 1]
    source.parameterCategory = 20
    source.parameterNumber = 2
    source.constituentType = 65507
    assert source.chemistryName.short_name is None
    assert source.chemistryName.status == "unknown-local"
    assert source.variableIdentity.as_mapping()["constituentType"] == 65507


def test_gefs_optical_names_are_short_stable_and_reversible():
    import grib2io
    from pathlib import Path

    path = Path(__file__).parent / "input_data" / "gefs.chem.t00z.a2d_0p25.f000.grib2_subset"
    with grib2io.open(path, use_index=False, save_index=False) as source:
        total = source[3]
        dust = source[5]
        assert total.shortName == "aod550"
        assert dust.shortName == "duaod550"
        assert source.select(shortName="aod550") == [total]
        assert source.select(shortName="duaod550") == [dust]
        assert total.shortName != dust.shortName
        restored = grib2io.Grib2Message(gdtn=0, pdtn=48, drtn=0)
        restored.shortName = total.shortName
        assert restored.variableIdentity == total.variableIdentity
        changed = total.copy(deep=True)
        changed.scaledValueOfSecondWavelength += 1
        assert changed.shortName != total.shortName
        changed = total.copy(deep=True)
        changed.scaledValueOfFirstSize += 1
        assert changed.shortName != total.shortName


def test_all_curated_optical_names_roundtrip_their_exact_identity():
    from grib2io.tables.curated_product_names import _NAME_TO_IDENTITY, curated_product_name

    assert len(set(_NAME_TO_IDENTITY.values())) == len(_NAME_TO_IDENTITY)
    for name, identity in _NAME_TO_IDENTITY.items():
        assert curated_product_name(identity) == name


def test_gefs_optical_quantities_remain_distinct():
    import grib2io
    from pathlib import Path

    path = Path(__file__).parent / "input_data" / "gefs.chem.t00z.a2d_0p25.f000.grib2_subset"
    with grib2io.open(path, use_index=False, save_index=False) as source:
        assert source[0].shortName == "asy340"
        assert source[1].shortName == "ssa340"
        assert source[4].shortName == "aodabs550"
        assert source[6].shortName == "duaodabs550"
        assert source[10].shortName == "suaodabs550"
        for index in (0, 1, 4, 6, 8, 10, 12, 14):
            message = source[index]
            restored = grib2io.Grib2Message(gdtn=0, pdtn=48, drtn=0)
            restored.shortName = message.shortName
            assert restored.variableIdentity == message.variableIdentity


def test_gefs_particulate_species_names_are_compact_and_distinct():
    import grib2io
    from pathlib import Path

    path = Path(__file__).parent / "input_data" / "gefs.chem.t00z.a2d_0p25.f000.grib2_subset"
    with grib2io.open(path, use_index=False, save_index=False) as source:
        expected = ("duPMTF", "duPMTC", "ssPMTF", "totalPMTC", "totalPMTF")
        for index, name in enumerate(expected, 19):
            message = source[index]
            assert message.shortName == name
            restored = grib2io.Grib2Message(gdtn=0, pdtn=48, drtn=0)
            restored.shortName = name
            assert restored.variableIdentity == message.variableIdentity


@pytest.mark.parametrize(
    ("constituent", "expected"),
    [
        (60029, "emisAROO2"),
        (10010, "emisC2H2"),
        (10007, "emisCH3CN"),
        (10055, "emisCH3O2NO2"),
        (10006, "emisHCN"),
    ],
)
def test_ncep_gas_emissions_use_compact_formula_names(constituent, expected):
    import grib2io

    message = grib2io.Grib2Message(gdtn=0, pdtn=40, drtn=0)
    message.section1[:4] = [7, 0, 2, 1]
    message.parameterCategory = 20
    message.parameterNumber = 3
    message.constituentType = constituent
    message.typeOfFirstFixedSurface = 1
    message.typeOfSecondFixedSurface = 255
    message.typeOfGeneratingProcess = 2
    assert message.shortName == expected
    restored = grib2io.Grib2Message(gdtn=0, pdtn=40, drtn=0)
    restored.section1[:4] = [7, 0, 2, 1]
    restored.typeOfFirstFixedSurface = 1
    restored.typeOfSecondFixedSurface = 255
    restored.typeOfGeneratingProcess = 2
    restored.shortName = expected
    assert restored.variableIdentity == message.variableIdentity
    changed = message.copy(deep=True)
    changed.typeOfGeneratingProcess = 0
    assert changed.shortName == message.shortName


@pytest.mark.parametrize(
    ("parameter", "constituent", "expected"),
    [
        (3, 3, "emisCO2"),
        (6, 10, "drydepNH4"),
        (7, 10, "wetdepNH4"),
        (9, 10, "wetdepLSNH4"),
        (10, 10, "wetdepConvNH4"),
        (12, 11, "drydepFluxNO"),
        (53, 5, "grossprodNO2"),
        (54, 5, "grosslossNO2"),
    ],
)
def test_ncep_chemistry_quantity_names_are_compact_and_reversible(parameter, constituent, expected):
    import grib2io

    message = grib2io.Grib2Message(gdtn=0, pdtn=40, drtn=0)
    message.section1[:4] = [7, 0, 2, 1]
    message.parameterCategory = 20
    message.parameterNumber = parameter
    message.constituentType = constituent
    message.typeOfFirstFixedSurface = 1
    message.typeOfSecondFixedSurface = 255
    message.typeOfGeneratingProcess = 2
    assert message.shortName == expected

    restored = grib2io.Grib2Message(gdtn=0, pdtn=40, drtn=0)
    restored.section1[:4] = [7, 0, 2, 1]
    restored.typeOfFirstFixedSurface = 1
    restored.typeOfSecondFixedSurface = 255
    restored.typeOfGeneratingProcess = 2
    restored.shortName = expected
    assert restored.variableIdentity == message.variableIdentity


@pytest.mark.parametrize(
    ("parameter", "aerosol", "expected"),
    [
        (6, 62003, "drydepNH4Dry"),
        (9, 62003, "wetdepLSNH4Dry"),
        (10, 62003, "wetdepConvNH4Dry"),
        (11, 62003, "sedimNH4Dry"),
        (12, 62032, "drydepFluxSOAbio"),
        (9, 62032, "wetdepLSSOAbio"),
        (10, 62032, "wetdepConvSOAbio"),
        (11, 62032, "sedimSOAbio"),
        (12, 62033, "drydepFluxSOAanthro"),
        (9, 62033, "wetdepLSSOAanthro"),
        (10, 62033, "wetdepConvSOAanthro"),
        (11, 62033, "sedimSOAanthro"),
    ],
)
def test_ncep_aerosol_fluxes_use_readable_quantity_species_names(parameter, aerosol, expected):
    import grib2io

    message = grib2io.Grib2Message(gdtn=0, pdtn=44, drtn=0)
    message.section1[:4] = [7, 0, 2, 1]
    message.parameterCategory = 20
    message.parameterNumber = parameter
    message.typeOfAerosol = aerosol
    message.typeOfFirstFixedSurface = 1
    message.typeOfSecondFixedSurface = 255
    message.typeOfGeneratingProcess = 2
    message.typeOfIntervalForAerosolSize = 255
    for side in ("First", "Second"):
        setattr(message, "scaleFactorOf" + side + "Size", 255)
        setattr(message, "scaledValueOf" + side + "Size", -2147483647)
    assert message.shortName == expected
    restored = grib2io.Grib2Message(gdtn=0, pdtn=44, drtn=0)
    restored.section1[:4] = [7, 0, 2, 1]
    restored.typeOfFirstFixedSurface = 1
    restored.typeOfSecondFixedSurface = 255
    restored.typeOfGeneratingProcess = 2
    restored.typeOfIntervalForAerosolSize = 255
    for side in ("First", "Second"):
        setattr(restored, "scaleFactorOf" + side + "Size", 255)
        setattr(restored, "scaledValueOf" + side + "Size", -2147483647)
    restored.shortName = expected
    assert restored.variableIdentity == message.variableIdentity


def test_new_messages_do_not_share_default_section_metadata():
    import grib2io

    first = grib2io.Grib2Message(gdtn=0, pdtn=40, drtn=0)
    first.section1[:4] = [98, 0, 37, 1]
    second = grib2io.Grib2Message(gdtn=0, pdtn=40, drtn=0)
    second.section1[:4] = [7, 0, 37, 1]
    assert list(first.section1[:4]) == [98, 0, 37, 1]


def test_generated_readable_chemical_short_name_roundtrips_in_older_table_context():
    import grib2io

    source = grib2io.Grib2Message(gdtn=0, pdtn=40, drtn=0)
    source.section1[:4] = [7, 0, 22, 0]
    source.parameterCategory = 20
    source.parameterNumber = 2
    source.constituentType = 3
    assert source.shortName == "mmrCO2"

    restored = grib2io.Grib2Message(gdtn=0, pdtn=40, drtn=0)
    restored.section1[:4] = [7, 0, 22, 0]
    restored.shortName = source.shortName
    assert restored.shortName == source.shortName
    assert restored.parameterCategory == 20
    assert restored.parameterNumber == 2
    assert restored.constituentType.value == 3


def test_source_sink_qualifiers_make_ncep_species_names_unique():
    import grib2io

    first = grib2io.Grib2Message(gdtn=0, pdtn=76, drtn=0)
    first.section1[:4] = [7, 0, 37, 1]
    first.parameterCategory = 20
    first.parameterNumber = 2
    first.constituentType = 62400
    first.sourceSinkIndicator = 12
    second = first.copy()
    second.sourceSinkIndicator = 13
    assert first.canonicalName == "mmrdst_calc_elevated_anthropogenic_sources_s12"
    assert second.canonicalName == "mmrdst_calc_surface_anthropogenic_sources_s13"
    target = grib2io.Grib2Message(gdtn=0, pdtn=76, drtn=0)
    target.section1[:4] = [7, 0, 37, 1]
    target.shortName = first.canonicalName
    assert target.canonicalName == first.canonicalName
    ncep = first.copy()
    ncep.section1[2] = 2
    assert ncep.canonicalName == first.canonicalName


def test_human_name_restores_aerosol_size_and_source_sink_combination():
    import grib2io

    source = grib2io.Grib2Message(gdtn=0, pdtn=80, drtn=0)
    source.section1[:4] = [7, 0, 2, 1]
    source.parameterCategory = 13
    source.parameterNumber = 193
    source.typeOfAerosol = 62001
    source.sourceSinkIndicator = 12
    source.typeOfIntervalForAerosolSize = 7
    source.scaleFactorOfFirstSize = source.scaleFactorOfSecondSize = 8
    source.scaledValueOfFirstSize = 3
    source.scaledValueOfSecondSize = 55

    restored = grib2io.Grib2Message(gdtn=0, pdtn=80, drtn=0)
    restored.section1[:4] = [7, 0, 2, 1]
    restored.shortName = source.canonicalName
    assert source.canonicalName.endswith("_elevated_anthropogenic_sources")
    assert restored.canonicalName == source.canonicalName


def test_unknown_local_parameter_does_not_put_numeric_code_in_human_name():
    import grib2io

    message = grib2io.Grib2Message(gdtn=0, pdtn=40, drtn=0)
    message.section1[:4] = [98, 0, 37, 1]
    message.parameterCategory = 20
    message.parameterNumber = 193
    message.constituentType = 62400
    assert message.parameterDefinition.status == "unknown-local"
    assert message.canonicalName == "unmapped_dst_calc"
    assert "193" not in message.canonicalName


def test_aerosol_scaled_values_have_human_names_when_physically_equivalent():
    import grib2io

    first = grib2io.Grib2Message(gdtn=0, pdtn=44, drtn=0)
    first.section1[:4] = [7, 0, 2, 1]
    first.parameterCategory = 13
    first.parameterNumber = 193
    first.typeOfAerosol = 62001
    first.typeOfIntervalForAerosolSize = 7
    first.scaleFactorOfFirstSize, first.scaledValueOfFirstSize = 8, 3
    first.scaleFactorOfSecondSize, first.scaledValueOfSecondSize = 8, 55
    second = first.copy()
    second.scaleFactorOfFirstSize, second.scaledValueOfFirstSize = 9, 30
    second.scaleFactorOfSecondSize, second.scaledValueOfSecondSize = 9, 550
    assert first.canonicalName == second.canonicalName


def test_size_interval_concepts_are_named_and_human_names_restore_them():
    import grib2io

    below = grib2io.Grib2Message(gdtn=0, pdtn=44, drtn=0)
    below.section1[:4] = [7, 0, 2, 1]
    below.parameterCategory = 13
    below.parameterNumber = 193
    below.typeOfAerosol = 62001
    below.typeOfIntervalForAerosolSize = 0
    below.scaleFactorOfFirstSize, below.scaledValueOfFirstSize = 8, 3
    above = below.copy()
    above.typeOfIntervalForAerosolSize = 3
    assert below.canonicalName.endswith("_below_first_0p03um")
    assert above.canonicalName.endswith("_above_first_0p03um")
    assert below.canonicalName != above.canonicalName
    restored = grib2io.Grib2Message(gdtn=0, pdtn=44, drtn=0)
    restored.section1[:4] = [7, 0, 2, 1]
    restored.shortName = below.canonicalName
    assert restored.canonicalName == below.canonicalName


def test_aerosol_wavelength_names_are_readable_distinct_and_scale_invariant():
    import grib2io

    first = grib2io.Grib2Message(gdtn=0, pdtn=48, drtn=0)
    first.section1[:4] = [7, 0, 2, 1]
    first.parameterCategory = 20
    first.parameterNumber = 111
    first.typeOfAerosol = 62001
    first.typeOfIntervalForAerosolWavelength = 7
    first.scaleFactorOfFirstWavelength, first.scaledValueOfFirstWavelength = 9, 440
    first.scaleFactorOfSecondWavelength, first.scaledValueOfSecondWavelength = 9, 870
    equivalent = first.copy()
    equivalent.scaleFactorOfFirstWavelength, equivalent.scaledValueOfFirstWavelength = 8, 44
    equivalent.scaleFactorOfSecondWavelength, equivalent.scaledValueOfSecondWavelength = 8, 87
    distinct = first.copy()
    distinct.scaledValueOfFirstWavelength = 500
    distinct.scaledValueOfSecondWavelength = 900

    assert first.canonicalName == "angstromDU_440nm_870nm"
    assert equivalent.canonicalName == first.canonicalName
    assert distinct.canonicalName.endswith("_500nm_900nm")
    assert distinct.canonicalName != first.canonicalName


def test_aerosol_names_preserve_exact_bounds_and_one_sided_bounds():
    import grib2io

    source = grib2io.Grib2Message(gdtn=0, pdtn=44, drtn=0)
    source.section1[:4] = [7, 0, 2, 1]
    source.parameterCategory = 13
    source.parameterNumber = 193
    source.typeOfAerosol = 62001
    source.typeOfIntervalForAerosolSize = 7
    source.scaleFactorOfFirstSize = source.scaleFactorOfSecondSize = 9
    source.scaledValueOfFirstSize, source.scaledValueOfSecondSize = 31, 34
    name = source.canonicalName
    assert name.endswith("_0p031um_0p034um")
    restored = grib2io.Grib2Message(gdtn=0, pdtn=44, drtn=0)
    restored.section1[:4] = [7, 0, 2, 1]
    restored.shortName = name
    assert restored.canonicalName == name

    source.typeOfIntervalForAerosolSize = 0
    source.scaleFactorOfFirstSize, source.scaledValueOfFirstSize = 8, 3
    source.scaleFactorOfSecondSize, source.scaledValueOfSecondSize = -127, -2147483647
    name = source.canonicalName
    assert name.endswith("_below_first_0p03um")
    restored = grib2io.Grib2Message(gdtn=0, pdtn=44, drtn=0)
    restored.section1[:4] = [7, 0, 2, 1]
    restored.shortName = name
    assert restored.canonicalName == name


def test_aerosol_size_and_wavelength_qualifiers_are_both_named_and_reversible():
    import grib2io

    source = grib2io.Grib2Message(gdtn=0, pdtn=48, drtn=0)
    source.section1[:4] = [7, 0, 37, 1]
    source.parameterCategory = 20
    source.parameterNumber = 111
    source.typeOfAerosol = 62001
    source.typeOfIntervalForAerosolSize = 7
    source.scaleFactorOfFirstSize = source.scaleFactorOfSecondSize = 8
    source.scaledValueOfFirstSize, source.scaledValueOfSecondSize = 3, 55
    source.typeOfIntervalForAerosolWavelength = 7
    source.scaleFactorOfFirstWavelength = source.scaleFactorOfSecondWavelength = 9
    source.scaledValueOfFirstWavelength, source.scaledValueOfSecondWavelength = 440, 870
    name = source.canonicalName
    assert name.endswith("_0p03um_0p55um_440nm_870nm")
    restored = grib2io.Grib2Message(gdtn=0, pdtn=48, drtn=0)
    restored.section1[:4] = [7, 0, 37, 1]
    restored.shortName = name
    assert restored.canonicalName == name


def test_optical_wavelength_canonical_name_restores_range_interval():
    import grib2io

    source = grib2io.Grib2Message(gdtn=0, pdtn=48, drtn=0)
    source.section1[:4] = [7, 0, 37, 1]
    source.parameterCategory = 20
    source.parameterNumber = 111
    source.typeOfAerosol = 62000
    source.typeOfIntervalForAerosolWavelength = 7
    source.scaleFactorOfFirstWavelength = source.scaleFactorOfSecondWavelength = 9
    source.scaledValueOfFirstWavelength, source.scaledValueOfSecondWavelength = 440, 870

    restored = grib2io.Grib2Message(gdtn=0, pdtn=48, drtn=0)
    restored.section1[:4] = [7, 0, 37, 1]
    restored.shortName = source.canonicalName
    assert source.canonicalName == "angstromTotal_440nm_870nm"
    assert restored.typeOfIntervalForAerosolWavelength == 7
    assert restored.canonicalName == source.canonicalName


def test_optical_one_sided_wavelength_name_restores_second_bound():
    import grib2io

    source = grib2io.Grib2Message(gdtn=0, pdtn=48, drtn=0)
    source.section1[:4] = [7, 0, 37, 1]
    source.parameterCategory = 20
    source.parameterNumber = 111
    source.typeOfAerosol = 62000
    source.typeOfIntervalForAerosolWavelength = 1
    source.scaleFactorOfSecondWavelength = 9
    source.scaledValueOfSecondWavelength = 870

    restored = grib2io.Grib2Message(gdtn=0, pdtn=48, drtn=0)
    restored.section1[:4] = [7, 0, 37, 1]
    restored.shortName = source.canonicalName
    assert source.canonicalName == "angstromTotal_above_second_870nm"
    assert restored.typeOfIntervalForAerosolWavelength == 1
    assert restored.canonicalName == source.canonicalName


def test_gefs_parameter_193_aliases_and_canonical_names_are_distinct():
    from pathlib import Path
    import grib2io

    path = Path(__file__).parent / "input_data" / "gefs.chem.t00z.a2d_0p25.f000.grib2_subset"
    with grib2io.open(path, use_index=False, save_index=False) as source:
        messages = [message for message in source if message.parameterCategory == 13 and message.parameterNumber == 193]
        assert len(messages) == 3
        assert len({message.canonicalName for message in messages}) == 3
        for message in messages:
            assert message in source[message.canonicalName]
            assert message in source.select(shortName=message.shortName)


def test_positive_maximum_scale_and_value_are_not_missing():
    import grib2io
    from grib2io.chemistry_identity import identity_from_message

    message = grib2io.Grib2Message(gdtn=0, pdtn=44, drtn=0)
    message.scaleFactorOfFirstSize = 127
    message.scaledValueOfFirstSize = 2147483647
    assert identity_from_message(message).as_mapping()["FirstSize"] == ["decimal", 2147483647, 127]


def test_short_name_distinguishes_statistical_operations():
    from pathlib import Path
    import grib2io

    path = Path(__file__).parent / "input_data" / "naqfc-20240514-pm25.grib2"
    with grib2io.open(path, use_index=False, save_index=False) as source:
        first = source[0]
        second = first.copy()
        second.statisticalProcess = 1
        second._msgnum = 1
        source._msgs = [first, second]
        assert first.shortName == first.canonicalName
        assert second.shortName == second.canonicalName
        assert first.shortName != second.shortName
        assert source.select(shortName=first.shortName) == [first]
        assert source.select(shortName=second.shortName) == [second]


@pytest.mark.parametrize("field", ["typeOfFirstFixedSurface", "typeOfSecondFixedSurface"])
def test_local_surface_types_are_scoped_to_producer(field):
    import grib2io
    from grib2io.chemistry_identity import identity_from_message

    first = grib2io.Grib2Message(gdtn=0, pdtn=40, drtn=0)
    first.section1[:4] = [7, 0, 37, 1]
    setattr(first, field, 200)
    second = first.copy()
    second.section1[0] = 98
    assert identity_from_message(first) != identity_from_message(second)


def test_generated_constituent_source_combinations_have_no_collisions():
    import grib2io
    from grib2io.chemistry_identity import identity_from_message

    constituents = [int(entry.code) for entry in grib2io.tables.iter_code_table("4.230", master_version=37) if entry.code.isdecimal()]
    sources = [int(entry.code) for entry in grib2io.tables.iter_code_table("4.238", master_version=37) if entry.code.isdecimal()]
    message = grib2io.Grib2Message(gdtn=0, pdtn=76, drtn=0)
    message.section1[:4] = [7, 0, 37, 1]
    message.parameterCategory = 20
    message.parameterNumber = 2
    names = set()
    for constituent in constituents:
        message.constituentType = constituent
        for source in sources:
            message.sourceSinkIndicator = source
            identity = identity_from_message(message)
            name = identity.short_name
            assert name not in names
            names.add(name)
            assert VariableIdentity.from_short_name(name) == identity
    assert len(names) == len(constituents) * len(sources)


def test_producer_overlay_does_not_change_canonical_identity():
    import grib2io

    message = grib2io.Grib2Message(gdtn=0, pdtn=76, drtn=0)
    message.section1[:4] = [98, 0, 37, 1]
    message.parameterCategory = 20
    message.parameterNumber = 193
    message.sourceSinkIndicator = 193
    before = message.canonicalName
    parameters = grib2io.tables.ParameterRegistry()
    parameters.register(
        0,
        20,
        193,
        center=98,
        local_version=1,
        description="Local emissions",
        units="kg m-2 s-1",
        abbreviation="LOCAL",
        provenance="producer table v1",
    )
    codes = grib2io.tables.CodeTableRegistry()
    codes.register("4.238", 193, center=98, local_version=1, description="Local source", provenance="producer table v1")
    assert message.resolve_parameter(parameters).status == "defined"
    assert message.resolve_code("4.238", 193, codes).status == "defined"
    assert message.canonicalName == before


def test_distribution_parameter_missing_is_not_a_decimal_value():
    import grib2io
    from grib2io.chemistry_identity import identity_from_message

    message = grib2io.Grib2Message(gdtn=0, pdtn=58, drtn=0)
    message.distributionParameters = [(-127, 5), (1, -2147483647)]
    parameters = identity_from_message(message).as_mapping()["distributionParameters"]
    assert parameters == [["raw-missing", -127, 5], ["raw-missing", 1, -2147483647]]


def test_canonical_name_can_initialize_compatible_template():
    import grib2io

    source = grib2io.Grib2Message(gdtn=0, pdtn=44, drtn=0)
    source.section1[:4] = [7, 0, 2, 1]
    source.parameterCategory = 13
    source.parameterNumber = 193
    source.typeOfAerosol = 62001
    source.typeOfIntervalForAerosolSize = 7
    source.scaleFactorOfFirstSize = source.scaleFactorOfSecondSize = 8
    source.scaledValueOfFirstSize = 3
    source.scaledValueOfSecondSize = 55
    source.typeOfFirstFixedSurface = 1
    source.typeOfSecondFixedSurface = 255
    target = grib2io.Grib2Message(gdtn=0, pdtn=44, drtn=0)
    target.section1[:4] = [7, 0, 2, 1]
    target.shortName = source.canonicalName
    assert target.canonicalName == source.canonicalName


def test_canonical_name_rejects_incompatible_template_without_mutation():
    import grib2io
    import numpy as np

    source = grib2io.Grib2Message(gdtn=0, pdtn=44, drtn=0)
    target = grib2io.Grib2Message(gdtn=0, pdtn=40, drtn=0)
    before = target.section4.copy()
    with pytest.raises(ValueError, match="template"):
        target.shortName = source.variableIdentity.short_name
    np.testing.assert_array_equal(target.section4, before)


def test_canonical_initialization_rejects_invalid_raw_code_transactionally():
    import grib2io
    import numpy as np

    message = grib2io.Grib2Message(gdtn=0, pdtn=44, drtn=0)
    fields = message.variableIdentity.as_mapping()
    fields["typeOfAerosol"] = 65536
    before = message.section4.copy()
    with pytest.raises(ValueError, match="typeOfAerosol"):
        message.shortName = VariableIdentity.from_mapping(fields).short_name
    np.testing.assert_array_equal(message.section4, before)


@pytest.mark.parametrize("pdtn", [40, 41, 42, 43, 44, 45, 46, 47, 48, 49, 58, 67, 76, 77, 78, 79, 80, 81, 82, 83, 84, 85])
def test_canonical_name_initializes_each_supported_template(pdtn):
    import grib2io

    source = grib2io.Grib2Message(gdtn=0, pdtn=pdtn, drtn=0)
    source.section1[:4] = [7, 0, 37, 1]
    source.parameterCategory = 20
    source.parameterNumber = 2
    if "numberOfTimeRanges" in source.__dataclass_fields__:
        source.numberOfTimeRanges = 1
    if "constituentType" in source.__dataclass_fields__:
        source.constituentType = 3
    if "typeOfAerosol" in source.__dataclass_fields__:
        source.typeOfAerosol = 62000
    if "sourceSinkIndicator" in source.__dataclass_fields__:
        source.sourceSinkIndicator = 12
    if "distributionParameters" in source.__dataclass_fields__:
        source.distributionParameters = [(2, 125)]
    target = grib2io.Grib2Message(gdtn=0, pdtn=pdtn, drtn=0)
    target.shortName = source.variableIdentity.short_name
    assert target.canonicalName == source.canonicalName


def test_canonical_initialization_recreates_ordered_statistical_operations():
    import grib2io
    import numpy as np

    source = grib2io.Grib2Message(gdtn=0, pdtn=42, drtn=0)
    source.numberOfTimeRanges = 2
    source.section4 = np.concatenate((source.section4, np.array([1, 2, 1, 6, 1, 3])))
    target = grib2io.Grib2Message(gdtn=0, pdtn=42, drtn=0)
    target.shortName = source.variableIdentity.short_name
    assert target.numberOfTimeRanges == 2
    assert target.canonicalName == source.canonicalName


@pytest.mark.parametrize("pdtn", [40, 44, 48, 58, 67, 76, 80, 84])
def test_typical_canonical_names_fit_common_netcdf_name_limit(pdtn):
    import grib2io

    message = grib2io.Grib2Message(gdtn=0, pdtn=pdtn, drtn=0)
    if "numberOfTimeRanges" in message.__dataclass_fields__:
        message.numberOfTimeRanges = 1
    if "distributionParameters" in message.__dataclass_fields__:
        message.distributionParameters = [(2, 125), (3, 250)]
    assert len(message.canonicalName) <= 255
    assert VariableIdentity.from_short_name(message.variableIdentity.short_name) == message.variableIdentity


def test_unknown_display_name_reports_missing_definition():
    import grib2io

    message = grib2io.Grib2Message(gdtn=0, pdtn=76, drtn=0)
    with pytest.raises(ValueError, match="shortName.*unknown"):
        message.shortName = "definitely_unknown_chemistry_name"


def test_local_display_name_requires_matching_producer_context():
    import grib2io

    message = grib2io.Grib2Message(gdtn=0, pdtn=0, drtn=0)
    before = message.section4.copy()
    with pytest.raises(ValueError, match="producer.*context"):
        message.shortName = "PMTF"
    assert (message.section4 == before).all()
    message.section1[:4] = [7, 0, 2, 1]
    message.shortName = "PMTF"
    assert message.parameterCategory == 13 and message.parameterNumber == 193


def test_file_inventory_uses_the_single_public_name_path():
    from pathlib import Path
    import grib2io

    path = Path(__file__).parent / "input_data" / "naqfc-20240514-pm25.grib2"
    with grib2io.open(path, use_index=True, save_index=False) as source:
        first = source[0]
        second = first.copy()
        second.statisticalProcess = 1
        second._msgnum = 1
        source._msgs = [first, second]
        assert set(source.variables) == {first.shortName, second.shortName}


def test_chemical_template_takes_precedence_over_generic_aerosol_parameter():
    import grib2io

    first = grib2io.Grib2Message(gdtn=0, pdtn=40, drtn=0)
    first.parameterCategory = 20
    first.parameterNumber = 2
    first.constituentType = 3
    second = first.copy()
    second.constituentType = 4
    assert first.shortName == first.canonicalName == "mmrCO2"
    assert second.shortName == second.canonicalName == "mmrCO"
    assert first.shortName != second.shortName


def test_generating_process_type_distinguishes_variable_identity():
    import grib2io

    analysis = grib2io.Grib2Message(gdtn=0, pdtn=40, drtn=0)
    analysis.parameterCategory = 20
    analysis.parameterNumber = 2
    analysis.constituentType = 3
    analysis.typeOfGeneratingProcess = 0
    forecast = analysis.copy()
    forecast.typeOfGeneratingProcess = 2
    assert analysis.canonicalName == forecast.canonicalName
    assert analysis.variableIdentity != forecast.variableIdentity


def test_generated_aerosol_interval_combinations_have_no_collisions():
    import grib2io

    aerosols = [int(entry.code) for entry in grib2io.tables.iter_code_table("4.233", master_version=37) if entry.code.isdecimal()]
    intervals = [int(entry.code) for entry in grib2io.tables.iter_code_table("4.91", master_version=37) if entry.code.isdecimal()]
    message = grib2io.Grib2Message(gdtn=0, pdtn=44, drtn=0)
    message.section1[:4] = [7, 0, 37, 1]
    message.parameterCategory = 13
    message.parameterNumber = 193
    names = set()
    for aerosol in aerosols:
        message.typeOfAerosol = aerosol
        for interval in intervals:
            message.typeOfIntervalForAerosolSize = interval
            identity = message.variableIdentity
            name = identity.short_name
            assert name not in names
            names.add(name)
            assert VariableIdentity.from_short_name(name) == identity
    assert len(names) == len(aerosols) * len(intervals)


def test_identity_retains_unverified_cross_version_namespace():
    import grib2io

    message = grib2io.Grib2Message(gdtn=0, pdtn=40, drtn=0)
    message.parameterCategory = 20
    message.parameterNumber = 2
    message.constituentType = 3
    message.section1[2] = 22
    historical = message.canonicalName
    historical_identity = message.variableIdentity
    message.section1[2] = 37
    current = message.canonicalName
    current_identity = message.variableIdentity
    assert historical == "mmrCO2"
    assert current == "mmrCO2"
    assert historical_identity != current_identity
    assert VariableIdentity.from_short_name(historical_identity.short_name).as_mapping()["parameter_context"] == [22]
    assert VariableIdentity.from_short_name(current_identity.short_name).as_mapping()["parameter_context"] == [37]


def test_spatial_statistical_qualifiers_distinguish_chemistry_fields():
    import grib2io

    first = grib2io.Grib2Message(gdtn=0, pdtn=15, drtn=0)
    first.parameterCategory = 20
    first.parameterNumber = 2
    first.statisticalProcess = 0
    first.typeOfStatisticalProcessing = 0
    first.numberOfDataPointsForSpatialProcessing = 4
    second = first.copy()
    second.typeOfStatisticalProcessing = 1
    assert first.canonicalName != second.canonicalName
    second = first.copy()
    second.numberOfDataPointsForSpatialProcessing = 5
    assert first.canonicalName != second.canonicalName
    target = grib2io.Grib2Message(gdtn=0, pdtn=15, drtn=0)
    target.shortName = first.variableIdentity.short_name
    assert target.canonicalName == first.canonicalName


def test_uninterpreted_template_fields_remain_distinct_and_unresolved():
    import grib2io

    first = grib2io.Grib2Message(gdtn=0, pdtn=32, drtn=0)
    first.parameterCategory = 20
    first.parameterNumber = 2
    second = first.copy()
    second.section4[-1] = 5
    assert first.canonicalName == second.canonicalName
    assert first.variableIdentity.as_mapping()["identity_status"] == "unresolved"
    with pytest.raises(ValueError, match="unresolved"):
        second.shortName = first.variableIdentity.short_name


def test_unknown_human_name_collision_is_reported_in_variable_inventory():
    from pathlib import Path
    import grib2io

    path = Path(__file__).parent / "input_data" / "naqfc-20240514-pm25.grib2"
    with grib2io.open(path, use_index=False, save_index=False) as source:
        first = grib2io.Grib2Message(gdtn=0, pdtn=32, drtn=0)
        first.parameterCategory = 20
        first.parameterNumber = 2
        second = first.copy()
        second.section4[-1] = 5
        source._msgs = [first, second]
        with pytest.raises(ValueError, match="Ambiguous shortName"):
            _ = source.variables
