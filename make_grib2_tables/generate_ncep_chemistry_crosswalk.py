#!/usr/bin/env python3
"""Generate readable chemistry names from NCEP GRIB table definitions."""

import csv
import argparse
import re
import unicodedata
from pathlib import Path

from grib2io.tables import get_table, iter_parameter_table
from grib2io.tables._ncep_aerosol_names import NCEP_AEROSOL_NAMES, NCEP_SOURCE_SINK_NAMES
from grib2io.tables.chemistry_names import ncep_quantity_prefix, ncep_ec_species_short_name


def readable_slug(text):
    text = unicodedata.normalize("NFKD", str(text)).encode("ascii", "ignore").decode("ascii")
    return re.sub(r"[^A-Za-z0-9]+", "_", text).strip("_")


def formula_token(formula):
    """Keep NCEP chemical formula notation readable and GRIB-key safe."""
    token = str(formula).replace("*", "_rad")
    token = token.replace("+", "plus").replace("−", "minus").replace("-", "_")
    return readable_slug(token) or "unknown_species"


def source_slug(name):
    return readable_slug(name).lower() or "unknown_source"


def aerosol_token(name):
    value = readable_slug(name).lower()
    for phrase, token in (
        ("secondary_particulate_organic_matter", "soa"),
        ("primary_particulate_organic_matter", "primary_orgmat"),
        ("particulate_organic_matter", "orgmat"),
        ("total_aerosol", "total"),
        ("black_carbon", "bc"),
        ("sea_salt", "seasalt"),
        ("ammonium", "nh4"),
        ("nitrate", "no3"),
        ("aerosol_high_absorption", "high_abs"),
        ("aerosol_low_absorption", "low_abs"),
    ):
        value = value.replace(phrase, token)
    return value or "unknown_aerosol"


def suggested_name(parameter, abbreviation, code, species, family):
    if family == "chemical":
        formula = str(species[1]).strip()
        ec_name = ncep_ec_species_short_name(code, species[0])
        if ec_name:
            species_token = ec_name
        else:
            species_token = readable_slug(species[0]) if formula.lower() in {"unknown", "none", "not applicable"} else formula_token(formula)
    else:
        species_token = aerosol_token(species)
    prefix = ncep_quantity_prefix(parameter, abbreviation, aerosol=family == "aerosol")
    return f"{prefix}_{species_token}"


ROOT = Path(__file__).resolve().parent.parent


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output", type=Path, required=True, help="destination for the generated crosswalk (not stored in the source tree by default)"
    )
    args = parser.parse_args()
    chemical_codes = get_table("4.230")
    aerosol_codes = dict(NCEP_AEROSOL_NAMES)
    parameter_entries = tuple(iter_parameter_table(0, 20, master_version=37))
    parameters = {}
    for parameter in range(256):
        entry = next((item for item in parameter_entries if item.code == str(parameter)), None)
        if entry is not None and entry.status == "defined":
            parameters[parameter] = entry

    rows = []
    source_sink_codes = dict(NCEP_SOURCE_SINK_NAMES)
    families = (("chemical", chemical_codes.items()), ("aerosol", aerosol_codes.items()))
    for family, species_codes in families:
        for parameter, p in parameters.items():
            for species_code, species in species_codes:
                if family == "chemical":
                    if (
                        not str(species_code).isdigit()
                        or not isinstance(species, (tuple, list))
                        or len(species) < 2
                        or "reserved" in str(species[0]).lower()
                        or str(species[0]).lower() == "missing"
                    ):
                        continue
                    species_name = species[0]
                else:
                    species_name = species
                    if "reserved" in species_name.lower() or species_name.lower() == "missing":
                        continue
                sources = [(None, "")]
                if parameter in {4, 5, 81, 82, 83}:
                    sources.extend((code, name) for code, name in source_sink_codes.items())
                for source_code, source_name in sources:
                    source_suffix = f"_{source_slug(source_name)}_s{source_code}" if source_code is not None else ""
                    rows.append(
                        {
                            "family": family,
                            "NCEP discipline": 0,
                            "NCEP category": 20,
                            "NCEP parameter": parameter,
                            "NCEP parameter name": p.description,
                            "NCEP abbreviation": p.abbreviation,
                            "NCEP species code": species_code,
                            "NCEP species name": species_name,
                            "NCEP chemical formula": species[1] if family == "chemical" else "",
                            "ecCodes species shortName": ncep_ec_species_short_name(species_code, species[0]) if family == "chemical" else "",
                            "NCEP source/sink code": source_code if source_code is not None else "",
                            "NCEP source/sink name": source_name,
                            "suggested shortName": suggested_name(parameter, p.abbreviation, species_code, species, family) + source_suffix,
                            "mapping status": (
                                "joined to ecCodes species name by NCEP constituent code"
                                if family == "chemical" and ncep_ec_species_short_name(species_code, species[0])
                                else "NCEP formula/meaning fallback"
                            ),
                        }
                    )

    groups = {}
    for row in rows:
        groups.setdefault(row["suggested shortName"], []).append(row)
    for name, group in groups.items():
        if len(group) > 1:
            for row in group:
                row["suggested shortName"] = f"{name}_c{row['NCEP species code']}"
                row["mapping status"] += "; species-code suffix resolves duplicate table formula/name"

    columns = [
        "family",
        "NCEP discipline",
        "NCEP category",
        "NCEP parameter",
        "NCEP parameter name",
        "NCEP abbreviation",
        "NCEP species code",
        "NCEP species name",
        "NCEP chemical formula",
        "ecCodes species shortName",
        "NCEP source/sink code",
        "NCEP source/sink name",
        "suggested shortName",
        "mapping status",
    ]
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=columns)
        writer.writeheader()
        writer.writerows(rows)
    print(f"Wrote {len(rows)} NCEP/ecCodes table combinations to {args.output}")


if __name__ == "__main__":
    main()
