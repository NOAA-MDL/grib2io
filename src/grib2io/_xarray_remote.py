"""Sidecar selection and GRIB byte-range reads for the xarray backend."""

from dataclasses import dataclass, field
import functools
import io
import json
import logging
import os
import re
import struct
import tempfile
import typing
from urllib.parse import urlparse

import numpy as np
import pandas as pd

import grib2io
from grib2io import Grib2Message
from grib2io._grib2io import _data

logger = logging.getLogger(__name__)

REMOTE_SCHEMES = frozenset(
    {
        "s3",
        "s3a",
        "gs",
        "gcs",
        "az",
        "abfs",
        "abfss",
        "http",
        "https",
        "memory",
    }
)

# Initial header byte-range window fetched per matched GRIB2 message.
# 4 KiB covers Sections 0-6 (typically ~180-2200 bytes) in a single TCP window.
_INITIAL_HEADER_READ_SIZE = 4096


def _is_remote_uri(filename: typing.Any) -> bool:
    """Return True if filename is a remote URI or an fsspec file object."""
    if hasattr(filename, "fs") and hasattr(filename, "path"):
        return True
    if isinstance(filename, os.PathLike):
        filename = os.fspath(filename)
    if not isinstance(filename, str):
        return False
    parsed = urlparse(filename)
    return parsed.scheme.lower() in REMOTE_SCHEMES


def _resolve_fsspec_target(
    filename: typing.Any,
    storage_options: typing.Optional[typing.Mapping[str, typing.Any]] = None,
):
    """
    Resolve a remote URI, local path, or fsspec OpenFile/AbstractBufferedFile
    into (fs, internal_path, canonical_uri, normalized_storage_options).
    """
    try:
        import fsspec
    except ImportError as exc:
        raise ImportError(
            "Streaming GRIB2 files from remote object storage (e.g. S3) requires 'fsspec' (and 's3fs' for s3:// URLs) to be installed."
        ) from exc

    opts = dict(storage_options) if storage_options else {}

    # Handle fsspec.core.OpenFile or s3fs.S3File / AbstractBufferedFile
    if hasattr(filename, "fs") and hasattr(filename, "path"):
        fs = filename.fs
        internal_path = filename.path
        if not opts and hasattr(fs, "storage_options"):
            opts = dict(fs.storage_options)
        try:
            canonical_uri = fs.unstrip_protocol(internal_path)
        except Exception:
            proto = fs.protocol[0] if isinstance(fs.protocol, (list, tuple)) else fs.protocol
            canonical_uri = f"{proto}://{internal_path}"
        return fs, internal_path, canonical_uri, opts

    if isinstance(filename, os.PathLike):
        filename = os.fspath(filename)

    fs, internal_path = fsspec.core.url_to_fs(filename, **opts)
    try:
        canonical_uri = fs.unstrip_protocol(internal_path)
    except Exception:
        canonical_uri = str(filename)
    return fs, internal_path, canonical_uri, opts


def _extract_string_targets(val: typing.Any) -> typing.Optional[typing.Set[str]]:
    """
    Convert a filter value (scalar string or iterable of strings) into a set
    of target strings, or None if the filter cannot be evaluated as exact strings
    (e.g. a slice).
    """
    if isinstance(val, slice):
        return None
    if isinstance(val, str):
        return {val}
    if isinstance(val, (list, tuple, set, pd.Index, np.ndarray)):
        items = list(np.ravel(val)) if isinstance(val, np.ndarray) else list(val)
        if all(isinstance(x, str) for x in items):
            return set(items)
    return None


def _extract_int_targets(val: typing.Any) -> typing.Optional[typing.Set[int]]:
    """Convert an integer or iterable of integers filter value into a set of ints."""
    if isinstance(val, slice):
        return None
    if isinstance(val, (int, np.integer)) and not isinstance(val, bool):
        return {int(val)}
    if isinstance(val, (list, tuple, set, pd.Index, np.ndarray)):
        items = list(np.ravel(val)) if isinstance(val, np.ndarray) else list(val)
        if items and all(isinstance(x, (int, np.integer)) and not isinstance(x, bool) for x in items):
            return {int(x) for x in items}
    return None


def _wgrib2_level_matches_surface_type(level_str: str, surface_types: typing.Set[int]) -> typing.Optional[bool]:
    """
    Conservative check matching a wgrib2 .idx level string against WMO Table 4.5
    typeOfFirstFixedSurface codes.

    Returns True/False when all requested surface_types have well-defined wgrib2
    level patterns, or None if any requested surface code lacks a safe pattern
    (in which case pre-filtering on surface type is skipped).
    """
    supported_codes = {1, 6, 7, 8, 10, 100, 101, 102, 103, 104, 105, 106, 107, 108, 109, 200, 220}
    if not surface_types.issubset(supported_codes):
        return None

    lvl = level_str.strip()
    lvl_lower = lvl.lower()

    for code in surface_types:
        if code == 1:
            # Note: (type1=1, type2=8) is formatted as "entire atmosphere" in wgrib2
            if lvl_lower == "surface" or "entire atmosphere" in lvl_lower:
                return True
        elif code == 6 and lvl_lower == "max wind":
            return True
        elif code == 7 and lvl_lower == "tropopause":
            return True
        elif code == 8 and "top of atmosphere" in lvl_lower:
            return True
        elif code in (10, 200) and "entire atmosphere" in lvl_lower:
            return True
        elif code == 100:
            if (lvl_lower.endswith(" mb") or lvl_lower.endswith(" hpa") or lvl_lower.endswith(" pa")) and ("above ground" not in lvl_lower):
                return True
        elif code == 101 and lvl_lower == "mean sea level":
            return True
        elif code == 102 and "above mean sea level" in lvl_lower:
            return True
        elif code == 103 and "m above ground" in lvl_lower:
            return True
        elif code == 104 and "sigma" in lvl_lower:
            return True
        elif code == 105 and "hybrid" in lvl_lower:
            return True
        elif code == 106 and ("underground" in lvl_lower or "below ground" in lvl_lower or "below land" in lvl_lower):
            return True
        elif code == 107 and "isentropic" in lvl_lower:
            return True
        elif code == 108 and ("mb above ground" in lvl_lower or "pa above ground" in lvl_lower):
            return True
        elif code == 109 and lvl.startswith("PV="):
            return True
        elif code == 220 and lvl_lower == "planetary boundary layer":
            return True

    return False


def _read_sidecar_index_text(
    fs: typing.Any,
    internal_path: str,
    index_path: typing.Optional[str] = None,
    storage_options: typing.Optional[typing.Mapping[str, typing.Any]] = None,
) -> typing.Optional[str]:
    """
    Attempt to locate and read a GRIB2 sidecar index (.idx or ECMWF .index).
    Returns the decoded index text, or None if no sidecar index exists.
    """
    if index_path is not None:
        idx_fs, idx_internal, _, _ = _resolve_fsspec_target(index_path, storage_options)
        raw = idx_fs.cat_file(idx_internal)
        return raw.decode("utf-8", errors="replace") if isinstance(raw, (bytes, bytearray)) else str(raw)

    candidates = [f"{internal_path}.idx"]
    if internal_path.endswith((".grib2", ".grb2", ".grib", ".grb")):
        stem = internal_path.rsplit(".", 1)[0]
        candidates.append(f"{stem}.idx")
        candidates.append(f"{stem}.index")

    for candidate in candidates:
        try:
            raw = fs.cat_file(candidate)
            return raw.decode("utf-8", errors="replace") if isinstance(raw, (bytes, bytearray)) else str(raw)
        except (FileNotFoundError, OSError):
            continue
    return None


