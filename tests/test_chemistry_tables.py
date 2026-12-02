"""Regression checks for numerical GRIB code-table ranges."""

from grib2io import tables
import pytest


def test_source_sink_reserved_range_uses_numeric_order():
    assert tables.get_value_from_table(99, "4.238") == "Reserved"


def test_chemical_local_range_uses_numeric_order():
    assert tables.get_value_from_table(65000, "4.230") == tables.get_value_from_table(65000, "4.230", expand=True)


def test_specific_code_takes_precedence_over_range():
    assert tables.get_value_from_table(13, "4.238") == tables.get_table("4.238")["13"]


def test_expand_preserves_exact_entries_when_ranges_overlap(monkeypatch):
    monkeypatch.setattr(tables, "table_test_overlap", {"1": "defined", "0-3": "reserved"}, raising=False)
    assert tables.get_table("test_overlap", expand=True)["1"] == "defined"
    assert tables.get_value_from_table(1, "test_overlap") == "defined"
    assert tables.get_value_from_table(1, "test_overlap", expand=True) == "defined"


def test_parameter_193_uses_category_and_local_context():
    ozone = tables.resolve_parameter(0, 14, 193, center=7, subcenter=0, master_version=2, local_version=1)
    pm25 = tables.resolve_parameter(0, 13, 193, center=7, subcenter=0, master_version=2, local_version=1)
    assert ozone.status == "defined"
    assert ozone.abbreviation == "O3"
    assert pm25.status == "defined"
    assert pm25.abbreviation == "PMTF"
    assert ozone.provenance
    assert pm25.provenance


def test_unknown_producer_does_not_inherit_ncep_local_definition():
    result = tables.resolve_parameter(0, 13, 193, center=98, local_version=1)
    assert result.status == "unknown-local"
    assert result.code == 193
    assert result.abbreviation is None


def test_unknown_chemical_local_parameter_retains_numeric_identity():
    result = tables.resolve_parameter(0, 20, 193, center=7, local_version=1)
    assert result.status == "unknown-local"
    assert result.code == 193


def test_standard_and_reserved_parameter_statuses():
    value = tables.resolve_parameter(0, 20, 2, center=7, local_version=1)
    reserved = tables.resolve_parameter(0, 13, 20, center=7, local_version=1)
    missing = tables.resolve_parameter(0, 13, 255, center=7, local_version=1)
    assert value.status == "defined"
    assert value.abbreviation == "MASSMR"
    assert reserved.status == "reserved"
    assert missing.status == "missing"


def test_local_definitions_are_registered_without_changing_global_tables():
    registry = tables.ParameterRegistry()
    registry.register(
        0, 13, 193, center=98, local_version=2, description="Producer PM", units="kg m-3", abbreviation="XPM", provenance="producer table 2"
    )
    result = tables.resolve_parameter(0, 13, 193, center=98, local_version=2, registry=registry)
    assert (result.status, result.abbreviation, result.provenance) == ("defined", "XPM", "producer table 2")
    assert tables.resolve_parameter(0, 13, 193, center=98, local_version=1, registry=registry).status == "unknown-local"
    assert tables.get_varinfo_from_table(0, 13, 193)[2] == "PMTF"


def test_conflicting_overlay_definition_is_rejected():
    import pytest

    registry = tables.ParameterRegistry()
    entry = dict(center=98, local_version=2, description="One", units="1", abbreviation="ONE", provenance="a")
    registry.register(0, 13, 193, **entry)
    with pytest.raises(ValueError, match="already registered"):
        registry.register(0, 13, 193, **{**entry, "description": "Two"})


def test_builtin_local_definition_requires_full_verified_context():
    result = tables.resolve_parameter(0, 13, 193, center=7, local_version=1)
    assert result.status == "unknown-local"
    assert result.abbreviation is None


