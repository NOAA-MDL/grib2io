#!/usr/bin/env python3
"""Generate bundled aerosol and source/sink names from current NCEP tables."""

from html.parser import HTMLParser
from pprint import pformat
from urllib.request import urlopen
from pathlib import Path

root = Path(__file__).resolve().parent
output = root.parent / "src" / "grib2io" / "tables" / "_ncep_aerosol_names.py"
TABLES = {
    "aerosol": "https://www.nco.ncep.noaa.gov/pmb/docs/grib2/grib2_doc/grib2_table4-233.shtml",
    "source_sink": "https://www.nco.ncep.noaa.gov/pmb/docs/grib2/grib2_doc/grib2_table4-238.shtml",
}


class NcepTableParser(HTMLParser):
    """Read code and meaning cells from an NCEP HTML code table."""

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


def parse_table(html, reserved_labels):
    parser = NcepTableParser()
    parser.feed(html)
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
                raise ValueError(f"Conflicting NCEP definition for code {code}")
            entries[code] = name
    return tuple(sorted(entries.items())), tuple(sorted(reserved))


def fetch_table(url):
    with urlopen(url, timeout=30) as response:
        return response.read().decode("utf-8")


reserved_labels = {"Reserved", "Reserved for local use"}
aerosols, aerosol_reserved = parse_table(fetch_table(TABLES["aerosol"]), reserved_labels)
sources, source_reserved = parse_table(fetch_table(TABLES["source_sink"]), reserved_labels)
aerosol_source = f"NCEP GRIB2 Code Table 4.233 ({TABLES['aerosol']})"
source_sink_source = f"NCEP GRIB2 Code Table 4.238 ({TABLES['source_sink']})"
text = (
    '"""Generated from NCEP GRIB2 Code Tables 4.233 and 4.238. Do not edit.\n\n'
    'Regenerate with make_grib2_tables/generate_chemistry_names.py.\n"""\n\n'
    + f"NCEP_AEROSOL_SOURCE = {aerosol_source!r}\n"
    + "NCEP_AEROSOL_NAMES = "
    + pformat(aerosols, width=100)
    + "\nNCEP_AEROSOL_RESERVED = "
    + pformat(aerosol_reserved, width=100)
    + f"\nNCEP_SOURCE_SINK_SOURCE = {source_sink_source!r}\n"
    + "NCEP_SOURCE_SINK_NAMES = "
    + pformat(sources, width=100)
    + "\nNCEP_SOURCE_SINK_RESERVED = "
    + pformat(source_reserved, width=100)
    + "\n"
)
output.write_text(text, encoding="utf-8")
