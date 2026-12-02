#!/usr/bin/env python3
"""Generate the standalone ecCodes chemistry-name vocabulary."""

import argparse
import pprint
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SOURCE = ROOT / "reference" / "eccodes-2.49.0" / "definitions" / "grib2"
OUTPUT = ROOT.parent / "src" / "grib2io" / "tables" / "_eccodes_chemistry_names.py"
ENTRY = re.compile(r"^'([^']+)'\s*=\s*\{(.*?)^\s*\}", re.M | re.S)
FIELD = re.compile(r"^\s*(\w+)\s*=\s*([^;]+);", re.M)
ALIASES = {"typeOfSizeInterval": "typeOfIntervalForAerosolSize"}
SOURCE_COMMIT = "5fd0b3e927bd48fdcbb07cfbd19e1f7df883da41"


def parse_concepts(filename):
    concepts = {}
    for name, body in ENTRY.findall((SOURCE / filename).read_text(encoding="utf-8")):
        selectors = {}
        for key, raw_value in FIELD.findall(body):
            key = ALIASES.get(key, key)
            raw_value = raw_value.strip()
            if raw_value == "missing()":
                value = -2147483647 if key.startswith("scaledValueOf") else 255
            else:
                value = int(raw_value)
            if key in selectors:
                raise ValueError(f"Duplicate selector {key} in {filename}:{name}")
            selectors[key] = value
        selector_key = tuple(sorted(selectors.items()))
        if selector_key in concepts:
            raise ValueError(f"Duplicate selector combination in {filename}: {name}")
        concepts[selector_key] = name
    return concepts


def render():
    short_names = parse_concepts("chemShortName.def")
    names = parse_concepts("chemName.def")
    identifiers = parse_concepts("chemId.def")
    if set(short_names) != set(names) or set(short_names) != set(identifiers):
        raise ValueError("ecCodes chemistry concepts have mismatched selectors")
    records = tuple(
        {"selectors": dict(key), "short_name": short_names[key], "name": names[key], "chem_id": int(identifiers[key])} for key in sorted(short_names)
    )
    nl = "\n"
    return (
        '"""Generated from standalone ecCodes v2.49.0 chemistry concepts. Do not edit.'
        + nl
        + nl
        + f"Source commit: {SOURCE_COMMIT}"
        + nl
        + "Regenerate with make_grib2_tables/generate_eccodes_chemistry_names.py."
        + nl
        + '"""'
        + nl
        + nl
        + "ECODES_CHEMISTRY_SOURCE = 'ecCodes 2.49.0'"
        + nl
        + "ECODES_CHEMISTRY_NAMES = "
        + pprint.pformat(records, width=110, sort_dicts=True)
        + nl
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="check generated output without writing")
    args = parser.parse_args()
    expected = render()
    if args.check:
        if not OUTPUT.exists() or OUTPUT.read_text(encoding="utf-8") != expected:
            parser.error(f"generated ecCodes names are missing or stale: {OUTPUT}")
    else:
        OUTPUT.write_text(expected, encoding="utf-8")


if __name__ == "__main__":
    main()