def test_local_category_requires_producer_context():
    unknown = tables.resolve_parameter(0, 192, 2, center=98, subcenter=0, master_version=2, local_version=1)
    assert unknown.status == "unknown-local"
    registry = tables.ParameterRegistry()
    registry.register(0, 192, 2, center=98, local_version=1, description="Local covariance", units="1", abbreviation="LC", provenance="local table")
    resolved = tables.resolve_parameter(0, 192, 2, center=98, local_version=1, registry=registry)
    assert resolved.abbreviation == "LC"


def test_explicit_unverified_master_version_is_not_reported_as_verified():
    result = tables.resolve_parameter(0, 20, 2, master_version=2)
    assert result.status == "version-unverified"
    assert result.code == 2


def test_matching_overlay_with_equal_specificity_is_ambiguous():
    import pytest

    registry = tables.ParameterRegistry()
    definition = dict(description="Value", units="1", abbreviation="V", provenance="local")
    registry.register(0, 13, 193, center=98, local_version=1, subcenter=5, **definition)
    registry.register(0, 13, 193, center=98, local_version=1, master_version=2, **definition)
    with pytest.raises(ValueError, match="Ambiguous"):
        tables.resolve_parameter(0, 13, 193, center=98, subcenter=5, master_version=2, local_version=1, registry=registry)


def test_context_overlay_specificity_and_isolation():
    registry = tables.ParameterRegistry()
    common = dict(center=98, local_version=1, units="1", provenance="producer")
    registry.register(0, 13, 193, description="Global", abbreviation="GLOBAL", **common)
    registry.register(0, 13, 193, subcenter=4, master_version=2, description="Specific", abbreviation="SPEC", **common)
    assert tables.resolve_parameter(0, 13, 193, center=98, subcenter=4, master_version=2, local_version=1, registry=registry).abbreviation == "SPEC"
    assert tables.resolve_parameter(0, 13, 193, center=98, subcenter=5, master_version=2, local_version=1, registry=registry).abbreviation == "GLOBAL"
    assert (
        tables.resolve_parameter(0, 13, 193, center=99, subcenter=4, master_version=2, local_version=1, registry=registry).status == "unknown-local"
    )


def test_overlay_rejects_missing_provenance_and_standard_overrides():
    import pytest

    registry = tables.ParameterRegistry()
    with pytest.raises(ValueError, match="provenance"):
        registry.register(0, 13, 193, center=98, local_version=1, description="Value", units="1", abbreviation="V", provenance="")
    with pytest.raises(ValueError, match="local-use"):
        registry.register(0, 20, 2, center=98, local_version=1, description="Value", units="1", abbreviation="V", provenance="local")


def test_reserved_range_does_not_claim_unverified_historical_version():
    result = tables.resolve_parameter(0, 13, 20, master_version=2)
    assert result.status == "version-unverified"
    assert result.description == "Reserved"


def test_parameter_resolver_rejects_fractional_and_invalid_context():
    import pytest

    with pytest.raises(ValueError):
        tables.resolve_parameter(0, 20, 2.5)
    with pytest.raises(ValueError):
        tables.resolve_parameter(0, 20, 2, center=65536)
    with pytest.raises(ValueError):
        tables.resolve_parameter(0, 20, 2, master_version=-1)


def test_discover_parameter_table_includes_exact_and_reserved_ranges():
    entries = list(tables.iter_parameter_table(0, 13))
    by_code = {item.code: item for item in entries}
    assert by_code["193"].abbreviation == "PMTF"
    assert by_code["192-254"].status == "local-use"
    assert by_code["1-191"].status == "reserved"
    assert all(item.provenance for item in entries)


def test_parameter_table_discovery_handles_unknown_category():
    assert list(tables.iter_parameter_table(0, 250)) == []


def test_resolved_parameter_reports_query_context():
    result = tables.resolve_parameter(0, 13, 193, center=7, subcenter=0, master_version=2, local_version=1)
    assert (result.center, result.subcenter, result.master_version, result.local_version) == (7, 0, 2, 1)


