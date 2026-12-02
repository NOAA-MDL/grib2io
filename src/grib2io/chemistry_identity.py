"""Lossless primitives for versioned chemistry variable identities.

The encoding is independent of table descriptions and insertion order. Message
normalization and public selection integration are separate, still-pending work.
"""

from __future__ import annotations

import base64
from dataclasses import dataclass
import json
from numbers import Integral


def scaled_decimal(scale, value):
    """Represent GRIB's value * 10**(-scale) exactly, including missing fields."""

    def integer_or_none(number):
        if number is None:
            return None
        if isinstance(number, bool) or not isinstance(number, Integral):
            raise ValueError("A scaled decimal requires integer or missing fields.")
        return int(number)

    scale, value = integer_or_none(scale), integer_or_none(value)
    if scale is None or value is None:
        return ["missing", scale, value]
    if value == 0:
        return ["decimal", 0, 0]
    while value % 10 == 0:
        value //= 10
        scale -= 1
    return ["decimal", value, scale]


def _scaled_grib_field(scale, value):
    """Normalize a signed GRIB scale/value pair while retaining missing bits."""
    if scale in (255, -127, -1) or value in (4294967295, -2147483647, -1):
        return ["raw-missing", scale, value]
    return scaled_decimal(scale, value)


def _decimal_label(value):
    text = format(value.normalize(), "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text.replace(".", "p") or "0"


def _normalize(value):
    if value is None or isinstance(value, (str, bool)):
        return value
    if isinstance(value, Integral):
        return int(value)
    if isinstance(value, (list, tuple)):
        return [_normalize(item) for item in value]
    if isinstance(value, dict):
        if not all(isinstance(key, str) for key in value):
            raise ValueError("Identity field names must be strings.")
        return {key: _normalize(item) for key, item in value.items()}
    raise ValueError("Identity fields must contain only strings, integers, booleans, lists, mappings, or null.")


# Stable field numbers are part of the experimental v1 wire format. Append new
# entries; never reorder or reuse a number once names have been published.
_FIELD_NAMES = (
    "parameter",
    "parameter_context",
    "qualifier_context",
    "template",
    "constituentType",
    "typeOfAerosol",
    "sourceSinkIndicator",
    "typeOfIntervalForAerosolSize",
    "typeOfIntervalForAerosolWavelength",
    "typeOfFirstFixedSurface",
    "typeOfSecondFixedSurface",
    "numberOfDistributionModes",
    "distributionModeNumber",
    "typeOfDistributionFunction",
    "typeOfDerivedForecast",
    "percentileValue",
    "typeOfProbability",
    "FirstSize",
    "SecondSize",
    "FirstWavelength",
    "SecondWavelength",
    "ThresholdLowerLimit",
    "ThresholdUpperLimit",
    "distributionParameters",
    "statistical_operations",
    "typeOfGeneratingProcess",
    "statisticalProcess",
    "typeOfStatisticalProcessing",
    "numberOfDataPointsForSpatialProcessing",
    "identity_status",
    "unresolved_template_fields",
)
_FIELD_IDS = {name: index for index, name in enumerate(_FIELD_NAMES)}


def _varint(value):
    out = bytearray()
    while value >= 128:
        out.append((value & 127) | 128)
        value >>= 7
    out.append(value)
    return bytes(out)


def _wire_encode(value):
    if value is None:
        return b"\x00"
    if value is False:
        return b"\x01"
    if value is True:
        return b"\x02"
    if isinstance(value, int):
        return b"\x03" + _varint(2 * value if value >= 0 else -2 * value - 1)
    if isinstance(value, str):
        if value == "decimal":
            return b"\x08"
        if value == "raw-missing":
            return b"\x09"
        data = value.encode("utf-8")
        return b"\x04" + _varint(len(data)) + data
    if isinstance(value, list):
        return b"\x05" + _varint(len(value)) + b"".join(_wire_encode(item) for item in value)
    if isinstance(value, dict):
        entries = []
        for key in sorted(value):
            encoded_key = b"\x07" + _varint(_FIELD_IDS[key]) if key in _FIELD_IDS else _wire_encode(key)
            entries.append(encoded_key + _wire_encode(value[key]))
        return b"\x06" + _varint(len(entries)) + b"".join(entries)
    raise ValueError("Unsupported identity value.")


def _wire_decode(data):
    position = 0

    def read_int():
        nonlocal position
        value = shift = 0
        while True:
            if position >= len(data) or shift > 4096:
                raise ValueError("Invalid identity integer.")
            byte = data[position]
            position += 1
            value |= (byte & 127) << shift
            if byte < 128:
                return value
            shift += 7

    def read(depth=0):
        nonlocal position
        if position >= len(data) or depth > 100:
            raise ValueError("Invalid identity encoding.")
        tag = data[position]
        position += 1
        if tag == 0:
            return None
        if tag == 1:
            return False
        if tag == 2:
            return True
        if tag == 3:
            value = read_int()
            return value // 2 if value % 2 == 0 else -(value // 2) - 1
        if tag == 4:
            length = read_int()
            end = position + length
            if end > len(data):
                raise ValueError("Truncated identity string.")
            value = data[position:end].decode("utf-8")
            position = end
            return value
        if tag == 5:
            return [read(depth + 1) for _ in range(read_int())]
        if tag == 6:
            result = {}
            for _ in range(read_int()):
                key = read(depth + 1)
                if not isinstance(key, str) or key in result:
                    raise ValueError("Invalid or duplicate identity field.")
                result[key] = read(depth + 1)
            return result
        if tag == 7:
            index = read_int()
            if index >= len(_FIELD_NAMES):
                raise ValueError("Unknown identity field number.")
            return _FIELD_NAMES[index]
        if tag == 8:
            return "decimal"
        if tag == 9:
            return "raw-missing"
        raise ValueError("Unknown identity encoding tag.")

    value = read()
    if position != len(data):
        raise ValueError("Trailing identity data.")
    return value


@dataclass(frozen=True)
class VariableIdentity:
    """An immutable identity with a reversible, xarray-safe canonical name."""

    _json: str

    @classmethod
    def from_mapping(cls, mapping):
        if not isinstance(mapping, dict):
            raise ValueError("A variable identity must be a mapping.")
        return cls(json.dumps(_normalize(mapping), sort_keys=True, separators=(",", ":"), ensure_ascii=True))

    @property
    def short_name(self):
        encoded = base64.b32encode(_wire_encode(self.as_mapping())).decode("ascii").rstrip("=").lower()
        return "chem1_" + encoded

    @classmethod
    def from_short_name(cls, name):
        if not isinstance(name, str) or not name.startswith("chem1_"):
            raise ValueError("Not a chemistry identity name.")
        encoded = name[6:]
        try:
            decoded = base64.b32decode(encoded.upper() + "=" * (-len(encoded) % 8), casefold=False)
            result = cls.from_mapping(_wire_decode(decoded))
        except (ValueError, UnicodeError, TypeError) as exc:
            raise ValueError("Invalid chemistry identity name.") from exc
        if result.short_name != name:
            raise ValueError("Noncanonical chemistry identity name.")
        return result

    def as_mapping(self):
        return json.loads(self._json)


def identity_from_message(message):
    """Build a conservative identity for a supported chemistry/aerosol layout.

    Table versions and template numbers are retained until semantic equivalence
    between versions or layouts has been independently established.
    """
    from . import templates

    discipline, category, parameter = (int(message.section0[2]), int(message.section4[2]), int(message.section4[3]))
    center, subcenter, master, local = (int(value) for value in message.section1[:4])
    local_parameter = any(192 <= code <= 254 for code in (discipline, category, parameter))
    context = [master, center, subcenter, local] if local_parameter else [master]
    fields = {
        "parameter": [discipline, category, parameter],
        "parameter_context": context,
        "template": int(message.pdtn),
    }

    supported = {0, 1, 2, 5, 6, 8, 9, 10, 11, 12, 15, 40, 41, 42, 43, 44, 45, 46, 47, 48, 49, 50, 58, 67, 76, 77, 78, 79, 80, 81, 82, 83, 84, 85}
    if int(message.pdtn) not in supported:
        fields["identity_status"] = "unresolved"
        fields["unresolved_template_fields"] = [int(value) for value in message.section4[2:]]
        return VariableIdentity.from_mapping(fields)

    available = message.__dataclass_fields__

    def code(name):
        value = getattr(message, name)
        return int(value.value if isinstance(value, templates.Grib2Metadata) else value)

    for name in (
        "constituentType",
        "typeOfAerosol",
        "sourceSinkIndicator",
        "typeOfIntervalForAerosolSize",
        "typeOfIntervalForAerosolWavelength",
        "typeOfFirstFixedSurface",
        "typeOfSecondFixedSurface",
        "numberOfDistributionModes",
        "distributionModeNumber",
        "typeOfDistributionFunction",
        "typeOfDerivedForecast",
        "percentileValue",
        "typeOfProbability",
        "typeOfGeneratingProcess",
    ):
        if name in available:
            fields[name] = code(name)

    if message.pdtn == 15:
        for name in ("statisticalProcess", "typeOfStatisticalProcessing", "numberOfDataPointsForSpatialProcessing"):
            fields[name] = code(name)

    local_qualifiers = {
        "constituentType": (63000, 65534),
        "typeOfAerosol": (63000, 65534),
        "sourceSinkIndicator": (192, 254),
        "typeOfIntervalForAerosolSize": (192, 254),
        "typeOfIntervalForAerosolWavelength": (192, 254),
        "typeOfDistributionFunction": (49152, 65534),
        "typeOfFirstFixedSurface": (192, 254),
        "typeOfSecondFixedSurface": (192, 254),
        "typeOfDerivedForecast": (192, 254),
        "typeOfProbability": (192, 254),
        "typeOfGeneratingProcess": (192, 254),
        "statisticalProcess": (192, 254),
        "typeOfStatisticalProcessing": (192, 254),
    }
    if any(name in fields and low <= fields[name] <= high for name, (low, high) in local_qualifiers.items()):
        fields["qualifier_context"] = [center, subcenter, local]
    if center == 7 and 62000 <= fields.get("typeOfAerosol", 0) < 63000:
        from .tables._ncep_aerosol_names import NCEP_AEROSOL_NAMES

        if fields["typeOfAerosol"] in dict(NCEP_AEROSOL_NAMES):
            fields["qualifier_context"] = [center, subcenter, local]

    for suffix in ("FirstSize", "SecondSize", "FirstWavelength", "SecondWavelength", "ThresholdLowerLimit", "ThresholdUpperLimit"):
        scale, value = "scaleFactorOf" + suffix, "scaledValueOf" + suffix
        if scale in available and value in available:
            raw_scale, raw_value = code(scale), code(value)
            fields[suffix] = _scaled_grib_field(raw_scale, raw_value)

    if "distributionParameters" in available:
        fields["distributionParameters"] = [_scaled_grib_field(scale, value) for scale, value in message.distributionParameters]
    if "numberOfTimeRanges" in available and (message.pdtn == 67 or message.pdtn in templates.StatisticalProcess._key):
        start = (28 + 2 * int(message.section4[8]) if message.pdtn == 67 else templates.StatisticalProcess._key[message.pdtn]) + 2
        count = int(message.numberOfTimeRanges) if "numberOfTimeRanges" in available else 1
        if count < 1 or len(message.section4) < start + 6 * count:
            raise ValueError("Incomplete statistical time-range metadata.")
        fields["statistical_operations"] = [
            [int(message.section4[start + 6 * index]), int(message.section4[start + 6 * index + 1])] for index in range(count)
        ]
        if any(192 <= code <= 254 for operation in fields["statistical_operations"] for code in operation):
            fields["qualifier_context"] = [center, subcenter, local]
    return VariableIdentity.from_mapping(fields)


def chemistry_name_from_message(message):
    """Resolve a message's human chemistry concept from its GRIB selectors."""
    from decimal import Decimal
    from .tables import resolve_chemistry_name
    from . import templates

    names = (
        "constituentType",
        "typeOfAerosol",
        "sourceSinkIndicator",
        "typeOfIntervalForAerosolSize",
        "typeOfIntervalForAerosolWavelength",
        "typeOfDistributionFunction",
    )
    selectors = {}
    for name in names:
        if name in message.__dataclass_fields__:
            value = getattr(message, name)
            selectors[name] = int(value.value if isinstance(value, templates.Grib2Metadata) else value)

    def size_selector(suffix, unit_scale):
        scale_name, value_name = "scaleFactorOf" + suffix, "scaledValueOf" + suffix
        if scale_name not in message.__dataclass_fields__ or value_name not in message.__dataclass_fields__:
            return None
        scale, value = int(getattr(message, scale_name)), int(getattr(message, value_name))
        scale_missing = scale in (255, -127, -1)
        value_missing = value in (4294967295, -2147483647, -1)
        selectors[scale_name] = 255 if scale_missing else scale
        selectors[value_name] = -2147483647 if value_missing else value
        if scale_missing or value_missing:
            return None
        decimal_value = Decimal(value).scaleb(-scale) * unit_scale
        return decimal_value

    has_aerosol = "typeOfAerosol" in selectors
    size_name = "FirstSize" if has_aerosol else None
    wavelength_name = "FirstWavelength" if has_aerosol else None
    suffixes = []
    size_interval = selectors.get("typeOfIntervalForAerosolSize", 255)
    wavelength_interval = selectors.get("typeOfIntervalForAerosolWavelength", 255)

    def interval_suffix(interval, first, second, unit, prefix=""):
        def label(value):
            return None if value is None else f"{_decimal_label(value)}{unit}"

        low, high = label(first), label(second)
        use = {
            0: (f"_below_first_{low}" if low else ""),
            1: (f"_above_second_{high}" if high else ""),
            2: (f"_from_first_to_below_second_{low}_{high}" if low and high else ""),
            3: (f"_above_first_{low}" if low else ""),
            4: (f"_below_second_{high}" if high else ""),
            5: (f"_at_or_below_first_{low}" if low else ""),
            6: (f"_at_or_above_second_{high}" if high else ""),
            7: (f"_{low}_{high}" if low and high else ""),
            8: (f"_at_or_above_first_{low}" if low else ""),
            9: (f"_at_or_below_second_{high}" if high else ""),
            10: (f"_above_first_to_second_{low}_{high}" if low and high else ""),
            11: (f"_equal_first_{low}" if low else ""),
        }
        return use.get(interval, "")

    if size_name and size_interval != 255:
        first = size_selector("FirstSize", Decimal(1_000_000))
        second = size_selector("SecondSize", Decimal(1_000_000))
        if (first is not None or second is not None) and not (first == 0 and second == 0):
            pm_alias = None
            if (
                int(message.section0[2]) == 0
                and int(message.section4[2]) == 20
                and int(message.section4[3]) == 1
                and size_interval == 0
                and second in (None, Decimal(0))
            ):
                pm_alias = {Decimal("2.5"): "PM25", Decimal("10"): "PM10"}.get(first)
            suffixes.append(pm_alias or interval_suffix(size_interval, first, second, "um"))
    if wavelength_name and wavelength_interval != 255:
        first = size_selector("FirstWavelength", Decimal(1_000_000_000))
        second = size_selector("SecondWavelength", Decimal(1_000_000_000))
        if (first is not None or second is not None) and not (first == 0 and second == 0):
            suffixes.append(interval_suffix(wavelength_interval, first, second, "nm"))
    suffix = "".join(suffixes)

    context = dict(
        center=int(message.section1[0]),
        subcenter=int(message.section1[1]),
        master_version=int(message.section1[2]),
        local_version=int(message.section1[3]),
    )
    result = resolve_chemistry_name(selectors, **context) if selectors else None
    if result is None or result.status not in {"defined", "ambiguous"}:
        primary = next(
            (name for name in ("constituentType", "typeOfAerosol", "sourceSinkIndicator", "typeOfDistributionFunction") if name in selectors), None
        )
        if primary is not None:
            result = resolve_chemistry_name({primary: selectors[primary]}, **context)
    if result is None or result.status != "defined":
        return result, suffix
    return result, suffix


def apply_readable_canonical_name(message, name):
    """Apply a supported human chemistry name without partially mutating a message."""
    import re
    from . import tables
    from .tables.chemistry_names import (
        _chemical_formula_slug,
        ncep_chemical_short_name,
        ncep_aerosol_codes_for_short_name,
    )

    from .tables.chemistry_names import (
        NCEP_QUANTITY_PREFIX,
        NCEP_QUANTITY_NAME,
        ncep_chemical_product_token,
    )

    # Compact NCEP quantity+species names are generated from current tables,
    # so the same pattern works when table contents evolve.
    if "_" not in name:
        from .tables.chemistry_names import ncep_aerosol_product_token

        compact_matches = []
        for parameter_code, quantity in NCEP_QUANTITY_NAME.items():
            if not name.startswith(quantity):
                continue
            species = name[len(quantity) :]
            size_alias = None
            if parameter_code == 1:
                for suffix, value in (("PM25", (7, 25)), ("PM10", (6, 10))):
                    if species.endswith(suffix):
                        species = species[: -len(suffix)]
                        size_alias = value
                        break
            if not species:
                continue
            if "typeOfAerosol" in message.__dataclass_fields__:
                from .tables._ncep_aerosol_names import NCEP_AEROSOL_NAMES

                selectors = (("typeOfAerosol", int(code)) for code, _ in NCEP_AEROSOL_NAMES if ncep_aerosol_product_token(code) == species)
            elif "constituentType" in message.__dataclass_fields__:
                selectors = (
                    ("constituentType", int(code))
                    for code in tables.get_table("4.230")
                    if str(code).isdigit() and ncep_chemical_product_token(int(code)) == species
                )
            else:
                selectors = ()
            for selector, selector_code in selectors:
                candidate = message.copy(deep=True)
                candidate.section0[2] = 0
                candidate.parameterCategory = 20
                candidate.parameterNumber = parameter_code
                setattr(candidate, selector, selector_code)
                if size_alias is not None:
                    candidate.typeOfIntervalForAerosolSize = 0
                    candidate.scaleFactorOfFirstSize = size_alias[0]
                    candidate.scaledValueOfFirstSize = size_alias[1]
                if candidate.canonicalName == name:
                    compact_matches.append(candidate)
        if len(compact_matches) == 1:
            candidate = compact_matches[0]
            message.section0 = candidate.section0
            message.section1 = candidate.section1
            message.section4 = candidate.section4
            return True
        if len(compact_matches) > 1:
            raise ValueError(f"Readable canonical name {name!r} is ambiguous.")

    quantity_codes = {}
    for code, label in NCEP_QUANTITY_PREFIX.items():
        quantity_codes.setdefault(label, []).append(code)
    matches = []
    # For generated quantity names with interval qualifiers, identify the
    # table-derived species token before handing the qualifier to the common
    # interval parser below.
    from .tables.chemistry_names import ncep_aerosol_product_token

    species_tokens = []
    if "typeOfAerosol" in message.__dataclass_fields__:
        from .tables._ncep_aerosol_names import NCEP_AEROSOL_NAMES

        species_tokens = [("typeOfAerosol", int(code), ncep_aerosol_product_token(code)) for code, _ in NCEP_AEROSOL_NAMES]
    elif "constituentType" in message.__dataclass_fields__:
        species_tokens = [
            ("constituentType", int(code), ncep_chemical_product_token(int(code))) for code in tables.get_table("4.230") if str(code).isdigit()
        ]
    for quantity_code, quantity in NCEP_QUANTITY_NAME.items():
        if not name.startswith(quantity):
            continue
        tail = name[len(quantity) :]
        for selector, selector_code, token in species_tokens:
            if not token or not tail.startswith(token):
                continue
            remainder = tail[len(token) :]
            if remainder and not remainder.startswith("_"):
                continue
            matches.append(
                (
                    quantity,
                    token + remainder,
                    [
                        {
                            "discipline": 0,
                            "parameterCategory": 20,
                            "parameterNumber": quantity_code,
                        }
                    ],
                )
            )
            break
        if matches:
            break
    for index in range(len(name), 0, -1):
        if matches:
            break
        if index < len(name) and name[index] != "_":
            continue
        prefix, remainder = name[:index], name[index + 1 :]
        definitions = tables.get_metadata_from_shortname(prefix)
        if not definitions:
            quantity_prefix = prefix[4:] if prefix.startswith("aer_") else prefix
            codes = quantity_codes.get(quantity_prefix, ())
            if len(codes) == 1:
                definitions = [{"discipline": 0, "parameterCategory": 20, "parameterNumber": codes[0]}]
        if definitions:
            matches.append((prefix, remainder, definitions))
            break
    if not matches:
        return False
    prefix, remainder, definitions = matches[0]
    if len(definitions) != 1:
        raise ValueError(f"Readable canonical name {name!r} has an ambiguous parameter alias.")
    metadata = definitions[0]
    candidate = message.copy(deep=True)
    candidate.section0[2] = int(metadata["discipline"])
    candidate.parameterCategory = int(metadata["parameterCategory"])
    candidate.parameterNumber = int(metadata["parameterNumber"])
    parameter = candidate.resolve_parameter()
    quantity_prefix = prefix[4:] if prefix.startswith("aer_") else prefix
    is_ncep_quantity = quantity_prefix in NCEP_QUANTITY_NAME or (quantity_prefix in quantity_codes and len(quantity_codes[quantity_prefix]) == 1)
    if parameter.status not in {"defined", "version-unverified"} or (not is_ncep_quantity and parameter.abbreviation != prefix):
        raise ValueError(f"Readable canonical name {name!r} requires matching producer and table context.")

    source_sink_code = None
    from .tables.chemistry_names import _readable_slug, resolve_source_sink_description

    source_sink_matches = []
    for code in range(192):
        description, _, status = resolve_source_sink_description(
            code,
            center=int(candidate.section1[0]),
            subcenter=int(candidate.section1[1]),
            master_version=int(candidate.section1[2]),
            local_version=int(candidate.section1[3]),
        )
        if status != "defined" or not description:
            continue
        suffix = f"_{_readable_slug(description)}_s{code}" if int(candidate.section4[2]) == 20 else f"_{_readable_slug(description)}"
        if remainder.endswith(suffix):
            source_sink_matches.append((len(suffix), code, suffix))
    if source_sink_matches:
        longest = max(item[0] for item in source_sink_matches)
        matches = [item for item in source_sink_matches if item[0] == longest]
        if len(matches) != 1:
            raise ValueError(f"Readable chemistry name {name!r} has an ambiguous source/sink alias.")
        _, source_sink_code, suffix = matches[0]
        remainder = remainder[: -len(suffix)]

    ranges = []
    operations = []
    wavelength_suffix = re.search(r"_(\d+(?:p\d+)?nm)_(\d+(?:p\d+)?nm)$", remainder)
    if wavelength_suffix:
        ranges.append(("wavelength", wavelength_suffix.group(1), wavelength_suffix.group(2)))
        remainder = remainder[: wavelength_suffix.start()]
    size_unit_suffix = re.search(r"_(\d+(?:p\d+)?(?:um|m))_(\d+(?:p\d+)?(?:um|m))$", remainder)
    if size_unit_suffix:
        ranges.append(("size", size_unit_suffix.group(1), size_unit_suffix.group(2)))
        remainder = remainder[: size_unit_suffix.start()]
    size_suffix = re.search(r"_(\d+)_(\d+)$", remainder)
    if size_suffix:
        ranges.append(("size-compact", size_suffix.group(1), size_suffix.group(2)))
        remainder = remainder[: size_suffix.start()]
    operation_pattern = re.compile(
        r"_(below_first|above_second|from_first_to_below_second|above_first|below_second|"
        r"at_or_below_first|at_or_above_second|at_or_above_first|at_or_below_second|"
        r"above_first_to_second|equal_first)_(\d+(?:p\d+)?(?:um|m|nm)?)(?:_(\d+(?:p\d+)?(?:um|m|nm)?))?$",
    )
    while operation_suffix := operation_pattern.search(remainder):
        operations.append((operation_suffix.group(1), operation_suffix.group(2), operation_suffix.group(3)))
        remainder = remainder[: operation_suffix.start()]

    concepts = {}
    for code, definition in tables.get_table("4.230").items():
        if not str(code).isdigit() or len(definition) < 2 or not definition[1]:
            continue
        token = ncep_chemical_short_name(code) or _chemical_formula_slug(definition[1])
        concepts.setdefault(token, []).append({"constituentType": int(code)})
    selectors = None
    ncep_codes = ()
    if "typeOfAerosol" in candidate.__dataclass_fields__:
        from .tables.chemistry_names import ncep_aerosol_product_token
        from .tables._ncep_aerosol_names import NCEP_AEROSOL_NAMES

        ncep_codes = tuple(int(code) for code, _ in NCEP_AEROSOL_NAMES if ncep_aerosol_product_token(code) == remainder)
    if ncep_codes:
        if len(ncep_codes) > 1:
            raise ValueError(f"Readable chemistry name {remainder!r} is ambiguous in NCEP Table 4.233.")
        selectors = {"typeOfAerosol": ncep_codes[0]}
    elif remainder in concepts:
        candidates = concepts[remainder]
        if (
            size_suffix
            or size_unit_suffix
            or any(item[0] == "size" for item in ranges)
            or any(item[1].endswith("um") or (item[1].endswith("m") and not item[1].endswith("nm")) for item in operations)
        ):
            size_candidates = [candidate for candidate in candidates if "typeOfIntervalForAerosolSize" in candidate]
            if size_candidates:
                candidates = size_candidates
        else:
            generic_candidates = [candidate for candidate in candidates if "typeOfIntervalForAerosolSize" not in candidate]
            if generic_candidates:
                candidates = generic_candidates
        if len(candidates) == 1:
            selectors = dict(candidates[0])
    if selectors is None:
        if "typeOfAerosol" in candidate.__dataclass_fields__:
            aerosol_name = remainder if remainder.startswith("aer_") else "aer_" + remainder
            aerosol_codes = ncep_aerosol_codes_for_short_name(aerosol_name)
            if len(aerosol_codes) == 1:
                selectors = {"typeOfAerosol": aerosol_codes[0]}
        elif remainder in concepts and len(concepts[remainder]) == 1:
            selectors = dict(concepts[remainder][0])
        if selectors is None:
            return False

    for key, value in selectors.items():
        target_key = "typeOfIntervalForAerosolSize" if key == "typeOfSizeInterval" else key
        if target_key not in candidate.__dataclass_fields__:
            raise ValueError(f"Readable canonical name {name!r} needs selector {target_key!r}, which does not fit template {candidate.pdtn}.")
        setattr(candidate, target_key, value)

    if source_sink_code is not None:
        if "sourceSinkIndicator" not in candidate.__dataclass_fields__:
            raise ValueError(f"Readable canonical name {name!r} does not fit template {candidate.pdtn}.")
        candidate.sourceSinkIndicator = source_sink_code

    if ranges:
        from decimal import Decimal

        for kind, first_label, second_label in ranges:
            if kind == "size-compact":
                candidate.typeOfIntervalForAerosolSize = 7
                candidate.scaleFactorOfFirstSize = candidate.scaleFactorOfSecondSize = 8
                candidate.scaledValueOfFirstSize = int(first_label)
                candidate.scaledValueOfSecondSize = int(second_label)
                continue
            field = "Wavelength" if kind == "wavelength" else "Size"

            def scaled_range(label):
                if label.endswith("nm"):
                    meters = Decimal(label[:-2].replace("p", ".")) * Decimal("1e-9")
                elif label.endswith("um"):
                    meters = Decimal(label[:-2].replace("p", ".")) * Decimal("1e-6")
                else:
                    meters = Decimal(label[:-1].replace("p", "."))
                for scale in range(128):
                    value = meters * (Decimal(10) ** scale)
                    if value == value.to_integral_value() and abs(value) <= 2147483647:
                        return scale, int(value)
                raise ValueError(f"Readable range value {label!r} cannot be represented as a GRIB field.")

            interval_field = "typeOfIntervalForAerosol" + field
            setattr(candidate, interval_field, 7)
            for side, label in (("First", first_label), ("Second", second_label)):
                scale, value = scaled_range(label)
                setattr(candidate, "scaleFactorOf" + side + field, scale)
                setattr(candidate, "scaledValueOf" + side + field, value)
    if operations:
        interval_codes = {
            "below_first": 0,
            "above_second": 1,
            "from_first_to_below_second": 2,
            "above_first": 3,
            "below_second": 4,
            "at_or_below_first": 5,
            "at_or_above_second": 6,
            "at_or_above_first": 8,
            "at_or_below_second": 9,
            "above_first_to_second": 10,
            "equal_first": 11,
        }
        first_only = {"below_first", "above_first", "at_or_below_first", "at_or_above_first", "equal_first"}
        second_only = {"above_second", "below_second", "at_or_above_second", "at_or_below_second"}

        def scaled_value(label):
            from decimal import Decimal

            if label.endswith("nm"):
                meters = Decimal(label[:-2].replace("p", ".")) * Decimal("1e-9")
            elif label.endswith("um"):
                meters = Decimal(label[:-2].replace("p", ".")) * Decimal("1e-6")
            elif label.endswith("m"):
                meters = Decimal(label[:-1].replace("p", "."))
            else:
                meters = Decimal(label) * Decimal("1e-8")
            for scale in range(128):
                scaled = meters * (Decimal(10) ** scale)
                if scaled == scaled.to_integral_value() and abs(scaled) <= 2147483647:
                    return scale, int(scaled)
            raise ValueError(f"Readable interval bound {label!r} cannot be represented as a GRIB field.")

        for operation, first_label, second_label in operations:
            wavelength_operation = first_label.endswith("nm")
            suffix_field = "Wavelength" if wavelength_operation else "Size"
            interval_field = "typeOfIntervalForAerosol" + suffix_field
            if interval_field not in candidate.__dataclass_fields__:
                raise ValueError(f"Readable canonical name {name!r} requires a compatible interval template.")
            setattr(candidate, interval_field, interval_codes[operation])
            first_scale_name = "scaleFactorOfFirst" + suffix_field
            first_value_name = "scaledValueOfFirst" + suffix_field
            second_scale_name = "scaleFactorOfSecond" + suffix_field
            second_value_name = "scaledValueOfSecond" + suffix_field
            if operation in first_only or operation in {"from_first_to_below_second", "above_first_to_second"}:
                scale, value = scaled_value(first_label)
                setattr(candidate, first_scale_name, scale)
                setattr(candidate, first_value_name, value)
            if operation in second_only:
                scale, value = scaled_value(first_label)
                setattr(candidate, second_scale_name, scale)
                setattr(candidate, second_value_name, value)
            if operation in {"from_first_to_below_second", "above_first_to_second"}:
                scale, value = scaled_value(second_label)
                setattr(candidate, second_scale_name, scale)
                setattr(candidate, second_value_name, value)

    if candidate.canonicalName != name:
        raise ValueError(f"Readable canonical name {name!r} is incomplete or ambiguous for this template.")
    message.section0 = candidate.section0
    message.section1 = candidate.section1
    message.section4 = candidate.section4
    return True


def _encode_scaled_field(field):
    """Choose an exact GRIB scale/value pair for a normalized identity field."""
    if not isinstance(field, list) or len(field) != 3:
        raise ValueError("Invalid scaled identity field.")
    tag, first, second = field
    if tag == "raw-missing":
        scale_missing = first in (255, -127, -1)
        value_missing = second in (4294967295, -2147483647, -1)
        if (
            not isinstance(first, int)
            or not isinstance(second, int)
            or not (scale_missing or -126 <= first <= 127)
            or not (value_missing or -2147483646 <= second <= 2147483647)
            or not (scale_missing or value_missing)
        ):
            raise ValueError("Invalid missing GRIB scaled value.")
        return first, second
    if tag != "decimal" or not isinstance(first, int) or not isinstance(second, int):
        raise ValueError("Invalid scaled identity field.")
    value, scale = first, second
    if scale < -136:
        raise ValueError("Identity decimal cannot be represented as a GRIB scaled value.")
    while scale < -126:
        value *= 10
        scale += 1
    if not -126 <= scale <= 127 or not -2147483646 <= value <= 2147483647:
        raise ValueError("Identity decimal cannot be represented as a GRIB scaled value.")
    return scale, value


def apply_identity(message, identity):
    """Apply a complete identity to a compatible template transactionally.

    Record coordinates, grid, data and packing remain the caller's responsibility.
    """
    import numpy as np
    from . import templates
    from .tables.parameter_registry import _integer_code

    if not isinstance(identity, VariableIdentity):
        raise ValueError("Expected a VariableIdentity.")
    fields = identity.as_mapping()
    if fields.get("identity_status") == "unresolved":
        raise ValueError("An unresolved identity cannot initialize a message.")
    if fields.get("template") != int(message.pdtn):
        raise ValueError("Canonical identity requires a different product definition template.")
    candidate = message.copy(deep=True)
    try:
        discipline, category, parameter = fields["parameter"]
        context = fields["parameter_context"]
        if len(context) not in (1, 4):
            raise ValueError("Invalid parameter context.")
        candidate.section0[2] = _integer_code(discipline, "discipline", 255)
        candidate.parameterCategory = _integer_code(category, "category", 255)
        candidate.parameterNumber = _integer_code(parameter, "parameter", 255)
        candidate.section1[2] = _integer_code(context[0], "master table version", 255)
        if len(context) == 4:
            candidate.section1[0] = _integer_code(context[1], "center", 65535)
            candidate.section1[1] = _integer_code(context[2], "subcenter", 65535)
            candidate.section1[3] = _integer_code(context[3], "local table version", 255)
        if "qualifier_context" in fields:
            center, subcenter, local = fields["qualifier_context"]
            if len(context) == 4 and [center, subcenter, local] != context[1:]:
                raise ValueError("Parameter and qualifier producer contexts disagree.")
            candidate.section1[0] = _integer_code(center, "center", 65535)
            candidate.section1[1] = _integer_code(subcenter, "subcenter", 65535)
            candidate.section1[3] = _integer_code(local, "local table version", 255)
        names = (
            "constituentType",
            "typeOfAerosol",
            "sourceSinkIndicator",
            "typeOfIntervalForAerosolSize",
            "typeOfIntervalForAerosolWavelength",
            "typeOfFirstFixedSurface",
            "typeOfSecondFixedSurface",
            "numberOfDistributionModes",
            "distributionModeNumber",
            "typeOfDistributionFunction",
            "typeOfDerivedForecast",
            "percentileValue",
            "typeOfProbability",
            "typeOfGeneratingProcess",
            "statisticalProcess",
            "typeOfStatisticalProcessing",
            "numberOfDataPointsForSpatialProcessing",
        )
        for name in names:
            if name in fields:
                if name not in candidate.__dataclass_fields__:
                    raise ValueError(f"Identity field {name} is not applicable to this template.")
                maximum = (
                    65535
                    if name
                    in {"constituentType", "typeOfAerosol", "numberOfDistributionModes", "distributionModeNumber", "typeOfDistributionFunction"}
                    else 255
                )
                setattr(candidate, name, _integer_code(fields[name], name, maximum))
        for suffix in ("FirstSize", "SecondSize", "FirstWavelength", "SecondWavelength", "ThresholdLowerLimit", "ThresholdUpperLimit"):
            if suffix in fields:
                scale, value = _encode_scaled_field(fields[suffix])
                setattr(candidate, "scaleFactorOf" + suffix, scale)
                setattr(candidate, "scaledValueOf" + suffix, value)
        if "distributionParameters" in fields:
            candidate.distributionParameters = [_encode_scaled_field(item) for item in fields["distributionParameters"]]
        if "statistical_operations" in fields:
            operations = fields["statistical_operations"]
            if not operations or len(operations) > 255 or (candidate.pdtn == 67 and len(operations) != 1):
                raise ValueError("Unsupported number of statistical operations for this template.")
            candidate.numberOfTimeRanges = len(operations)
            start = (28 + 2 * int(candidate.section4[8]) if candidate.pdtn == 67 else templates.StatisticalProcess._key[candidate.pdtn]) + 2
            needed = start + 6 * len(operations)
            if len(candidate.section4) < needed:
                candidate.section4 = np.pad(candidate.section4, (0, needed - len(candidate.section4)))
            for index, (operation, increment_type) in enumerate(operations):
                candidate.section4[start + 6 * index : start + 6 * index + 2] = [
                    _integer_code(operation, "statistical operation", 255),
                    _integer_code(increment_type, "statistical increment type", 255),
                ]
        if identity_from_message(candidate) != identity:
            raise ValueError("Identity is incomplete or contains incompatible fields.")
    except (KeyError, IndexError, TypeError, OverflowError) as exc:
        raise ValueError("Identity is incomplete or contains incompatible fields.") from exc
    message.section0 = candidate.section0
    message.section1 = candidate.section1
    message.section4 = candidate.section4
