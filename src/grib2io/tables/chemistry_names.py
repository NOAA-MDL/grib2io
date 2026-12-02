"""Human-readable chemistry names derived from NCEP and WMO GRIB tables."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from functools import lru_cache
import re
import unicodedata
from types import MappingProxyType

from ._eccodes_chemistry_names import ECODES_CHEMISTRY_NAMES, ECODES_CHEMISTRY_SOURCE
from ._ncep_aerosol_names import (
    NCEP_AEROSOL_NAMES,
    NCEP_AEROSOL_RESERVED,
    NCEP_AEROSOL_SOURCE,
    NCEP_SOURCE_SINK_NAMES,
    NCEP_SOURCE_SINK_RESERVED,
    NCEP_SOURCE_SINK_SOURCE,
)
from .parameter_registry import resolve_code


@dataclass(frozen=True)
class ChemistryName:
    """A readable name and the definition that supports it."""

    short_name: str | None
    name: str | None
    source: str | None
    status: str
    selectors: Mapping[str, int]
    chem_id: int | None = None


_SELECTOR_TABLES = {
    "constituentType": "4.230",
    "typeOfAerosol": "4.233",
    "sourceSinkIndicator": "4.238",
    "typeOfIntervalForAerosolSize": "4.91",
    "typeOfIntervalForAerosolWavelength": "4.91",
    "typeOfDistributionFunction": "4.240",
}
_SELECTOR_KEY_ALIASES = {"typeOfSizeInterval": "typeOfIntervalForAerosolSize"}
NCEP_QUANTITY_PREFIX = {
    0: "conc",
    1: "colmass",
    2: "mmr",
    3: "e",
    4: "netprod",
    5: "prod_emis",
    6: "surface_drydep",
    7: "wetdep",
    8: "reemis",
    9: "wetdep_ls",
    10: "wetdep_conv",
    11: "sedim",
    12: "drydep",
    13: "hydro_transfer",
    14: "sulfur_transfer",
    15: "depvel",
    16: "mmr_dry",
    17: "mmr_wet",
    18: "ph",
    19: "oh_loss",
    20: "photolysis",
    21: "emispot",
    50: "amount",
    51: "molconc",
    52: "vmr",
    53: "grossprod",
    54: "grossloss",
    55: "sflux",
    56: "amount_change",
    57: "annual_burden",
    58: "annual_loss",
    59: "numconc",
    60: "numconc_mass",
    61: "maxconc",
    62: "conc_height",
    63: "layer_avg_conc",
    64: "molefrac_dry",
    65: "molefrac_wet",
    66: "scav_incloud",
    67: "scav_belowcloud",
    68: "precip_release",
    69: "scav_ls_incloud",
    70: "scav_ls_belowcloud",
    71: "release_ls",
    72: "scav_conv_incloud",
    73: "scav_conv_belowcloud",
    74: "release_conv",
    75: "wildfire_emis",
    76: "emis_rate",
    77: "surface_emis",
    78: "eastward_flux",
    79: "northward_flux",
    80: "flux_div",
    81: "net_source",
    82: "sink",
    83: "source",
    84: "col_vmr",
    100: "surface_area",
    102: "aod",
    103: "ssa",
    104: "asy",
    105: "ext",
    106: "abs",
    111: "angstrom",
    112: "aodabs",
}

# Compact quantity tokens for the generic NCEP chemistry naming pattern.
NCEP_QUANTITY_NAME = {
    0: "conc",
    1: "colmass",
    2: "mmr",
    3: "emis",
    4: "netprod",
    5: "netprodemis",
    6: "drydep",
    7: "wetdep",
    8: "reemis",
    9: "wetdepLS",
    10: "wetdepConv",
    11: "sedim",
    12: "drydepFlux",
    13: "hydrophilicTransfer",
    14: "sulfurTransfer",
    15: "depvel",
    16: "mmrDry",
    17: "mmrWet",
    18: "pH",
    19: "ohloss",
    20: "photolysis",
    21: "emispot",
    50: "amount",
    51: "molconc",
    52: "vmr",
    53: "grossprod",
    54: "grossloss",
    55: "sflux",
    56: "amountChange",
    57: "annualBurden",
    58: "annualLoss",
    59: "numconc",
    60: "numconcMass",
    61: "maxconc",
    62: "concHeight",
    63: "layerAvgConc",
    64: "molefracDry",
    65: "molefracWet",
    66: "scavInCloud",
    67: "scavBelowCloud",
    68: "precipRelease",
    69: "scavLSInCloud",
    70: "scavLSBelowCloud",
    71: "releaseLS",
    72: "scavConvInCloud",
    73: "scavConvBelowCloud",
    74: "releaseConv",
    75: "wildfireEmis",
    76: "emisRate",
    77: "surfaceEmis",
    78: "eastwardFlux",
    79: "northwardFlux",
    80: "fluxDiv",
    81: "netSource",
    82: "sink",
    83: "source",
    84: "colVMR",
    100: "surfaceArea",
    102: "aod",
    103: "ssa",
    104: "asy",
    105: "ext",
    106: "abs",
    111: "angstrom",
    112: "aodabs",
}


def _readable_slug(name):
    value = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode("ascii")
    value = value.lower().replace("&", " and ")
    return re.sub(r"[^a-z0-9]+", "_", value).strip("_")


def _chemical_formula_slug(formula):
    token = str(formula).replace("*", "_rad")
    token = token.replace("+", "plus").replace("−", "minus").replace("-", "_")
    return re.sub(r"[^A-Za-z0-9]+", "_", token).strip("_")


def _chemical_name_key(name):
    value = unicodedata.normalize("NFKD", str(name)).encode("ascii", "ignore").decode("ascii")
    value = value.split("(", 1)[0].lower().replace("vapour", "vapor").replace("sulphur", "sulfur")
    return re.sub(r"[^a-z0-9]+", "", value)


def _aerosol_name_slug(name):
    """Compress common NCEP aerosol phrases while retaining table qualifiers."""
    value = _readable_slug(name)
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
    return value


def ncep_aerosol_short_name(code):
    """Return a compact NCEP aerosol name, disambiguated by code if needed."""
    names = dict(NCEP_AEROSOL_NAMES)
    name = names.get(code)
    if name is None:
        return None
    alias = _aerosol_name_slug(name)
    duplicates = [other for other, desc in NCEP_AEROSOL_NAMES if _aerosol_name_slug(desc) == alias]
    if len(duplicates) > 1:
        alias = f"{alias}_a{code}"
    return "aer_" + alias


def ncep_quantity_prefix(code, abbreviation, *, aerosol=False):
    """Return a stable readable quantity token for NCEP category 20."""
    prefix = NCEP_QUANTITY_PREFIX.get(code, _readable_slug(abbreviation).lower() or f"p{code}")
    return "aer_" + prefix if aerosol else prefix


def ncep_aerosol_product_token(code):
    """Return a readable, concise species token from the current NCEP table text."""
    name = dict(NCEP_AEROSOL_NAMES).get(int(code), "")
    value = _readable_slug(name)
    compound_tokens = (
        ("chlorine_nitrate", "ClNO3"),
        ("bromine_nitrate", "BrNO3"),
        ("peroxyacetyl_nitrate", "PAN"),
        ("methyl_peroxy_nitrate", "CH3O2NO2"),
        ("organic_nitrates", "OrgNO3"),
        ("peroxyacyl_nitrates", "PANs"),
    )
    for phrase, token in compound_tokens:
        if phrase in value:
            return token
    if "σ" in name or ("singlet" in value and "sigma" in value):
        return "O2SingletSigma"
    if "δ" in name or ("singlet" in value and "delta" in value):
        return "O2SingletDelta"
    if "biogenic_secondary_organic_aerosol" in value:
        return "SOAbio"
    if "anthropogenic_secondary_organic_aerosol" in value:
        return "SOAanthro"
    if "primary_particulate_organic_matter" in value:
        return "PrimaryOC"
    if "secondary_particulate_organic_matter" in value:
        return "SecondaryOC"
    if "black_carbon" in value:
        token = "BC"
    elif "particulate_organic_matter" in value or "organic_carbon" in value:
        token = "OC"
    elif "sea_salt" in value:
        token = "SS"
    elif "sulfate" in value:
        token = "SO4"
    elif "nitrate" in value:
        token = "NO3"
    elif "ammonium" in value:
        token = "NH4"
    elif "dust" in value:
        token = "DU"
    elif "total_aerosol" in value:
        token = "Total"
    else:
        token = re.sub(r"[^A-Za-z0-9]", "", name.title()) or f"aer{code}"
    if "hydrophilic" in value:
        token += "Hydrophilic"
    elif "hydrophobic" in value:
        token += "Hydrophobic"
    elif "wet" in value:
        token += "Wet"
    # Several NCEP aerosol definitions share a base chemical token. Retain the
    # table qualifier needed to keep those distinct and reversible.
    if int(code) == 10:
        token += "Cation"
    elif int(code) == 62003:
        token += "Dry"
    elif int(code) == 13:
        token += "Radical"
    elif int(code) == 62004:
        token += "Dry"
    elif int(code) == 22:
        token += "Anion"
    elif int(code) == 62006:
        token += "Dry"
    elif int(code) in {62022, 62023}:
        token += "A" if int(code) == 62022 else "B"
    return token


def ncep_quantity_species_name(code, species, abbreviation=""):
    """Build the compact quantity+species fallback used for NCEP chemistry."""
    quantity = NCEP_QUANTITY_NAME.get(int(code), _readable_slug(abbreviation) or f"p{code}")
    return f"{quantity}{species}"


@lru_cache(maxsize=None)
def ncep_chemical_product_token(code):
    """Normalize common ionic formula suffixes for compact public names."""

    def normalize(value):
        return {
            "NH4plus": "NH4",
            "NO3minus": "NO3",
            "SO4minus2": "SO4",
            "OHminus": "OH",
            "H3Oplus": "H3O",
            "CO3minus2": "CO3",
        }.get(value, value)

    token = ncep_chemical_short_name(code)
    if token is None:
        return None
    token = normalize(token)
    if token in {"reserved", "aerosol_high_absorption"}:
        return f"{token}c{code}"
    return token


def ncep_chemical_codes_for_short_name(short_name):
    """Return NCEP 4.230 codes for a short name derived from its formula."""
    from . import get_table

    entries = get_table("4.230")
    return tuple(int(code) for code in entries if str(code).isdigit() and ncep_chemical_short_name(code) == short_name)


def ncep_chemical_short_name(code):
    """Return the NCEP-formula name, disambiguated only for duplicate formulas."""
    from . import get_table

    entries = get_table("4.230")
    definition = entries.get(str(code))
    if not definition or len(definition) < 2 or not definition[1]:
        return None
    ec_name = ncep_ec_species_short_name(code, definition[0])
    if ec_name:
        return ec_name
    if str(definition[1]).strip().lower() in {"unknown", "none", "not applicable"}:
        return _readable_slug(definition[0])
    alias = _chemical_formula_slug(definition[1])
    duplicates = [
        other_code
        for other_code, other in entries.items()
        if str(other_code).isdigit() and len(other) > 1 and _chemical_formula_slug(other[1]) == alias
    ]
    return f"{alias}_c{code}" if len(duplicates) > 1 else alias


def ncep_ec_species_short_name(code, ncep_name):
    """Return an ecCodes species name only when its description still matches NCEP."""
    try:
        constituent = int(code)
    except (TypeError, ValueError):
        return ""
    key = _chemical_name_key(ncep_name)
    matches = [
        record
        for record in ECODES_CHEMISTRY_NAMES
        if record["selectors"] == {"constituentType": constituent} and _chemical_name_key(record["name"]) == key
    ]
    return matches[0]["short_name"] if len(matches) == 1 else ""


def ncep_aerosol_codes_for_short_name(short_name):
    """Return NCEP aerosol codes whose curated short name matches exactly."""
    matches = []
    for code, name in NCEP_AEROSOL_NAMES:
        alias = ncep_aerosol_short_name(code)
        if alias == short_name:
            matches.append(code)
    return tuple(matches)


def resolve_source_sink_description(code, *, center=None, subcenter=None, master_version=None, local_version=None):
    """Resolve source/sink text from NCEP or the requested WMO snapshot."""
    if center == 7:
        descriptions = dict(NCEP_SOURCE_SINK_NAMES)
        if code in descriptions:
            return descriptions[code], NCEP_SOURCE_SINK_SOURCE, "defined"
        if any(start <= code <= end for start, end in NCEP_SOURCE_SINK_RESERVED):
            return None, NCEP_SOURCE_SINK_SOURCE, "reserved"
    result = resolve_code("4.238", code, center=center, subcenter=subcenter, master_version=master_version, local_version=local_version)
    return result.description, result.provenance, result.status


def _validated_selectors(selectors):
    from numbers import Integral

    if not isinstance(selectors, Mapping) or not selectors:
        raise ValueError("selectors must be a nonempty mapping of GRIB keys to integer values.")
    result = {}
    for key, value in selectors.items():
        if not isinstance(key, str):
            raise ValueError("Selector names must be strings.")
        key = _SELECTOR_KEY_ALIASES.get(key, key)
        if key not in _SELECTOR_TABLES and key not in {
            "scaleFactorOfFirstSize",
            "scaledValueOfFirstSize",
            "scaleFactorOfSecondSize",
            "scaledValueOfSecondSize",
            "scaleFactorOfFirstWavelength",
            "scaledValueOfFirstWavelength",
            "scaleFactorOfSecondWavelength",
            "scaledValueOfSecondWavelength",
        }:
            raise ValueError(f"Unsupported chemistry selector {key!r}.")
        if isinstance(value, bool) or not isinstance(value, Integral):
            raise ValueError(f"Selector {key!r} must have an integer GRIB value.")
        if key in result:
            raise ValueError(f"Duplicate selector {key!r}.")
        result[key] = int(value)
    return result


def _table_name(selectors, *, center, subcenter, master_version, local_version):
    if len(selectors) != 1:
        return None
    selector, code = next(iter(selectors.items()))
    table = _SELECTOR_TABLES.get(selector)
    if table is None:
        return None
    ncep_names = dict(NCEP_AEROSOL_NAMES)
    if selector == "typeOfAerosol" and center == 7 and code not in ncep_names and any(start <= code <= end for start, end in NCEP_AEROSOL_RESERVED):
        return ChemistryName(None, None, NCEP_AEROSOL_SOURCE, "reserved", MappingProxyType(dict(selectors)))
    if selector == "typeOfAerosol" and center == 7 and code in ncep_names:
        name = ncep_names[code]
        return ChemistryName(ncep_aerosol_short_name(code), name, NCEP_AEROSOL_SOURCE, "defined", MappingProxyType(dict(selectors)))
    result = resolve_code(table, code, center=center, subcenter=subcenter, master_version=master_version, local_version=local_version)
    if result.status not in {"defined", "version-unverified"}:
        return ChemistryName(None, None, result.provenance, result.status, MappingProxyType(dict(selectors)))
    name = result.description
    source = result.provenance
    if result.status == "version-unverified":
        from . import get_table

        entry = get_table(table).get(str(code))
        if not entry or not isinstance(entry, (tuple, list)):
            return ChemistryName(None, None, result.provenance, result.status, MappingProxyType(dict(selectors)))
        name = entry[0]
        source = f"NCEP/WMO Code Table {table} (current bundled definition)"
    if selector == "constituentType":
        short_name = ncep_chemical_short_name(code) or _readable_slug(name)
    else:
        short_name = _aerosol_name_slug(name) if selector == "typeOfAerosol" else _readable_slug(name)
    if selector == "typeOfAerosol":
        short_name = "aer_" + short_name
    return ChemistryName(short_name, name, source, "defined", MappingProxyType(dict(selectors)))


def _ecode_name(selectors):
    matches = [record for record in ECODES_CHEMISTRY_NAMES if all(selectors.get(key) == value for key, value in record["selectors"].items())]
    if not matches:
        return None
    specificity = max(len(record["selectors"]) for record in matches)
    matches = [record for record in matches if len(record["selectors"]) == specificity]
    unique = {(record["short_name"], record["name"], record["chem_id"]) for record in matches}
    if len(unique) != 1:
        return ChemistryName(None, None, ECODES_CHEMISTRY_SOURCE, "ambiguous", MappingProxyType({}))
    short_name, name, chem_id = next(iter(unique))
    matching_record = matches[0]
    return ChemistryName(short_name, name, ECODES_CHEMISTRY_SOURCE, "defined", MappingProxyType(dict(matching_record["selectors"])), chem_id)


def resolve_chemistry_name(selectors, *, center=None, subcenter=None, master_version=None, local_version=None):
    """Resolve a human concept from a set of GRIB selectors.

    Names are derived from NCEP/WMO GRIB table descriptions and chemical
    formulae. Local, missing, reserved, and unknown codes retain their status.
    """
    selectors = _validated_selectors(selectors)
    exact = _ecode_name(selectors)
    if exact is not None:
        return exact
    result = _table_name(selectors, center=center, subcenter=subcenter, master_version=master_version, local_version=local_version)
    if result is None:
        primary = next(
            (key for key in ("constituentType", "typeOfAerosol", "sourceSinkIndicator", "typeOfDistributionFunction") if key in selectors), None
        )
        if primary is not None:
            result = _table_name(
                {primary: selectors[primary]}, center=center, subcenter=subcenter, master_version=master_version, local_version=local_version
            )
    return result or ChemistryName(None, None, None, "unmapped", MappingProxyType(dict(selectors)))