def test_code_table_discovery_exposes_constituents_and_ranges():
    entries = list(tables.iter_code_table("4.230"))
    by_code = {entry.code: entry for entry in entries}
    assert "0" in by_code
    assert by_code["0"].status == "defined"
    assert any(entry.status == "reserved" for entry in entries)
    assert all(entry.provenance for entry in entries)


def test_code_table_discovery_unknown_table_is_empty():
    assert list(tables.iter_code_table("4.99999")) == []


def test_discovered_code_definitions_cannot_mutate_bundled_tables():
    entry = next(item for item in tables.iter_code_table("4.230") if item.code == "0")
    assert isinstance(entry.definition, tuple)
    assert tables.get_table("4.230")["0"][0] == entry.definition[0]


def test_master_version_37_uses_pinned_wmo_definition():
    result = tables.resolve_parameter(0, 20, 2, master_version=37)
    assert result.status == "defined"
    assert result.description == "Mass mixing ratio (mass fraction in air)"
    assert result.units == "kg/kg"
    assert result.abbreviation == "MASSMR"
    assert "WMO v37" in result.provenance


def test_master_version_37_resolves_wmo_reserved_range():
    result = tables.resolve_parameter(0, 13, 20, master_version=37)
    assert result.status == "reserved"
    assert "WMO v37" in result.provenance


def test_pinned_wmo_snapshot_regenerates_without_network():
    import subprocess
    import sys
    from pathlib import Path

    root = Path(__file__).parents[1]
    subprocess.run([sys.executable, str(root / "make_grib2_tables" / "generate_wmo_v37.py"), "--check"], cwd=root, check=True)


def test_snapshot_check_detects_outdated_generated_file(tmp_path):
    import shutil
    import subprocess
    import sys
    from pathlib import Path

    root = Path(__file__).parents[1]
    generator = tmp_path / "make_grib2_tables" / "generate_wmo_v37.py"
    generator.parent.mkdir()
    shutil.copyfile(root / "make_grib2_tables" / generator.name, generator)
    shutil.copytree(root / "make_grib2_tables" / "reference" / "wmo-v37", generator.parent / "reference" / "wmo-v37")
    output = tmp_path / "src" / "grib2io" / "tables" / "_wmo_v37.py"
    output.parent.mkdir(parents=True)
    output.write_text("stale\n")
    result = subprocess.run([sys.executable, str(generator), "--check"], capture_output=True, text=True)
    assert result.returncode != 0
    assert output.read_text() == "stale\n"


def test_discover_pinned_versioned_wmo_entries():
    entries = {entry.code: entry for entry in tables.iter_parameter_table(0, 20, master_version=37)}
    assert entries["2"].description == "Mass mixing ratio (mass fraction in air)"
    assert entries["2"].units == "kg/kg"
    assert entries["2"].abbreviation == "MASSMR"
    assert "WMO v37" in entries["2"].provenance
    assert entries["85-99"].status == "reserved"


def test_discovery_rejects_unavailable_historical_snapshot():
    import pytest

    with pytest.raises(ValueError, match="version"):
        list(tables.iter_parameter_table(0, 20, master_version=2))


def test_historical_master_version_does_not_inherit_new_parameter():
    old = tables.resolve_parameter(0, 20, 84, master_version=22)
    new = tables.resolve_parameter(0, 20, 84, master_version=37)
    assert old.status == "reserved"
    assert "WMO v22" in old.provenance
    assert new.status == "defined"
    assert "WMO v37" in new.provenance


def test_discover_historical_snapshot_without_network():
    entries = {entry.code: entry for entry in tables.iter_parameter_table(0, 20, master_version=22)}
    assert entries["64-99"].status == "reserved"
    assert "84" not in entries
    assert "WMO v22" in entries["64-99"].provenance


def test_pinned_historical_snapshots_regenerate_without_network():
    import subprocess
    import sys
    from pathlib import Path

    root = Path(__file__).parents[1]
    subprocess.run([sys.executable, str(root / "make_grib2_tables" / "generate_wmo_historical.py"), "--check"], cwd=root, check=True)