def _parse_sidecar_index(idx_text: str) -> pd.DataFrame:
    """
    Parse either a standard NOAA/wgrib2 colon-delimited .idx file or an ECMWF
    JSON-lines .index file into a DataFrame of message offsets and lengths.

    Columns returned:
      - offset (int): start byte of the physical GRIB2 message
      - length (Optional[int]): byte length of the physical GRIB2 message
        (None only for the final physical message in a wgrib2 .idx file)
      - var (Optional[str]): variable shortName from index
      - level (Optional[str]): level string from index
      - attrs (str): remaining colon-delimited attributes (or raw JSON line)
      - format (str): 'wgrib2' or 'ecmwf_json'
    """
    lines = [ln.strip() for ln in idx_text.splitlines() if ln.strip()]
    if not lines:
        return pd.DataFrame(columns=["offset", "length", "var", "level", "attrs", "format"])

    records = []
    if lines[0].startswith("{"):
        for ln in lines:
            entry = json.loads(ln)
            records.append(
                {
                    "offset": int(entry["_offset"]),
                    "length": int(entry["_length"]) if "_length" in entry else None,
                    "var": entry.get("param"),
                    "level": str(entry.get("levelist", "")) if "levelist" in entry else None,
                    "attrs": ln,
                    "format": "ecmwf_json",
                }
            )
        df = pd.DataFrame(records)
    else:
        for ln in lines:
            parts = ln.split(":")
            if len(parts) < 4:
                continue
            try:
                offset = int(parts[1].strip())
            except ValueError:
                continue
            var = parts[3].strip() if len(parts) > 3 else None
            level = parts[4].strip() if len(parts) > 4 else None
            extra = ":".join(parts[5:]) if len(parts) > 5 else ""
            records.append(
                {
                    "offset": offset,
                    "length": None,
                    "var": var,
                    "level": level,
                    "attrs": extra,
                    "format": "wgrib2",
                }
            )
        df = pd.DataFrame(records)
        if df.empty:
            return df

        # Compute physical GRIB2 message byte spans using distinct sorted offsets.
        # Submessages (e.g. 45.1 UGRD and 45.2 VGRD) share the same start offset,
        # so both receive the length spanning to the next strictly larger offset.
        unique_offsets = np.sort(df["offset"].unique())
        next_offset_map = {int(unique_offsets[i]): int(unique_offsets[i + 1] - unique_offsets[i]) for i in range(len(unique_offsets) - 1)}
        next_offset_map[int(unique_offsets[-1])] = None
        df["length"] = pd.Series([next_offset_map[int(o)] for o in df["offset"]], dtype=object)

    return df


# Built-in NCEP / WMO parameter -> wgrib2 .idx abbreviation aliases for chemistry,
# aerosol, and normalized parameters (including PR #276 OZCON -> O3 normalization).
_PARAM_TO_IDX_VARS: typing.Dict[typing.Tuple[int, int, int], typing.Set[str]] = {
    (0, 13, 192): {"PMTC"},
    (0, 13, 193): {"PMTF"},
    (0, 14, 0): {"O3MR"},
    (0, 14, 192): {"O3MR", "OZCON"},
    (0, 14, 193): {"OZCON", "O3"},
    (0, 20, 0): {"MASSDEN", "CONC"},
    (0, 20, 1): {"COLMD", "MCOL"},
    (0, 20, 2): {"MASSMR"},
    (0, 20, 3): {"EMFLX", "EMIS"},
    (0, 20, 4): {"NETPROD"},
    (0, 20, 5): {"GRPROD"},
    (0, 20, 6): {"SDEN"},
    (0, 20, 7): {"DDFLX", "DRYDEP"},
    (0, 20, 8): {"WDFLX", "WETDEP"},
    (0, 20, 50): {"ATMCOL"},
    (0, 20, 100): {"SADEN"},
    (0, 20, 101): {"ATMTK"},
    (0, 20, 102): {"AOTK", "AOD"},
    (0, 20, 103): {"SSALBK"},
    (0, 20, 104): {"ASYSFK"},
    (0, 20, 105): {"BEXTK"},
    (0, 20, 106): {"BSCTK"},
    (0, 20, 111): {"AE"},
    (0, 20, 112): {"SCTAOTK"},
}

# PR #276 compact species tokens -> NCEP Table 4.230 / 4.233 descriptions & formulas
# used by wgrib2 in `aerosol=<desc>` and `chem=<desc>` .idx attributes.
_SPECIES_TOKEN_TO_IDX_TERMS: typing.Dict[str, typing.Set[str]] = {
    "total": {"Total Aerosol"},
    "du": {"Dust Dry", "Dust"},
    "dust": {"Dust Dry", "Dust"},
    "ss": {"Sea Salt Dry", "Sea Salt"},
    "seasalt": {"Sea Salt Dry", "Sea Salt"},
    "bc": {"Black Carbon Dry", "Black Carbon"},
    "bcdry": {"Black Carbon Dry", "Black Carbon"},
    "oc": {"Organic Carbon Dry", "Organic Carbon"},
    "ocdry": {"Organic Carbon Dry", "Organic Carbon"},
    "su": {"Sulphate Dry", "Sulfate Dry", "Sulphate", "Sulfate"},
    "so4": {"Sulphate Dry", "Sulfate Dry", "Sulphate", "Sulfate"},
    "so4dry": {"Sulphate Dry", "Sulfate Dry", "Sulphate", "Sulfate"},
    "om": {"Particulate Organic Matter Dry", "Organic Matter"},
    "orgmat": {"Particulate Organic Matter Dry", "Organic Matter"},
    "soa": {"Secondary Organic Aerosol"},
    "soabio": {"Secondary Organic Aerosol", "Biogenic Secondary Organic Aerosol"},
    "soaanth": {"Secondary Organic Aerosol", "Anthropogenic Secondary Organic Aerosol"},
    "smoke": {"Smoke"},
    "smk": {"Smoke"},
    "pm25": {"PM2.5", "Fine Particulate Matter"},
    "pm10": {"PM10", "Coarse Particulate Matter"},
    "o3": {"Ozone", "O3"},
    "co2": {"Carbon Dioxide", "CO2"},
    "co": {"Carbon Monoxide", "CO"},
    "ch4": {"Methane", "CH4"},
    "n2o": {"Nitrous Oxide", "N2O"},
    "no": {"Nitrogen Monoxide", "Nitric Oxide", "NO"},
    "no2": {"Nitrogen Dioxide", "NO2"},
    "nox": {"Nitrogen Oxides", "NOx"},
    "no3": {"Nitrate", "Nitrate Dry", "Nitrogen Trioxide", "NO3"},
    "nh3": {"Ammonia", "NH3"},
    "nh4": {"Ammonium", "Ammonium Dry", "NH4"},
    "so2": {"Sulphur Dioxide", "Sulfur Dioxide", "SO2"},
    "dms": {"Dimethyl Sulphide", "Dimethyl Sulfide", "DMS"},
    "hcho": {"Formaldehyde", "HCHO", "CH2O"},
    "ch2o": {"Formaldehyde", "HCHO", "CH2O"},
    "hno3": {"Nitric Acid", "HNO3"},
    "h2o2": {"Hydrogen Peroxide", "H2O2"},
    "pan": {"Peroxyacetyl Nitrate", "PAN"},
    "isop": {"Isoprene", "C5H8"},
}

