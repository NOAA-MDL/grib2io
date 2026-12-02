#!/usr/bin/env python3
"""Generate readable chemistry names from NCEP GRIB table definitions."""

import csv
import argparse
import re
import unicodedata
from collections import Counter
from pathlib import Path

from grib2io.tables import get_table, iter_parameter_table
from grib2io.tables._ncep_aerosol_names import NCEP_AEROSOL_NAMES, NCEP_SOURCE_SINK_NAMES
from grib2io.tables.chemistry_names import (
    _aerosol_name_slug,
    ncep_aerosol_product_token,
    ncep_chemical_formula_token,
    ncep_chemical_product_token,
    ncep_quantity_species_name,
)


def readable_slug(text):
    text = unicodedata.normalize("NFKD", str(text)).encode("ascii", "ignore").decode("ascii")
    return re.sub(r"[^A-Za-z0-9]+", "_", text).strip("_")


def source_slug(name):
    return readable_slug(name).lower() or "unknown_source"


def suggested_name(parameter, abbreviation, species, family, species_code=None):
    if family == "chemical":
        species_token = (
            ncep_chemical_product_token(int(species_code))
            if species_code is not None
            else ncep_chemical_formula_token(species[1] if len(species) > 1 else "", species[0])
        )
    else:
        species_token = ncep_aerosol_product_token(int(species_code)) if species_code is not None else _aerosol_name_slug(species)
    return ncep_quantity_species_name(parameter, species_token, abbreviation)


ROOT = Path(__file__).resolve().parent.parent


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output", type=Path, required=True, help="destination for the generated inventory (not stored in the source tree by default)"
    )
    args = parser.parse_args()
    chemical_codes = get_table("4.230")
    aerosol_codes = dict(NCEP_AEROSOL_NAMES)
    parameter_entries = tuple(iter_parameter_table(0, 20))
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
                if parameter in {3, 4, 5, 81, 82, 83}:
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
                            "NCEP source/sink code": source_code if source_code is not None else "",
                            "NCEP source/sink name": source_name,
                            "shortName": suggested_name(parameter, p.abbreviation, species, family, species_code) + source_suffix,
                        }
                    )

    generated_names = [row["shortName"] for row in rows]
    if len(generated_names) != len(set(generated_names)):
        duplicates = sorted(name for name, count in Counter(generated_names).items() if count > 1)
        raise ValueError(f"NCEP chemistry inventory contains unresolved shortName collisions: {duplicates[:20]}")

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
        "NCEP source/sink code",
        "NCEP source/sink name",
        "shortName",
    ]
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=columns)
        writer.writeheader()
        writer.writerows(rows)
    print(f"Wrote {len(rows)} NCEP table combinations to {args.output}")


if __name__ == "__main__":
    main()