def test_every_pinned_historical_table_entry_is_discoverable():
    from grib2io.tables._wmo_historical import PARAMETERS

    for version, categories in PARAMETERS.items():
        for category, snapshot in categories.items():
            entries = {entry.code: entry for entry in tables.iter_parameter_table(0, category, master_version=version)}
            assert set(entries) == set(snapshot)
            for code, (description, units) in snapshot.items():
                assert entries[code].description == description
                assert entries[code].units == units
                assert f"WMO v{version}" in entries[code].provenance


def test_distribution_function_code_table_is_accessible():
    assert "Delta functions" in tables.get_value_from_table(1, "4.240")
    assert tables.get_value_from_table(100, "4.240") == "Reserved"
    assert tables.get_value_from_table(65535, "4.240") == "Missing value"
    assert "4.240" in tables.get_table_names()


def test_metadata_comparison_handles_unknown_and_string_definitions():
    from grib2io.templates import Grib2Metadata

    unknown = Grib2Metadata(70000, table="4.230")
    assert unknown != 1
    assert unknown != "unknown"
    assert Grib2Metadata(13, table="4.238") == "Surface anthropogenic sources"
    assert Grib2Metadata(0, table="4.230") == "Ozone"


def test_constituent_code_uses_wmo_c14_versioned_snapshot():
    ozone = tables.resolve_code("4.230", 0, master_version=37)
    total = tables.resolve_code("4.233", 62000, master_version=37)
    assert (ozone.status, ozone.description, ozone.formula) == ("defined", "Ozone", "O3")
    assert (total.status, total.description) == ("defined", "Total aerosol")
    assert "8d5866c2" in ozone.provenance


def test_code_table_local_ranges_require_context_specific_registry():
    assert tables.resolve_code("4.230", 65000, master_version=37, center=98, local_version=1).status == "unknown-local"
    assert tables.resolve_code("4.238", 193, master_version=37, center=98, local_version=1).status == "unknown-local"
    registry = tables.CodeTableRegistry()
    registry.register("4.238", 193, center=98, local_version=1, description="Producer source", provenance="local source table")
    result = tables.resolve_code("4.238", 193, master_version=37, center=98, local_version=1, registry=registry)
    assert (result.status, result.description, result.provenance) == ("defined", "Producer source", "local source table")
    assert tables.resolve_code("4.238", 193, master_version=37, center=99, local_version=1, registry=registry).status == "unknown-local"


def test_versioned_code_table_discovery_uses_wmo():
    entries = {entry.code: entry for entry in tables.iter_code_table("4.230", master_version=37)}
    assert entries["0"].definition == ("Ozone", "O3")
    assert entries["63000-65534"].status == "local-use"
    assert "8d5866c2" in entries["0"].provenance


def test_missing_and_unverified_historical_constituent_codes():
    assert tables.resolve_code("4.230", 65535, master_version=37).status == "missing"
    assert tables.resolve_code("4.230", 0, master_version=2).status == "version-unverified"


def test_code_lookup_distinguishes_unknown_table_and_unknown_version():
    assert tables.resolve_code("4.99999", 1, master_version=37).status == "unknown-table"
    assert tables.resolve_code("4.230", 1, master_version=2).status == "version-unverified"


def test_code_overlay_rejects_nonlocal_and_ambiguous_definitions():
    import pytest

    registry = tables.CodeTableRegistry()
    with pytest.raises(ValueError, match="local-use"):
        registry.register("4.230", 0, center=98, local_version=1, description="Not local", provenance="producer")
    registry.register("4.238", 193, center=98, local_version=1, subcenter=5, description="Subcenter", provenance="producer")
    registry.register("4.238", 193, center=98, local_version=1, master_version=37, description="Master", provenance="producer")
    with pytest.raises(ValueError, match="Ambiguous"):
        tables.resolve_code("4.238", 193, center=98, subcenter=5, master_version=37, local_version=1, registry=registry)