# Common NCEP Table 4.233 / 4.230 numeric codes -> wgrib2 descriptions (fallback when
# grib2io tables are not loaded or when filtering directly by numeric code).
_AEROSOL_CODE_FALLBACK: typing.Dict[int, str] = {
    62000: "Total Aerosol",
    62001: "Dust Dry",
    62006: "Sea Salt Dry",
    62008: "Sulphate Dry",
    62010: "Particulate Organic Matter Dry",
    62011: "Black Carbon Dry",
    62012: "Organic Carbon Dry",
    62015: "Smoke",
    62016: "Secondary Organic Aerosol",
    62020: "Ammonium Dry",
    62021: "Nitrate Dry",
}

_CONSTITUENT_CODE_FALLBACK: typing.Dict[int, str] = {
    0: "Ozone",
    2: "Methane",
    3: "Carbon Dioxide",
    4: "Carbon Monoxide",
    5: "Nitrogen Dioxide",
    6: "Nitrous Oxide",
    7: "Formaldehyde",
    8: "Sulphur Dioxide",
    9: "Ammonia",
    10: "Ammonium",
    11: "Nitrogen Monoxide",
    13: "Nitric Acid",
    16: "Hydrogen Peroxide",
}

# PR #276 quantity prefixes -> candidate wgrib2 .idx parameter tokens
_QUANTITY_PREFIX_TO_IDX_VARS: typing.Tuple[typing.Tuple[str, typing.Set[str]], ...] = (
    ("wetdepls", {"WDFLX", "WETDEP"}),
    ("wetdepcv", {"WDFLX", "WETDEP"}),
    ("wetdep", {"WDFLX", "WETDEP"}),
    ("drydep", {"DDFLX", "DRYDEP"}),
    ("grossprod", {"GRPROD", "GROSSPROD"}),
    ("netprod", {"NETPROD", "NPROD"}),
    ("chemloss", {"LOSS", "CHEMLOSS"}),
    ("chemprod", {"GRPROD", "NETPROD", "PROD"}),
    ("colmass", {"COLMD", "MCOL", "ATMCOL"}),
    ("surfconc", {"MASSDEN", "CONC", "SDEN"}),
    ("massden", {"MASSDEN", "CONC"}),
    ("mixrat", {"MASSMR", "MIXR"}),
    ("emis", {"EMFLX", "EMIS", "ANEMFLX", "BIOEMFLX"}),
    ("conc", {"MASSDEN", "CONC"}),
    ("mmr", {"MASSMR"}),
    ("vmr", {"VOLMR", "VMR"}),
    ("bext", {"BEXTK"}),
    ("bsct", {"BSCTK"}),
)

_CURATED_OPTICAL_RE = re.compile(r"^(?P<sp>[a-zA-Z0-9]*?)(?P<kind>aodabs|aod|aot|ssa|asy)(?P<wl>\d+)(?:nm)?$")
_ANGSTROM_RE = re.compile(r"^angstrom(?P<sp>[A-Za-z0-9]+?)?(?:_(?P<w1>\d{3,4})nm(?:_(?P<w2>\d{3,4})nm)?)?$")
_WAVELENGTH_SUFFIX_RE = re.compile(r"_(?P<w1>\d{3,4})nm(?:_(?P<w2>\d{3,4})nm)?$")
_IDX_WAVELENGTH_NUMBER = r"(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?"
_IDX_WAVELENGTH_RE = re.compile(
    rf"(?:^|:)\s*aerosol_wavelength\s*=\s*(?:>=|<=|>|<|=)?\s*"
    rf"(?P<lo>{_IDX_WAVELENGTH_NUMBER})(?:-(?P<hi>{_IDX_WAVELENGTH_NUMBER}))?\s*(?=:|$)"
)
_IDX_WAVELENGTH_BOUNDS_RE = re.compile(
    rf"(?:^|:)\s*aerosol_wavelength\s*>=\s*(?P<lo>{_IDX_WAVELENGTH_NUMBER})"
    rf"\s*,\s*<=\s*(?P<hi>{_IDX_WAVELENGTH_NUMBER})\s*(?=:|$)"
)
_IDX_SIZE_RE = re.compile(r"aerosol_size=(?:<|<=|=)?(?P<sz>[0-9.eE+-]+)")


@dataclass
class _IdxVarPredicate:
    """Translated wgrib2 .idx search predicate for a requested grib2io shortName."""

    raw_name: str
    idx_vars: typing.Set[str] = field(default_factory=set)
    species_terms: typing.Set[str] = field(default_factory=set)
    wavelength_nm: typing.Tuple[float, ...] = field(default_factory=tuple)
    size_cutoff_m: typing.Optional[float] = None
    is_chemistry_or_aerosol: bool = False


def _lookup_code_table_meaning(table_id: str, code: int) -> typing.Optional[str]:
    """Look up a GRIB2 code description from grib2io.tables (supporting PR #276 & v2.5)."""
    try:
        from grib2io import tables as g2_tables

        if hasattr(g2_tables, "resolve_code"):
            defn = g2_tables.resolve_code(table_id, int(code), center=7, local_version=1)
            desc = getattr(defn, "description", None)
            if desc and "unknown" not in desc.lower() and "reserved" not in desc.lower():
                return str(desc)
        val = g2_tables.get_value_from_table(int(code), table_id)
        if isinstance(val, (list, tuple)) and val:
            val = val[0]
        if isinstance(val, str) and val and val.lower() not in {"unknown", "missing", "reserved"}:
            return val
    except Exception:
        pass
    if table_id == "4.233":
        return _AEROSOL_CODE_FALLBACK.get(int(code))
    if table_id == "4.230":
        return _CONSTITUENT_CODE_FALLBACK.get(int(code))
    return None


def _lookup_idx_vars_for_param(disc: int, cat: int, num: int) -> typing.Set[str]:
    """Return all candidate wgrib2 .idx abbreviations for (discipline, category, number)."""
    out = set(_PARAM_TO_IDX_VARS.get((int(disc), int(cat), int(num)), set()))
    try:
        from grib2io import tables as g2_tables

        info = g2_tables.get_varinfo_from_table(int(disc), int(cat), int(num), isNDFD=False)
        if isinstance(info, (list, tuple)) and len(info) >= 3 and info[2]:
            abbr = str(info[2]).strip()
            if abbr and abbr.lower() != "unknown":
                out.add(abbr)
        if hasattr(g2_tables, "resolve_parameter"):
            defn = g2_tables.resolve_parameter(
                int(disc),
                int(cat),
                int(num),
                center=7,
                subcenter=0,
                master_version=2,
                local_version=1,
            )
            abbr2 = getattr(defn, "abbreviation", None)
            if abbr2 and str(abbr2).lower() != "unknown":
                out.add(str(abbr2))
    except Exception:
        pass
    return out


def _add_species_token_terms(species_token: str, target_set: typing.Set[str]):
    """Add NCEP plain-language species descriptions for a PR #276 species token."""
    if not species_token:
        return
    key = species_token.strip().lower()
    if key in _SPECIES_TOKEN_TO_IDX_TERMS:
        target_set.update(_SPECIES_TOKEN_TO_IDX_TERMS[key])
        return
    # Strip trailing 'Dry' if present (e.g. 'DUDry' -> 'du')
    if key.endswith("dry") and key[:-3] in _SPECIES_TOKEN_TO_IDX_TERMS:
        target_set.update(_SPECIES_TOKEN_TO_IDX_TERMS[key[:-3]])
        return
    if len(species_token) >= 2:
        target_set.add(species_token)


