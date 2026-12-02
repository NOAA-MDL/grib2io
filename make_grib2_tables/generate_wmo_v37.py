#!/usr/bin/env python3
"""Generate the bundled WMO v37 chemistry parameter snapshot."""

import argparse
import ast
import csv
import pprint
from pathlib import Path

root = Path(__file__).resolve().parent
reference = root / "reference" / "wmo-v37"
output = root.parent / "src" / "grib2io" / "tables" / "_wmo_v37.py"
tables = {}
for category in (13, 14, 20):
    path = reference / f"GRIB2_CodeFlag_4_2_0_{category}_CodeTable_en.csv"
    with path.open(encoding="utf-8-sig", newline="") as stream:
        rows = list(csv.DictReader(stream))
    tables[category] = {row["CodeFlag"]: (row["MeaningParameterDescription_en"], row["UnitComments_en"]) for row in rows if row["CodeFlag"]}
with (reference / "GRIB2_CodeFlag_4_240_CodeTable_en.csv").open(encoding="utf-8-sig", newline="") as stream:
    distribution_rows = list(csv.DictReader(stream))
distribution_table = {row["CodeFlag"]: row["MeaningParameterDescription_en"] for row in distribution_rows if row["CodeFlag"]}
with (reference / "C14.csv").open(encoding="utf-8-sig", newline="") as stream:
    constituent_rows = list(csv.DictReader(stream))
constituents = {row["CodeFigure"]: (row["Meaning_en"], row["ChemicalFormula"]) for row in constituent_rows if row["CodeFigure"]}
code_tables = {}
for identifier in ("4.91", "4.205", "4.238", "4.240"):
    name = identifier.replace(".", "_")
    with (reference / f"GRIB2_CodeFlag_{name}_CodeTable_en.csv").open(encoding="utf-8-sig", newline="") as stream:
        rows = list(csv.DictReader(stream))
    code_tables[identifier] = {row["CodeFlag"]: (row["MeaningParameterDescription_en"], "") for row in rows if row["CodeFlag"]}
text = (
    '"""Generated WMO v37 parameter and code definitions. Do not edit by hand.\n\n'
    "Source commit: a367930f8de4f501f81a02085299593885c87057\n"
    'Regenerate with make_grib2_tables/generate_wmo_v37.py.\n"""\n\n'
    + "PARAMETERS = "
    + pprint.pformat(tables, width=120, sort_dicts=True)
    + "\n\nDISTRIBUTION_FUNCTIONS = "
    + pprint.pformat(distribution_table, width=120, sort_dicts=True)
    + "\n\nCONSTITUENTS = "
    + pprint.pformat(constituents, width=120, sort_dicts=True)
    + "\n\nCODE_TABLES = "
    + pprint.pformat(code_tables, width=120, sort_dicts=True)
    + '\nCODE_TABLES["4.230"] = CONSTITUENTS\nCODE_TABLES["4.233"] = CONSTITUENTS\n'
)
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--check", action="store_true", help="Check the generated file without writing it.")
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