def test_code_table_checks_its_actual_encoded_width():
    import pytest

    with pytest.raises(ValueError, match="255"):
        tables.resolve_code("4.238", 256, master_version=37)
    with pytest.raises(ValueError, match="255"):
        tables.CodeTableRegistry().register("4.238", 256, center=98, local_version=1, description="Invalid", provenance="source")
    assert tables.resolve_code("4.230", 62000, master_version=37).status == "defined"


def test_template_discovery_exposes_applicable_selectors_and_native_status():
    from grib2io.tables import describe_chemistry_template

    aerosol = describe_chemistry_template(44)
    assert aerosol.selectors["typeOfAerosol"] == "4.233"
    assert aerosol.selectors["typeOfIntervalForAerosolSize"] == "4.91"
    assert "sourceSinkIndicator" not in aerosol.selectors
    assert aerosol.native_status in {"supported", "unverified-native"}
    unsupported = describe_chemistry_template(68)
    assert unsupported.native_status == "unsupported"
    assert unsupported.selectors["constituentType"] == "4.230"
    assert unsupported.selectors["typeOfDistributionFunction"] == "4.240"
    assert unsupported.reason


def test_template_discovery_reports_g2c_170_native_matrix(monkeypatch):
    from grib2io import g2clib
    from grib2io.tables import describe_chemistry_template

    monkeypatch.setattr(g2clib, "__version__", "1.7.0")
    for pdtn in (40, 41, 42, 43, 44, 45, 46, 47, 48):
        assert describe_chemistry_template(pdtn).native_status == "supported"
    for pdtn in (49, 50, 58, 67, 76, 77, 78, 79, 80, 81, 82, 83, 84, 85):
        capability = describe_chemistry_template(pdtn)
        assert capability.native_status == "unsupported"
        assert capability.reason and "1.7.0" in capability.reason


def test_unknown_local_constituent_without_ncep_definition_is_not_invented():
    from grib2io.tables import resolve_chemistry_name

    local = resolve_chemistry_name({"constituentType": 65507}, center=98, local_version=1)
    assert local.short_name is None
    assert local.status in {"unknown", "reserved", "version-unverified"}


def test_ncep_organic_matter_name_comes_from_ncep_table():
    from grib2io.tables import resolve_chemistry_name

    organic = resolve_chemistry_name({"typeOfAerosol": 62010}, center=7, master_version=37)
    assert organic.short_name == "aer_orgmat_dry"
    assert organic.name == "Particulate Organic Matter Dry"


def test_chemistry_name_uses_ncep_constituent_formula():
    from grib2io.tables import resolve_chemistry_name

    result = resolve_chemistry_name({"constituentType": 62400}, master_version=37)
    assert result.short_name == "dst_calc"
    assert result.name == "Calcite"
    assert result.status == "defined"
    assert result.source.startswith("WMO C-14")


def test_species_synonyms_are_keyed_by_ncep_formula_not_constituent_code(monkeypatch):
    from grib2io import tables
    from grib2io.tables.chemistry_names import ncep_chemical_short_name

    original_get_table = tables.get_table

    def synthetic_table(name, *args, **kwargs):
        if name == "4.230":
            return {"65000": ["Synthetic aromatic peroxide radical", "ArOO"]}
        return original_get_table(name, *args, **kwargs)

    monkeypatch.setattr(tables, "get_table", synthetic_table)
    assert ncep_chemical_short_name(65000) == "AROO2"


def test_aerosol_constituent_aliases_use_compact_species_tokens():
    from grib2io.tables.chemistry_names import ncep_chemical_short_name

    assert ncep_chemical_short_name(62032) == "SOAbio"
    assert ncep_chemical_short_name(62033) == "SOAanthro"


def test_chemistry_name_resolution_uses_ncep_provenance_without_external_ids():
    from grib2io.tables import resolve_chemistry_name

    result = resolve_chemistry_name({"constituentType": 10007}, center=7, master_version=37)
    assert result.short_name == "CH3CN"
    assert result.source.startswith("WMO C-14")
    assert not hasattr(result, "chem_id")