def _probe_pr276_shortname_on_message(name: str, pred: _IdxVarPredicate) -> bool:
    """
    Use PR #276's reversible Grib2Message.shortName / VariableIdentity APIs
    (when available in the installed grib2io version) to extract exact GRIB2
    parameter and species codes.
    """
    matched = False

    # 1. VariableIdentity.from_short_name for chem1_... tokens
    if name.startswith("chem1_") and hasattr(grib2io, "VariableIdentity"):
        try:
            ident = grib2io.VariableIdentity.from_short_name(name)
            pred.is_chemistry_or_aerosol = True
            disc = getattr(ident, "discipline", 0)
            cat = getattr(ident, "category", getattr(ident, "parameter_category", getattr(ident, "parameterCategory", None)))
            num = getattr(ident, "parameter", getattr(ident, "parameter_number", getattr(ident, "parameterNumber", None)))
            if cat is not None and num is not None:
                pred.idx_vars.update(_lookup_idx_vars_for_param(int(disc), int(cat), int(num)))
            quals = getattr(ident, "qualifiers", None) or {}
            if isinstance(quals, typing.Mapping):
                aero_code = quals.get("typeOfAerosol", quals.get("aerosol_type", quals.get("aerosol")))
                chem_code = quals.get("constituentType", quals.get("constituent_type", quals.get("constituent")))
            else:
                aero_code = getattr(ident, "typeOfAerosol", getattr(ident, "aerosol_type", None))
                chem_code = getattr(ident, "constituentType", getattr(ident, "constituent_type", None))
            if aero_code is not None:
                meaning = _lookup_code_table_meaning("4.233", int(aero_code))
                if meaning:
                    pred.species_terms.add(meaning)
            if chem_code is not None:
                meaning = _lookup_code_table_meaning("4.230", int(chem_code))
                if meaning:
                    pred.species_terms.add(meaning)
            matched = True
        except Exception:
            pass

    # 2. Reversible Grib2Message.shortName setter probe across NCEP chemistry PDTNs
    sec0 = np.array([1196575042, 0, 0, 2, 0], dtype=np.int64)
    sec1 = np.array([7, 0, 2, 1, 1, 2025, 1, 1, 0, 0, 0, 0, 1], dtype=np.int64)
    for pdtn in (48, 46, 44, 40, 42, 80, 82, 0, 8):
        try:
            probe = Grib2Message(section0=sec0.copy(), section1=sec1.copy(), gdtn=0, pdtn=pdtn, drtn=0)
            probe.shortName = name
            if probe.shortName != name:
                continue
            disc = int(probe.section0[2])
            cat = int(probe.parameterCategory)
            num = int(probe.parameterNumber)
            pred.idx_vars.update(_lookup_idx_vars_for_param(disc, cat, num))
            if cat in (13, 14, 20) or pdtn >= 40:
                pred.is_chemistry_or_aerosol = True
            if hasattr(probe, "typeOfAerosol") and getattr(probe, "typeOfAerosol", None) is not None:
                aero_val = int(getattr(probe.typeOfAerosol, "value", probe.typeOfAerosol))
                if aero_val not in (255, 65535):
                    meaning = _lookup_code_table_meaning("4.233", aero_val)
                    if meaning:
                        pred.species_terms.add(meaning)
            if hasattr(probe, "constituentType") and getattr(probe, "constituentType", None) is not None:
                chem_val = int(getattr(probe.constituentType, "value", probe.constituentType))
                if chem_val not in (255, 65535):
                    meaning = _lookup_code_table_meaning("4.230", chem_val)
                    if meaning:
                        pred.species_terms.add(meaning)
            matched = True
            break
        except Exception:
            continue

    # 3. Standard grib2io.tables.get_metadata_from_shortname lookup
    if not matched:
        try:
            from grib2io import tables as g2_tables

            if hasattr(g2_tables, "get_metadata_from_shortname"):
                entries = g2_tables.get_metadata_from_shortname(name)
                for entry in entries or ():
                    disc = int(entry.get("discipline", 0))
                    cat = int(entry["parameterCategory"])
                    num = int(entry["parameterNumber"])
                    pred.idx_vars.update(_lookup_idx_vars_for_param(disc, cat, num))
                    if cat in (13, 14, 20):
                        pred.is_chemistry_or_aerosol = True
                    matched = True
        except Exception:
            pass

    return matched


@functools.lru_cache(maxsize=512)
def _resolve_idx_query_for_shortname(name: str) -> _IdxVarPredicate:
    """
    Translate a grib2io / PR #276 shortName or chem1_ VariableIdentity token into
    a wgrib2 .idx sidecar predicate (parameter tokens, species descriptions,
    wavelengths, and PM size cutoffs).
    """
    pred = _IdxVarPredicate(raw_name=name)

    if name.startswith("chem1_"):
        pred.is_chemistry_or_aerosol = True

    # NAQFC / NCEP normalized ozone alias (PR #276 normalizes OZCON -> O3)
    if name == "O3":
        pred.idx_vars.update({"O3", "OZCON", "O3MR"})
        pred.species_terms.update({"Ozone", "O3"})
        pred.is_chemistry_or_aerosol = True

    # Layer 1: Introspect installed grib2io / PR #276 tables & reversible Grib2Message
    _probe_pr276_shortname_on_message(name, pred)

    # Layer 2: PR #276 naming grammar (curated optical names, Angstrom, quantity+species)
    m_opt = _CURATED_OPTICAL_RE.match(name)
    if m_opt:
        pred.is_chemistry_or_aerosol = True
        sp_raw = m_opt.group("sp")
        kind = m_opt.group("kind").lower()
        wl = float(m_opt.group("wl"))
        if kind in ("aod", "aot"):
            pred.idx_vars.add("AOTK")
        elif kind == "aodabs":
            pred.idx_vars.add("SCTAOTK")
        elif kind == "ssa":
            pred.idx_vars.add("SSALBK")
        elif kind == "asy":
            pred.idx_vars.add("ASYSFK")
        pred.wavelength_nm = (wl,)
        if not sp_raw:
            pred.species_terms.add("Total Aerosol")
        else:
            _add_species_token_terms(sp_raw, pred.species_terms)
        return pred

    m_ang = _ANGSTROM_RE.match(name)
    if m_ang:
        pred.is_chemistry_or_aerosol = True
        pred.idx_vars.add("AE")
        sp_raw = m_ang.group("sp") or "Total"
        _add_species_token_terms(sp_raw, pred.species_terms)
        w1, w2 = m_ang.group("w1"), m_ang.group("w2")
        if w1 and w2:
            pred.wavelength_nm = (float(w1), float(w2))
        elif w1:
            pred.wavelength_nm = (float(w1),)
        return pred

    # Pre-PR #276 underscore-delimited aerosol shortNames (e.g. AOTK_DustDry_550nm)
    if "_" in name and not name.startswith("chem1_"):
        head = name.split("_", 1)[0]
        if head in {"AOTK", "SSALBK", "ASYSFK", "BEXTK", "BSCTK", "AE", "COLMD", "PMTF", "PMTC"}:
            pred.is_chemistry_or_aerosol = True
            pred.idx_vars.add(head)
            rest = name.split("_", 1)[1]
            m_wl = _WAVELENGTH_SUFFIX_RE.search(name)
            if m_wl:
                w1, w2 = m_wl.group("w1"), m_wl.group("w2")
                pred.wavelength_nm = (float(w1), float(w2)) if w2 else (float(w1),)
                rest = rest[: m_wl.start() - len(head) - 1] if m_wl.start() > len(head) else ""
            if rest:
                _add_species_token_terms(rest.replace("_", ""), pred.species_terms)
            return pred

    # PR #276 Category 20 quantity + species (+ optional PM25/PM10 or _<wl>nm suffix)
    name_work = name
    m_wl = _WAVELENGTH_SUFFIX_RE.search(name_work)
    if m_wl:
        w1, w2 = m_wl.group("w1"), m_wl.group("w2")
        pred.wavelength_nm = (float(w1), float(w2)) if w2 else (float(w1),)
        name_work = name_work[: m_wl.start()]

    name_lower = name_work.lower()
    for prefix, idx_tokens in _QUANTITY_PREFIX_TO_IDX_VARS:
        if name_lower.startswith(prefix) and len(name_work) > len(prefix):
            pred.is_chemistry_or_aerosol = True
            pred.idx_vars.update(idx_tokens)
            sp_part = name_work[len(prefix) :]
            if sp_part.endswith("PM25"):
                pred.size_cutoff_m = 2.5e-6
                sp_part = sp_part[:-4]
            elif sp_part.endswith("PM10"):
                pred.size_cutoff_m = 1.0e-5
                sp_part = sp_part[:-4]
            _add_species_token_terms(sp_part, pred.species_terms)
            break

    return pred


