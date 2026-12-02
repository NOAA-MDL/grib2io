#!/usr/bin/env python3
"""Generate bundled NCEP aerosol and source/sink table entries."""

from html.parser import HTMLParser
import pprint
from pathlib import Path

root = Path(__file__).resolve().parent
ncep_root = root / "reference" / "ncep-20261130"
output = root.parent / "src" / "grib2io" / "tables" / "_ncep_aerosol_names.py"
aerosol_reference = ncep_root / "4-233.html"
source_sink_reference = ncep_root / "4-238.html"


class NcepTableParser(HTMLParser):
    """Read code and meaning cells from a captured NCEP HTML code table."""

    def __init__(self):
        super().__init__()
        self.in_row = False
        self.in_cell = False
        self.parts = []
        self.row = []
        self.rows = []

    def handle_starttag(self, tag, attrs):
        if tag == "tr":
            self.in_row = True
            self.row = []
        elif tag == "td" and self.in_row:
            self.in_cell = True
            self.parts = []

    def handle_endtag(self, tag):
        if tag == "td" and self.in_cell:
            self.row.append(" ".join("".join(self.parts).split()))
            self.in_cell = False
        elif tag == "tr" and self.in_row:
            self.rows.append(self.row)
            self.in_row = False

    def handle_data(self, data):
        if self.in_cell:
            self.parts.append(data)


def parse_table(path, reserved_labels):
    parser = NcepTableParser()
    parser.feed(path.read_text(encoding="utf-8"))
    entries, reserved = {}, []
    for row in parser.rows:
        if len(row) < 2:
            continue
        name = row[1]
        if "-" in row[0] and name in reserved_labels:
            reserved.append(tuple(int(value) for value in row[0].split("-", 1)))
            continue
        if not row[0].isdigit():
            continue
        code = int(row[0])
        if name in reserved_labels:
            reserved.append((code, code))
        elif name != "Missing":
            if code in entries and entries[code] != name:
                raise ValueError(f"Conflicting NCEP definition for code {code} in {path}")
            entries[code] = name
    return tuple(sorted(entries.items())), tuple(sorted(reserved))


aerosols, aerosol_reserved = parse_table(aerosol_reference, {"Reserved", "Reserved for local use"})
sources, source_reserved = parse_table(source_sink_reference, {"Reserved", "Reserved for local use"})
text = (
    '"""Generated from NCEP GRIB2 Code Tables 4.233 and 4.238. Do not edit.\n\n'
    "Snapshot date: 2026-11-30; source tables revised 2026-06-11 and 2025-09-16.\n"
    'Regenerate with make_grib2_tables/generate_chemistry_names.py.\n"""\n\n'
    + "NCEP_AEROSOL_SOURCE = 'NCEP GRIB2 Code Table 4.233 (2026-11-30 snapshot)'\n"
    + "NCEP_AEROSOL_NAMES = "
    + pprint.pformat(aerosols, width=100)
    + "\nNCEP_AEROSOL_RESERVED = "
    + pprint.pformat(aerosol_reserved, width=100)
    + "\nNCEP_SOURCE_SINK_SOURCE = 'NCEP GRIB2 Code Table 4.238 (2026-11-30 snapshot)'\n"
    + "NCEP_SOURCE_SINK_NAMES = "
    + pprint.pformat(sources, width=100)
    + "\nNCEP_SOURCE_SINK_RESERVED = "
    + pprint.pformat(source_reserved, width=100)
    + "\n"
)
output.write_text(text, encoding="utf-8")