def test_chemistry_name_lookup_does_not_import_an_external_library():
    import subprocess
    import sys

    command = "import sys; import grib2io.tables.chemistry_names; assert not any('eccodes' in name.lower() for name in sys.modules)"
    completed = subprocess.run([sys.executable, "-c", command], capture_output=True, text=True)
    assert completed.returncode == 0, completed.stderr


def test_inventory_species_aliases_are_derived_from_formula_not_code():
    import importlib.util
    from pathlib import Path

    path = Path(__file__).parents[1] / "make_grib2_tables" / "generate_ncep_chemistry_inventory.py"
    spec = importlib.util.spec_from_file_location("chemistry_inventory_generator", path)
    generator = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(generator)

    assert generator.suggested_name(3, "e", ["Synthetic aromatic peroxide radical", "ArOO"], "chemical") == "emisAROO2"


def test_formula_aliases_preserve_charge_and_name_fallback():
    from grib2io.tables.chemistry_names import ncep_chemical_formula_token

    assert ncep_chemical_formula_token("HClO−", "hypochlorous radical") != ncep_chemical_formula_token("HClO", "hypochlorous acid")
    assert ncep_chemical_formula_token("", "Calcite") == "dst_calc"


def test_aerosol_product_tokens_are_disjoint_from_chemical_tokens():
    from grib2io.tables.chemistry_names import ncep_aerosol_product_token, ncep_chemical_product_token

    assert ncep_aerosol_product_token(62032) != ncep_chemical_product_token(62032)
    assert ncep_aerosol_product_token(62033) != ncep_chemical_product_token(62033)
    assert ncep_aerosol_product_token(10055) != ncep_chemical_product_token(10055)


def test_chemistry_name_resolves_ncep_aerosol_and_size_selectors():
    from grib2io.tables import resolve_chemistry_name

    result = resolve_chemistry_name(
        {
            "typeOfAerosol": 62001,
            "typeOfIntervalForAerosolSize": 7,
            "scaleFactorOfFirstSize": 8,
            "scaledValueOfFirstSize": 3,
            "scaleFactorOfSecondSize": 8,
            "scaledValueOfSecondSize": 55,
        },
        master_version=37,
    )
    assert result.short_name == "aer_dust_dry"
    assert result.name.lower() == "dust dry"


@pytest.mark.parametrize(
    ("code", "short_name", "name"),
    [
        (62000, "aer_total", "Total Aerosol"),
        (62001, "aer_dust_dry", "Dust Dry"),
        (62003, "aer_nh4_dry", "Ammonium Dry"),
        (62004, "aer_no3_dry", "Nitrate Dry"),
        (62006, "aer_sulfate_dry", "Sulfate Dry"),
        (62008, "aer_seasalt_dry", "Sea Salt Dry"),
        (62009, "aer_bc_dry", "Black Carbon Dry"),
        (62010, "aer_orgmat_dry", "Particulate Organic Matter Dry"),
        (62011, "aer_primary_orgmat_dry", "Primary Particulate Organic Matter Dry"),
        (62012, "aer_soa_dry", "Secondary Particulate Organic Matter Dry"),
    ],
)
def test_chemistry_name_resolves_ncep_aerosol_type(code, short_name, name):
    from grib2io.tables import resolve_chemistry_name

    result = resolve_chemistry_name({"typeOfAerosol": code}, center=7, master_version=37)
    assert result.short_name == short_name
    assert result.name == name
    assert result.status == "defined"
    assert "NCEP" in result.source


def test_aerosol_code_uses_wmo_table_outside_ncep_center():
    from grib2io.tables import resolve_chemistry_name

    result = resolve_chemistry_name({"typeOfAerosol": 62001}, center=98, master_version=37)
    assert result.status == "defined"
    assert result.short_name == "aer_dust_dry"
    assert result.name == "Dust dry"