def _attrs_matches_species(attrs_str: str, species_terms: typing.Set[str]) -> bool:
    """
    Boundary-safe check matching wgrib2 `aerosol=<val>` / `chem=<val>` attributes
    against target species names or chemical formulas (preventing 'CO' from matching
    'Carbon Dioxide' or 'NO' from matching 'Carbon Monoxide').
    """
    if not attrs_str or not species_terms:
        return False

    tag_values = []
    for part in attrs_str.split(":"):
        if "=" in part:
            k, v = part.split("=", 1)
            k_low = k.strip().lower()
            if any(tok in k_low for tok in ("aerosol", "chem", "constituent")):
                tag_values.append(v.strip())

    if not tag_values:
        return False

    for val in tag_values:
        val_low = val.lower()
        for term in species_terms:
            t = term.strip()
            if not t:
                continue
            # Short chemical formulas (<= 3 chars, e.g. CO, NO, O3, DU): require exact tag match
            if len(t) <= 3 and t.upper() == t:
                if val.upper() == t.upper():
                    return True
            else:
                if val_low == t.lower():
                    return True
                if re.search(r"\b" + re.escape(t.lower()) + r"\b", val_low):
                    return True
    return False


def _attrs_matches_wavelength(attrs_str: str, wavelength_nm: typing.Tuple[float, ...]) -> typing.Optional[bool]:
    """Compare known wgrib2 wavelength bounds in meters with the requested band in nm."""
    m = _IDX_WAVELENGTH_BOUNDS_RE.search(attrs_str) or _IDX_WAVELENGTH_RE.search(attrs_str)
    if not m or not wavelength_nm:
        return None
    try:
        lo_nm = float(m.group("lo")) * 1.0e9
        hi_nm = float(m.group("hi")) * 1.0e9 if m.group("hi") else lo_nm
    except ValueError:
        return False
    if lo_nm > hi_nm:
        lo_nm, hi_nm = hi_nm, lo_nm
    if len(wavelength_nm) == 1:
        target = wavelength_nm[0]
        return (lo_nm - 2.5) <= target <= (hi_nm + 2.5)
    elif len(wavelength_nm) >= 2:
        w1, w2 = min(wavelength_nm[0], wavelength_nm[1]), max(wavelength_nm[0], wavelength_nm[1])
        return abs(lo_nm - w1) <= 10.0 and abs(hi_nm - w2) <= 10.0
    return False


def _attrs_matches_size_cutoff(attrs_str: str, cutoff_m: float) -> bool:
    """Check whether wgrib2 `aerosol_size=<val>` (in meters) matches PM2.5 / PM10 cutoff."""
    if not attrs_str or cutoff_m is None:
        return False
    m = _IDX_SIZE_RE.search(attrs_str)
    if not m:
        return False
    try:
        val_m = float(m.group("sz"))
    except ValueError:
        return False
    return abs(val_m - cutoff_m) <= 0.08 * cutoff_m


def _match_idx_rows_for_shortname(df: pd.DataFrame, name: str) -> pd.Series:
    """
    Compute a boolean mask over parsed wgrib2 .idx rows for a single requested
    shortName or chem1_ VariableIdentity, using progressive refinement so we
    fetch minimal S3 headers while guaranteeing zero false negatives.
    """
    var_col = df["var"].fillna("")
    attrs_col = df["attrs"].fillna("")
    unmapped_mask = var_col.str.startswith("var")
    chem_tag_mask = attrs_col.str.contains(r"(?:aerosol|chem|chemical|constituent|source)=", case=False, regex=True)

    pred = _resolve_idx_query_for_shortname(name)
    candidate_tokens = {name} | pred.idx_vars
    var_mask = var_col.isin(candidate_tokens)

    # Also include chem=Ozone rows if "O3" was requested
    if name == "O3" and pred.species_terms:
        sp_o3 = attrs_col.apply(lambda a: _attrs_matches_species(a, pred.species_terms))
        var_mask = var_mask | (chem_tag_mask & sp_o3)

    if var_mask.any():
        refined = var_mask
        if pred.is_chemistry_or_aerosol:
            if pred.species_terms:
                sp_mask = attrs_col.apply(lambda a: _attrs_matches_species(a, pred.species_terms))
                if (refined & sp_mask).any():
                    refined = refined & sp_mask
            if pred.wavelength_nm:
                wl_mask = attrs_col.apply(lambda a: _attrs_matches_wavelength(a, pred.wavelength_nm) is not False)
                if (refined & wl_mask).any():
                    refined = refined & wl_mask
            if pred.size_cutoff_m is not None:
                sz_mask = attrs_col.apply(lambda a: _attrs_matches_size_cutoff(a, pred.size_cutoff_m))
                if (refined & sz_mask).any():
                    refined = refined & sz_mask
        return refined | unmapped_mask

    # Legacy substring check (e.g. pre-PR #276 custom names containing raw wgrib2 var)
    substr_mask = var_col.apply(lambda v: bool(v) and len(v) >= 3 and (v in name))
    if substr_mask.any():
        refined = substr_mask
        if pred.species_terms:
            sp_mask = attrs_col.apply(lambda a: _attrs_matches_species(a, pred.species_terms))
            if (refined & sp_mask).any():
                refined = refined & sp_mask
        return refined | unmapped_mask

    # Fallback for chemistry/aerosol variables whose wgrib2 parameter abbreviation
    # differs from built-in tables (e.g. new NCEP Category 20 parameter or chem1_ local)
    if pred.is_chemistry_or_aerosol:
        if pred.species_terms:
            sp_mask = attrs_col.apply(lambda a: _attrs_matches_species(a, pred.species_terms))
            if (chem_tag_mask & sp_mask).any():
                refined = chem_tag_mask & sp_mask
                if pred.wavelength_nm:
                    wl_mask = attrs_col.apply(lambda a: _attrs_matches_wavelength(a, pred.wavelength_nm) is not False)
                    if (refined & wl_mask).any():
                        refined = refined & wl_mask
                if pred.size_cutoff_m is not None:
                    sz_mask = attrs_col.apply(lambda a: _attrs_matches_size_cutoff(a, pred.size_cutoff_m))
                    if (refined & sz_mask).any():
                        refined = refined & sz_mask
                return refined | unmapped_mask
        if chem_tag_mask.any() or unmapped_mask.any():
            return chem_tag_mask | unmapped_mask

    # Non-chemistry absent variable (e.g. 'CAPE' when not in .idx): keep only unmapped varX_Y_Z if any
    if unmapped_mask.any():
        return unmapped_mask
    return pd.Series(False, index=df.index)


