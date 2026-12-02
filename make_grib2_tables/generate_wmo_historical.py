#!/usr/bin/env python3
"""Generate WMO v22–v36 chemistry parameter and code-table snapshots."""

import argparse
import ast
import csv
import pprint
from pathlib import Path

root = Path(__file__).resolve().parent
reference = root / "reference"
output = root.parent / "src" / "grib2io" / "tables" / "_wmo_historical.py"
snapshots = {}
code_snapshots = {}
commits = {}
for version in range(22, 37):
    folder = reference / f"wmo-v{version}"
    tag, commit = (folder / "SOURCE").read_text(encoding="utf-8").strip().split()
    if tag != f"v{version}":
        raise ValueError(f"Incorrect source tag for {folder}")
    commits[version] = commit
    categories = {}
    if version <= 33:
        with (folder / "GRIB2_CodeFlag_4_2_CodeTable_en.csv").open(encoding="utf-8-sig", newline="") as stream:
            all_rows = list(csv.DictReader(stream))
        for category in (13, 14, 20):
            prefix = f"product discipline 0 - meteorological products, parameter category {category}:"
            rows = [row for row in all_rows if row["SubTitle_en"].lower().startswith(prefix)]
            if not rows:
                raise ValueError(f"Missing category {category} in WMO v{version}")
            categories[category] = {
                row["CodeFlag"]: (row["MeaningParameterDescription_en"], row["UnitComments_en"]) for row in rows if row["CodeFlag"]
            }
    else:
        for category in (13, 14, 20):
            path = folder / f"GRIB2_CodeFlag_4_2_0_{category}_CodeTable_en.csv"
            with path.open(encoding="utf-8-sig", newline="") as stream:
                rows = list(csv.DictReader(stream))
            if not rows:
                raise ValueError(f"Empty category {category} in WMO v{version}")
            categories[category] = {
                row["CodeFlag"]: (row["MeaningParameterDescription_en"], row["UnitComments_en"]) for row in rows if row["CodeFlag"]
            }
    snapshots[version] = categories
    code_tables = {}
    for identifier in ("4.91", "4.205", "4.238", "4.240"):
        path = folder / f"GRIB2_CodeFlag_{identifier.replace('.', '_')}_CodeTable_en.csv"
        if not path.exists():
            if version in (22, 23) and identifier == "4.238":
                continue
            raise ValueError(f"Missing WMO v{version} code table {identifier}")
        with path.open(encoding="utf-8-sig", newline="") as stream:
            rows = list(csv.DictReader(stream))
        if not rows:
            raise ValueError(f"Empty WMO v{version} code table {identifier}")
        code_tables[identifier] = {row["CodeFlag"]: (row["MeaningParameterDescription_en"], "") for row in rows if row["CodeFlag"]}
    code_snapshots[version] = code_tables

text = (
    '"""Generated WMO v22–v36 chemistry parameter definitions. Do not edit by hand.\n\n'
    'Regenerate with make_grib2_tables/generate_wmo_historical.py.\n"""\n\n'
    + "COMMITS = "
    + pprint.pformat(commits, width=120, sort_dicts=True)
    + "\n\n"
    + "PARAMETERS = "
    + pprint.pformat(snapshots, width=120, sort_dicts=True)
    + "\n\n"
    + "CODE_TABLES = "
    + pprint.pformat(code_snapshots, width=120, sort_dicts=True)
    + "\n"
)
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--check", action="store_true", help="Check output without writing it.")
args = parser.parse_args()
if args.check:
    try:
        current = ast.parse(output.read_text(encoding="utf-8"))
        generated = ast.parse(text)
    except (OSError, SyntaxError, UnicodeDecodeError):
        parser.exit(1, f"{output} is missing or out of date.\n")
    if ast.dump(current) != ast.dump(generated):
        parser.exit(1, f"{output} is missing or out of date.\n")
else:
    output.write_text(text, encoding="utf-8")