def test_ncep_reserved_aerosol_code_keeps_reserved_status_and_provenance():
    from grib2io.tables import resolve_chemistry_name

    result = resolve_chemistry_name({"typeOfAerosol": 62024}, center=7, master_version=37)
    assert result.status == "reserved"
    assert result.short_name is None
    assert "NCEP" in result.source


def test_duplicate_ncep_aerosol_descriptions_get_stable_code_suffixes():
    from grib2io.tables import resolve_chemistry_name

    first = resolve_chemistry_name({"typeOfAerosol": 62022}, center=7, master_version=37)
    second = resolve_chemistry_name({"typeOfAerosol": 62023}, center=7, master_version=37)
    assert first.status == second.status == "defined"
    assert first.short_name == "aer_high_abs_a62022"
    assert second.short_name == "aer_high_abs_a62023"


def test_pinned_ncep_aerosol_codes_resolve_or_report_explicit_ambiguity():
    from grib2io.tables import resolve_chemistry_name
    from grib2io.tables._ncep_aerosol_names import NCEP_AEROSOL_NAMES

    results = [resolve_chemistry_name({"typeOfAerosol": code}, center=7) for code, _ in NCEP_AEROSOL_NAMES]
    assert all(result.status in {"defined", "ambiguous"} for result in results)
    names = [result.short_name for result in results if result.status == "defined"]
    assert len(names) == len(set(names))


def test_source_sink_names_follow_ncep_or_wmo_producer_context():
    from grib2io.tables.chemistry_names import resolve_source_sink_description

    ncep = resolve_source_sink_description(12, center=7, master_version=2)
    wmo = resolve_source_sink_description(12, center=98, master_version=37)
    assert ncep[0] == wmo[0] == "Elevated anthropogenic sources"
    assert "NCEP" in ncep[1]
    assert "WMO" in wmo[1]


def test_chemistry_name_unknown_local_selector_is_explicitly_unmapped():
    from grib2io.tables import resolve_chemistry_name

    result = resolve_chemistry_name(
        {"sourceSinkIndicator": 192},
        center=7,
        subcenter=0,
        master_version=37,
        local_version=1,
    )
    assert result.status == "unknown-local"
    assert result.short_name is None
    assert result.name is None


def test_validate_combination_reports_context_status_and_invalid_selector():
    from grib2io.tables import validate_chemistry_combination

    result = validate_chemistry_combination(
        44,
        0,
        13,
        193,
        qualifiers={"typeOfAerosol": 62000, "typeOfIntervalForAerosolSize": 1},
        center=7,
        subcenter=0,
        master_version=2,
        local_version=1,
    )
    assert result.parameter.abbreviation == "PMTF"
    assert result.qualifiers["typeOfAerosol"].code == 62000
    assert result.capability.pdtn == 44
    with pytest.raises(ValueError, match="sourceSinkIndicator"):
        validate_chemistry_combination(44, 0, 13, 193, qualifiers={"sourceSinkIndicator": 1})
    with pytest.raises(ValueError, match="typeOfAerosol"):
        validate_chemistry_combination(44, 0, 13, 193, qualifiers={"typeOfAerosol": 65536})


def test_selector_entries_are_lazy_and_filterable():
    from grib2io.tables import iter_chemistry_selector_entries

    entries = iter_chemistry_selector_entries(44, "typeOfAerosol", master_version=37, status="defined")
    assert iter(entries) is entries
    first = next(entries)
    assert first.table == "4.233" and first.status == "defined"
    with pytest.raises(ValueError, match="sourceSinkIndicator"):
        next(iter_chemistry_selector_entries(44, "sourceSinkIndicator", master_version=37))