def _extract_identity_targets(val: typing.Any) -> typing.Optional[typing.Set[str]]:
    """Extract chem1_ or string variableIdentity targets from a filter value."""
    str_targets = _extract_string_targets(val)
    if str_targets is not None:
        return str_targets
    if hasattr(val, "short_name"):
        return {str(val.short_name)}
    if isinstance(val, (list, tuple, set)):
        items = [getattr(x, "short_name", x) for x in val]
        if items and all(isinstance(x, str) for x in items):
            return set(items)
    return None


def _extract_species_filter_terms(val: typing.Any, table_id: str) -> typing.Optional[typing.Set[str]]:
    """Convert a typeOfAerosol (4.233) or constituentType (4.230) filter into .idx species terms."""
    terms: typing.Set[str] = set()
    int_codes = _extract_int_targets(val)
    if int_codes is not None:
        for code in int_codes:
            meaning = _lookup_code_table_meaning(table_id, code)
            if not meaning:
                return None
            terms.add(meaning)
        return terms or None

    str_vals = _extract_string_targets(val)
    if str_vals is not None:
        for s in str_vals:
            _add_species_token_terms(s, terms)
            terms.add(s)
        return terms or None
    return None


def _prefilter_sidecar_index(
    idx_df: pd.DataFrame,
    filters: typing.Mapping[str, typing.Any],
) -> pd.DataFrame:
    """
    Pre-filter parsed .idx rows using filters and drop_variables prior to
    touching the remote GRIB2 binary object, including PR #276 human chemistry
    names (e.g. aod550, duaod550, O3, emisCO2, colmassDUPM25) and chem1_
    VariableIdentity tokens.
    """
    if idx_df.empty:
        return idx_df

    is_wgrib2 = idx_df["format"].iloc[0] == "wgrib2"
    df = idx_df

    if not filters or not is_wgrib2:
        return df

    # 1. Pre-filter on shortName (supporting meteorological, PR #276 chemistry/aerosol, and chem1_)
    if "shortName" in filters and not df.empty:
        target_vars = _extract_string_targets(filters["shortName"])
        if target_vars is not None:
            combined_mask = pd.Series(False, index=df.index)
            for target_name in target_vars:
                combined_mask = combined_mask | _match_idx_rows_for_shortname(df, target_name)
            df = df[combined_mask]
            if df.empty:
                return df

    # 2. Pre-filter on variableIdentity (chem1_... token or VariableIdentity instance)
    if "variableIdentity" in filters and not df.empty:
        id_targets = _extract_identity_targets(filters["variableIdentity"])
        if id_targets is not None:
            combined_mask = pd.Series(False, index=df.index)
            for tid in id_targets:
                combined_mask = combined_mask | _match_idx_rows_for_shortname(df, tid)
            df = df[combined_mask]
            if df.empty:
                return df

    # 3. Pre-filter on explicit (parameterCategory, parameterNumber) pair
    if "parameterCategory" in filters and "parameterNumber" in filters and not df.empty:
        cats = _extract_int_targets(filters["parameterCategory"])
        nums = _extract_int_targets(filters["parameterNumber"])
        discs = _extract_int_targets(filters.get("discipline", 0)) or {0}
        if cats is not None and nums is not None:
            param_vars: typing.Set[str] = set()
            for d_code in discs:
                for c_code in cats:
                    for n_code in nums:
                        param_vars.update(_lookup_idx_vars_for_param(d_code, c_code, n_code))
            if param_vars:
                unmapped_mask = df["var"].fillna("").str.startswith("var")
                pmask = df["var"].isin(param_vars) | unmapped_mask
                if pmask.any():
                    df = df[pmask]

    # 4. Pre-filter on typeOfAerosol (Table 4.233) or constituentType (Table 4.230)
    for attr_key, table_id in (("typeOfAerosol", "4.233"), ("constituentType", "4.230")):
        if attr_key in filters and not df.empty:
            sp_terms = _extract_species_filter_terms(filters[attr_key], table_id)
            if sp_terms:
                unmapped_mask = df["var"].fillna("").str.startswith("var")
                sp_mask = df["attrs"].fillna("").apply(lambda a: _attrs_matches_species(a, sp_terms))
                if sp_mask.any():
                    df = df[sp_mask | unmapped_mask]

    # 5. Pre-filter on wgrib2 level string if explicitly requested
    if "level" in filters and not df.empty:
        target_levels = _extract_string_targets(filters["level"])
        if target_levels is not None:
            lvl_mask = df["level"].isin(target_levels)
            if lvl_mask.any():
                df = df[lvl_mask]

    # 6. Pre-filter on typeOfFirstFixedSurface when all requested integer codes
    # map unambiguously to wgrib2 level strings
    if "typeOfFirstFixedSurface" in filters and not df.empty:
        surface_codes = _extract_int_targets(filters["typeOfFirstFixedSurface"])
        if surface_codes is not None:
            matches = df["level"].fillna("").apply(lambda lvl: _wgrib2_level_matches_surface_type(lvl, surface_codes))
            if matches.notna().all():
                matched_df = df[matches.astype(bool)]
                if not matched_df.empty:
                    df = matched_df

    return df


@dataclass
class _MessageParseState:
    """Tracks incremental remote header byte-range parsing for one physical GRIB2 message."""

    msg_offset: int
    known_msg_len: typing.Optional[int]
    total_msg_len: typing.Optional[int] = None
    pos: int = 0
    done: bool = False
    # Buffered chunks keyed by relative start offset -> bytes; maintained as contiguous
    # segments or fetched on demand via cat_ranges.
    segments: typing.Dict[int, bytes] = field(default_factory=dict)
    synth_parts: typing.List[bytes] = field(default_factory=list)
    synth_cursor: int = 0
    # List of (synth_sec6_offset, remote_sec6_offset, sec6_len)
    sec6_records: typing.List[typing.Tuple[int, int, int]] = field(default_factory=list)
    # List of (synth_sec7_offset, remote_sec7_offset, sec7_len)
    sec7_records: typing.List[typing.Tuple[int, int, int]] = field(default_factory=list)

    def add_segment(self, rel_start: int, data: bytes):
        if not data:
            return
        # Merge with existing overlapping/adjacent segments
        new_start = rel_start
        new_end = rel_start + len(data)
        buf = bytearray(data)
        for seg_start in sorted(list(self.segments.keys())):
            seg_data = self.segments[seg_start]
            seg_end = seg_start + len(seg_data)
            if seg_end < new_start or seg_start > new_end:
                continue
            merged_start = min(new_start, seg_start)
            merged_end = max(new_end, seg_end)
            merged = bytearray(merged_end - merged_start)
            merged[seg_start - merged_start : seg_end - merged_start] = seg_data
            merged[new_start - merged_start : new_end - merged_start] = buf
            del self.segments[seg_start]
            new_start, new_end, buf = merged_start, merged_end, merged
        self.segments[new_start] = bytes(buf)

    def slice_bytes(self, rel_start: int, length: int) -> typing.Optional[bytes]:
        rel_end = rel_start + length
        for seg_start, seg_data in self.segments.items():
            seg_end = seg_start + len(seg_data)
            if seg_start <= rel_start and rel_end <= seg_end:
                off = rel_start - seg_start
                return seg_data[off : off + length]
        return None

    def available_end_from(self, rel_start: int) -> int:
        for seg_start, seg_data in self.segments.items():
            seg_end = seg_start + len(seg_data)
            if seg_start <= rel_start <= seg_end:
                return seg_end
        return rel_start

    def step(self) -> typing.Optional[typing.Tuple[int, int]]:
        """
        Advance parsing through buffered bytes.
        Returns None when message is complete, or (remote_start, remote_end)
        for the next required byte range if more header bytes are needed.
        """
        if self.done:
            return None

        if self.total_msg_len is None:
            sec0 = self.slice_bytes(0, 16)
            if sec0 is None:
                avail = self.available_end_from(0)
                end = self.known_msg_len if self.known_msg_len is not None else _INITIAL_HEADER_READ_SIZE
                return (self.msg_offset + avail, self.msg_offset + min(max(avail + _INITIAL_HEADER_READ_SIZE, 16), end))
            if sec0[:4] != b"GRIB":
                raise ValueError(f"Invalid GRIB2 indicator magic at byte offset {self.msg_offset}: {sec0[:4]!r}")
            edition = sec0[7]
            if edition != 2:
                raise ValueError(f"Unsupported GRIB edition {edition} at offset {self.msg_offset}; expected 2.")
            self.total_msg_len = struct.unpack(">Q", sec0[8:16])[0]
            if self.known_msg_len is None:
                self.known_msg_len = self.total_msg_len
            self.synth_parts.append(sec0)  # bytes 8:16 will be patched upon completion
            self.synth_cursor = 16
            self.pos = 16

        # Walk sections 1..7 (including repeating submessage groups) up to Section 8 ('7777')
        while self.pos < self.total_msg_len - 4:
            hdr = self.slice_bytes(self.pos, 5)
            if hdr is None:
                avail = self.available_end_from(self.pos)
                fetch_end = min(self.pos + _INITIAL_HEADER_READ_SIZE, self.total_msg_len)
                return (self.msg_offset + avail, self.msg_offset + fetch_end)

            sec_len, sec_num = struct.unpack(">IB", hdr)
            if sec_len < 5 or not (1 <= sec_num <= 7):
                raise ValueError(f"Corrupt GRIB2 section header (num={sec_num}, len={sec_len}) at byte offset {self.msg_offset + self.pos}")

            if sec_num in (1, 2, 3, 4, 5, 6):
                sec_bytes = self.slice_bytes(self.pos, sec_len)
                if sec_bytes is None:
                    avail = self.available_end_from(self.pos)
                    # Fetch through the end of this section plus 4 KiB lookahead for subsequent headers
                    fetch_end = min(self.pos + sec_len + _INITIAL_HEADER_READ_SIZE, self.total_msg_len)
                    return (self.msg_offset + avail, self.msg_offset + fetch_end)

                if sec_num == 6:
                    self.sec6_records.append((self.synth_cursor, self.msg_offset + self.pos, sec_len))
                self.synth_parts.append(sec_bytes)
                self.synth_cursor += sec_len
                self.pos += sec_len

            elif sec_num == 7:
                # Record true remote Section 7 byte range, emit a 5-byte empty Section 7
                # stub into the synthetic header stream, and skip over the remote payload!
                stub_sec7 = struct.pack(">IB", 5, 7)
                self.sec7_records.append((self.synth_cursor, self.msg_offset + self.pos, sec_len))
                self.synth_parts.append(stub_sec7)
                self.synth_cursor += 5
                self.pos += sec_len

        # Append Section 8 ('7777') and patch Section 0 total message length
        self.synth_parts.append(b"7777")
        self.synth_cursor += 4
        sec0_orig = self.synth_parts[0]
        self.synth_parts[0] = sec0_orig[:8] + struct.pack(">Q", self.synth_cursor)
        self.done = True
        self.segments.clear()
        return None


def _build_remote_grib_index_from_offsets(
    fs: typing.Any,
    internal_path: str,
    message_spans: typing.List[typing.Tuple[int, typing.Optional[int]]],
) -> pd.DataFrame:
    """
    Fetch only GRIB2 metadata headers (Sections 0-6) for the given list of
    (msg_offset, msg_length) spans using batched fsspec.cat_ranges calls, parse
    them through grib2io.open(..., _xarray_backend=True), and attach exact remote
    Section 6 / Section 7 byte ranges.
    """
    if not message_spans:
        return pd.DataFrame(columns=["msg", "sectionOffset", "_sec6_range", "_sec7_range"])

    # Deduplicate while preserving physical message order and normalizing to Python int / None
    seen_offsets: typing.Dict[int, typing.Optional[int]] = {}
    for raw_off, raw_len in message_spans:
        off = int(raw_off)
        length = None if pd.isna(raw_len) else int(raw_len)
        if off not in seen_offsets or (seen_offsets[off] is None and length is not None):
            seen_offsets[off] = length
    unique_spans = list(seen_offsets.items())

    # If the final message has unknown length, resolve file size once
    if any(length is None for _, length in unique_spans):
        file_size = int(fs.size(internal_path))
        unique_spans = [(off, (file_size - off) if length is None else length) for off, length in unique_spans]

    states = [_MessageParseState(msg_offset=off, known_msg_len=length) for off, length in unique_spans]

    # Initial batched range request for all matched message headers
    pending = []
    starts = []
    ends = []
    for st in states:
        read_len = min(_INITIAL_HEADER_READ_SIZE, st.known_msg_len)
        if read_len > 0:
            pending.append((st, 0))
            starts.append(st.msg_offset)
            ends.append(st.msg_offset + read_len)

    if starts:
        chunks = fs.cat_ranges([internal_path] * len(starts), starts, ends)
        for (st, rel_start), chunk in zip(pending, chunks):
            st.add_segment(rel_start, chunk)

    # Step state machines; batch any continuation header fetches (e.g. multi-field
    # submessages or large explicit Section 6 bitmaps) into minimal cat_ranges rounds
    while True:
        cont_states = []
        cont_starts = []
        cont_ends = []
        for st in states:
            req = st.step()
            if req is not None:
                r_start, r_end = req
                if r_end <= r_start:
                    raise EOFError(f"Unexpected EOF while reading GRIB2 header at offset {st.msg_offset}")
                cont_states.append((st, r_start - st.msg_offset))
                cont_starts.append(r_start)
                cont_ends.append(r_end)

        if not cont_states:
            break

        chunks = fs.cat_ranges([internal_path] * len(cont_starts), cont_starts, cont_ends)
        for (st, rel_start), chunk in zip(cont_states, chunks):
            if not chunk:
                raise EOFError(f"Empty byte range returned while reading GRIB2 header at offset {st.msg_offset + rel_start}")
            st.add_segment(rel_start, chunk)

    # Assemble synthetic header-only GRIB2 stream and bijective offset lookup maps
    sec6_map: typing.Dict[int, typing.Tuple[int, int]] = {}
    sec7_map: typing.Dict[int, typing.Tuple[int, int, int, int]] = {}
    synth_stream = bytearray()

    for st in states:
        base_offset = len(synth_stream)
        for rel_s6, remote_s6, s6_len in st.sec6_records:
            sec6_map[base_offset + rel_s6] = (remote_s6, s6_len)
        for rel_s7, remote_s7, s7_len in st.sec7_records:
            sec7_map[base_offset + rel_s7] = (remote_s7, s7_len, st.msg_offset, int(st.total_msg_len))
        for part in st.synth_parts:
            synth_stream.extend(part)

    # Parse headers natively via grib2io.open on a tiny temporary file so mmap/fileno,
    # NDFD local sections, aerosol tables, and submessages behave identically to local files.
    tmp_fd, tmp_path = tempfile.mkstemp(suffix=".grib2")
    try:
        with os.fdopen(tmp_fd, "wb") as tmp_fh:
            tmp_fh.write(synth_stream)
        with grib2io.open(tmp_path, save_index=False, _xarray_backend=True) as f:
            file_index = pd.DataFrame(f._index).assign(msg=grib2io.msgs_from_index(f._index))
    finally:
        try:
            os.remove(tmp_path)
        except OSError:
            pass

    if file_index.empty:
        file_index["_sec6_range"] = pd.Series(dtype=object)
        file_index["_sec7_range"] = pd.Series(dtype=object)
        return file_index

    # Remap synthetic offsets back to true remote S3 byte ranges and restore Section 0 total length
    remapped_sec_offsets = []
    sec6_ranges = []
    sec7_ranges = []

    for _, row in file_index.iterrows():
        orig_sec_off = row["sectionOffset"]
        synth_s7 = int(orig_sec_off[7])
        remote_s7, s7_len, remote_msg_off, orig_total_len = sec7_map[synth_s7]

        # Restore original total message length in Grib2Message.section0
        msg = row["msg"]
        sec0_copy = np.array(msg.section0, copy=True)
        sec0_copy[-1] = orig_total_len
        msg.section0 = sec0_copy

        synth_s6_raw = orig_sec_off[6]
        if pd.isna(synth_s6_raw):
            remote_s6 = None
            s6_range = None
        else:
            remote_s6, s6_len = sec6_map[int(synth_s6_raw)]
            s6_range = (remote_s6, s6_len)

        if isinstance(orig_sec_off, dict):
            new_sec_off = dict(orig_sec_off)
            new_sec_off[6] = remote_s6
            new_sec_off[7] = remote_s7
        elif isinstance(orig_sec_off, tuple):
            tmp_list = list(orig_sec_off)
            tmp_list[6] = remote_s6
            tmp_list[7] = remote_s7
            new_sec_off = tuple(tmp_list)
        else:
            new_sec_off = list(orig_sec_off)
            new_sec_off[6] = remote_s6
            new_sec_off[7] = remote_s7

        remapped_sec_offsets.append(new_sec_off)
        sec6_ranges.append(s6_range)
        sec7_ranges.append((remote_s7, s7_len))

    file_index = file_index.copy()
    file_index["sectionOffset"] = remapped_sec_offsets
    file_index["_sec6_range"] = sec6_ranges
    file_index["_sec7_range"] = sec7_ranges
    return file_index