def test_producer_registries_load_validated_records_without_global_changes():
    params = tables.ParameterRegistry.from_records(
        [
            {
                "discipline": 0,
                "category": 20,
                "code": 193,
                "center": 98,
                "local_version": 1,
                "description": "Producer flux",
                "units": "kg m-2 s-1",
                "abbreviation": "PFLUX",
                "provenance": "Producer table v1",
            }
        ]
    )
    codes = tables.CodeTableRegistry.from_records(
        [
            {
                "table": "4.238",
                "code": 193,
                "center": 98,
                "local_version": 1,
                "description": "Producer source",
                "provenance": "Producer table v1",
            }
        ]
    )
    assert tables.resolve_parameter(0, 20, 193, center=98, local_version=1, registry=params).abbreviation == "PFLUX"
    assert tables.resolve_code("4.238", 193, center=98, local_version=1, registry=codes).description == "Producer source"
    assert tables.resolve_parameter(0, 20, 193, center=98, local_version=1).status == "unknown-local"
    with pytest.raises(ValueError):
        tables.ParameterRegistry.from_records(
            [
                {
                    "discipline": 0,
                    "category": 20,
                    "code": 193,
                    "center": 98,
                    "local_version": 1,
                    "description": "Incomplete",
                    "units": "1",
                    "abbreviation": "BAD",
                    "provenance": "",
                }
            ]
        )


@pytest.mark.parametrize("version", range(22, 37))
@pytest.mark.parametrize("table", ["4.91", "4.205", "4.240"])
def test_historical_code_tables_resolve_and_enumerate_pinned_entries(version, table):
    entries = list(tables.iter_code_table(table, master_version=version))
    exact = next(entry for entry in entries if entry.code.isdecimal() and entry.status == "defined")
    resolved = tables.resolve_code(table, int(exact.code), master_version=version)
    assert resolved.status == "defined"
    assert resolved.description == exact.definition[0]
    assert f"v{version}" in resolved.provenance


@pytest.mark.parametrize("version", range(24, 37))
def test_historical_source_sink_table_is_versioned(version):
    entry = next(e for e in tables.iter_code_table("4.238", master_version=version) if e.code.isdecimal() and e.status == "defined")
    assert tables.resolve_code("4.238", int(entry.code), master_version=version).description == entry.definition[0]


@pytest.mark.parametrize("version", [22, 23])
def test_historical_absent_source_sink_snapshot_is_unverified(version):
    assert tables.resolve_code("4.238", 0, master_version=version).status == "version-unverified"
    with pytest.raises(ValueError, match="snapshot"):
        list(tables.iter_code_table("4.238", master_version=version))


def test_context_filtered_producer_overlay_discovery():
    from grib2io.tables import iter_code_overlays

    registry = tables.CodeTableRegistry.from_records(
        [
            {"table": "4.238", "code": 193, "center": 98, "local_version": 1, "description": "Generic producer source", "provenance": "source"},
            {
                "table": "4.238",
                "code": 193,
                "center": 98,
                "local_version": 1,
                "subcenter": 4,
                "description": "Specific producer source",
                "provenance": "source",
            },
            {"table": "4.238", "code": 194, "center": 99, "local_version": 1, "description": "Other producer", "provenance": "source"},
        ]
    )
    entries = list(iter_code_overlays("4.238", center=98, subcenter=4, local_version=1, registry=registry))
    assert len(entries) == 1 and entries[0].description == "Specific producer source"
    assert entries[0].code == 193 and entries[0].center == 98


def test_context_filtered_parameter_overlay_discovery():
    from grib2io.tables import iter_parameter_overlays

    registry = tables.ParameterRegistry.from_records(
        [
            {
                "discipline": 0,
                "category": 20,
                "code": 193,
                "center": 98,
                "local_version": 1,
                "description": "Generic flux",
                "units": "1",
                "abbreviation": "GEN",
                "provenance": "source",
            },
            {
                "discipline": 0,
                "category": 20,
                "code": 193,
                "center": 98,
                "local_version": 1,
                "subcenter": 4,
                "description": "Specific flux",
                "units": "1",
                "abbreviation": "SPEC",
                "provenance": "source",
            },
        ]
    )
    entries = list(iter_parameter_overlays(0, 20, center=98, subcenter=4, local_version=1, registry=registry))
    assert len(entries) == 1 and entries[0].abbreviation == "SPEC"