def _scan_remote_message_offsets_without_idx(
    fs: typing.Any,
    internal_path: str,
) -> typing.List[typing.Tuple[int, int]]:
    """
    Fallback header stepper when no .idx sidecar exists on remote storage.
    Jumps from message to message reading only 16-byte GRIB2 Section 0 headers.
    """
    file_size = fs.size(internal_path)
    spans: typing.List[typing.Tuple[int, int]] = []
    offset = 0

    while offset + 16 <= file_size:
        sec0 = fs.cat_file(internal_path, start=offset, end=min(offset + 64, file_size))
        grib_pos = sec0.find(b"GRIB")
        if grib_pos < 0:
            if offset + 64 >= file_size:
                break
            # Match the native scanner's tolerance for padding between messages.
            sec0 = fs.cat_file(internal_path, start=offset + 61, end=min(offset + 2047 + 4, file_size))
            grib_pos = sec0.find(b"GRIB")
            if grib_pos < 0:
                break
            grib_pos += 61
        if grib_pos > 0:
            offset += grib_pos
            if offset + 16 > file_size:
                break
            sec0 = fs.cat_file(internal_path, start=offset, end=offset + 16)
        else:
            sec0 = sec0[:16]

        if len(sec0) < 16:
            break
        msg_len = struct.unpack(">Q", sec0[8:16])[0]
        if msg_len < 20:
            raise ValueError(f"Invalid GRIB2 message length {msg_len} at offset {offset}")
        spans.append((offset, msg_len))
        offset += msg_len

    return spans


def _open_remote_grib_index(
    filename: typing.Any,
    *,
    filters: typing.Optional[typing.Mapping[str, typing.Any]] = None,
    storage_options: typing.Optional[typing.Mapping[str, typing.Any]] = None,
    index_path: typing.Optional[str] = None,
    use_index: bool = True,
) -> typing.Tuple[pd.DataFrame, str, typing.Optional[typing.Dict[str, typing.Any]]]:
    """Resolve a remote source and fetch headers for the matching inventory rows."""
    filters = filters or {}

    fs, internal_path, canonical_uri, resolved_opts = _resolve_fsspec_target(filename, storage_options)

    idx_text = None
    if use_index or index_path is not None:
        idx_text = _read_sidecar_index_text(fs, internal_path, index_path=index_path, storage_options=resolved_opts)

    if idx_text is not None:
        idx_df = _parse_sidecar_index(idx_text)
        filtered_idx = _prefilter_sidecar_index(idx_df, filters)
        if filtered_idx.empty:
            empty_df = pd.DataFrame(columns=["msg", "sectionOffset", "_sec6_range", "_sec7_range"])
            return empty_df, canonical_uri, resolved_opts
        spans = list(zip(filtered_idx["offset"].tolist(), filtered_idx["length"].tolist()))
    else:
        logger.info(
            "No sidecar .idx/.index file found for %s; scanning remote GRIB2 Section 0 headers.",
            canonical_uri,
        )
        spans = _scan_remote_message_offsets_without_idx(fs, internal_path)

    file_index = _build_remote_grib_index_from_offsets(fs, internal_path, spans)
    return file_index, canonical_uri, resolved_opts


def _read_remote_records(
    filename: str,
    storage_options: dict,
    index: pd.DataFrame,
    array_field: np.ndarray,
    has_non_geo_slicer: bool,
    decode_lock: typing.Any = None,
):
    """
    Batch-fetch all required GRIB2 Section 6/7 byte ranges concurrently via
    fsspec.cat_ranges and decode each message from an in-memory BytesIO buffer.
    """
    fs, internal_path, _, _ = _resolve_fsspec_target(filename, storage_options)

    rows = [row for _, row in index.iterrows()]
    if not rows:
        return array_field

    starts: typing.List[int] = []
    ends: typing.List[int] = []
    fetch_plan = []

    for row in rows:
        s7_off, s7_len = row["_sec7_range"]
        s6_range = row["_sec6_range"]
        payload_index = len(starts)
        if s6_range is None:
            starts.append(s7_off)
            ends.append(s7_off + s7_len)
            fetch_plan.append(("s7_only", payload_index, 0))
            continue

        s6_off, s6_len = s6_range
        starts.append(s6_off)
        if s6_off + s6_len == s7_off:
            ends.append(s7_off + s7_len)
            fetch_plan.append(("merged", payload_index, s6_len))
        else:
            ends.append(s6_off + s6_len)
            starts.append(s7_off)
            ends.append(s7_off + s7_len)
            fetch_plan.append(("split", payload_index, payload_index + 1))

    # Single concurrent range batch (unlocked for parallel Dask streaming)
    payloads = fs.cat_ranges([internal_path] * len(starts), starts, ends)

    def _decode_all():
        nonlocal array_field
        for row, plan in zip(rows, fetch_plan):
            mode, a, b = plan
            if mode == "s7_only":
                buf = io.BytesIO(payloads[a])
                values = _data(buf, row.msg, None, 0)
            elif mode == "merged":
                buf = io.BytesIO(payloads[a])
                values = _data(buf, row.msg, 0, b)
            else:
                s6_bytes = payloads[a]
                s7_bytes = payloads[b]
                buf = io.BytesIO(s6_bytes + s7_bytes)
                values = _data(buf, row.msg, 0, len(s6_bytes))

            if has_non_geo_slicer:
                array_field[row.miloc] = values
            else:
                array_field = values

    if decode_lock is not None:
        with decode_lock:
            _decode_all()
    else:
        _decode_all()

    return array_field
