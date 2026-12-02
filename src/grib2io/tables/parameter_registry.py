"""Context-aware parameter definitions for locally defined GRIB2 codes."""

from __future__ import annotations

from dataclasses import dataclass, replace
from numbers import Integral
from types import MappingProxyType


def _integer_code(value, name, maximum):
    if isinstance(value, bool):
        raise ValueError(f"{name} must be an integer code.")
    if isinstance(value, str):
        if not value.isascii() or not value.isdigit():
            raise ValueError(f"{name} must be an integer code.")
        value = int(value)
    elif isinstance(value, Integral):
        value = int(value)
    else:
        raise ValueError(f"{name} must be an integer code.")
    if not 0 <= value <= maximum:
        raise ValueError(f"{name} must be between 0 and {maximum}.")
    return value


def _wmo_snapshot(version, discipline, category):
    if discipline != 0 or category not in {13, 14, 20}:
        return None
    if version == 37:
        from ._wmo_v37 import PARAMETERS

        return PARAMETERS[category], "WMO v37 (a367930f8de4f501f81a02085299593885c87057)"
    if version is not None and 22 <= version <= 36:
        from ._wmo_historical import COMMITS, PARAMETERS

        return PARAMETERS[version][category], f"WMO v{version} ({COMMITS[version]})"
    return None


@dataclass(frozen=True)
class ParameterDefinition:
    """A resolved parameter and the source of its definition."""

    discipline: int
    category: int
    code: int
    status: str
    description: str | None = None
    units: str | None = None
    abbreviation: str | None = None
    provenance: str | None = None
    center: int | None = None
    subcenter: int | None = None
    master_version: int | None = None
    local_version: int | None = None


class _RegistryLoader:
    @classmethod
    def from_records(cls, records):
        """Build an isolated registry from validated mapping records."""
        from collections.abc import Mapping

        registry = cls()
        for index, record in enumerate(records):
            if not isinstance(record, Mapping):
                raise ValueError(f"Registry record {index} must be a mapping.")
            try:
                registry.register(**record)
            except (TypeError, ValueError) as exc:
                raise ValueError(f"Invalid registry record {index}: {exc}") from exc
        return registry


class ParameterRegistry(_RegistryLoader):
    """Explicit, isolated producer definitions for local parameter codes."""

    def __init__(self):
        self._entries = {}

    @property
    def entries(self):
        return MappingProxyType(self._entries)

    def register(
        self, discipline, category, code, *, center, local_version, description, units, abbreviation, provenance, subcenter=None, master_version=None
    ):
        discipline = _integer_code(discipline, "discipline", 254)
        category = _integer_code(category, "category", 254)
        code = _integer_code(code, "parameter", 254)
        center = _integer_code(center, "center", 65535)
        local_version = _integer_code(local_version, "local table version", 255)
        if subcenter is not None:
            subcenter = _integer_code(subcenter, "subcenter", 65535)
        if master_version is not None:
            master_version = _integer_code(master_version, "master table version", 255)
        if not (0 <= discipline <= 254 and 0 <= category <= 254 and 0 <= code <= 254):
            raise ValueError("Discipline, category, and parameter must be in 0–254.")
        if not any(192 <= value <= 254 for value in (discipline, category, code)):
            raise ValueError("A local definition requires a local-use discipline, category, or parameter.")
        if not (0 <= center <= 65535 and 0 <= local_version <= 255):
            raise ValueError("Center or local table version is outside the GRIB2 range.")
        if subcenter is not None and not 0 <= int(subcenter) <= 65535:
            raise ValueError("Subcenter is outside the GRIB2 range.")
        if master_version is not None and not 0 <= int(master_version) <= 255:
            raise ValueError("Master table version is outside the GRIB2 range.")
        if not all(isinstance(value, str) and value.strip() for value in (description, units, abbreviation, provenance)):
            raise ValueError("Description, units, abbreviation, and provenance are required.")
        key = (
            discipline,
            category,
            code,
            center,
            local_version,
            None if subcenter is None else int(subcenter),
            None if master_version is None else int(master_version),
        )
        if key in self._entries:
            raise ValueError("A definition is already registered for this context.")
        self._entries[key] = ParameterDefinition(discipline, category, code, "defined", description, units, abbreviation, provenance)

    def lookup(self, discipline, category, code, center, local_version, subcenter, master_version):
        candidates = []
        for sub in (subcenter, None) if subcenter is not None else (None,):
            for master in (master_version, None) if master_version is not None else (None,):
                key = (discipline, category, code, center, local_version, sub, master)
                if key in self._entries:
                    candidates.append((int(sub is not None) + int(master is not None), self._entries[key]))
        if not candidates:
            return None
        best = max(score for score, _ in candidates)
        results = [result for score, result in candidates if score == best]
        if len(results) != 1:
            raise ValueError("Ambiguous local parameter definitions for this context.")
        return results[0]


_BUILTIN_LOCAL_PARAMETERS = frozenset(
    {
        (0, 13, 192, 7, 0, 2, 1),
        (0, 13, 193, 7, 0, 2, 1),
        (0, 14, 192, 7, 0, 2, 1),
        (0, 14, 193, 7, 0, 2, 1),
    }
)


def is_builtin_local_parameter(discipline, category, code, center, subcenter, master_version, local_version):
    """Check the documented exact-context built-in local definitions."""
    return (discipline, category, code, center, subcenter, master_version, local_version) in _BUILTIN_LOCAL_PARAMETERS


def resolve_parameter(discipline, category, code, *, center=None, subcenter=None, master_version=None, local_version=None, registry=None):
    """Resolve one parameter while preserving unknown local codes and provenance.

    Standard definitions are from the bundled NCEP snapshot, not a historical
    version-specific lookup. Local definitions are only applied with explicit
    center and local table version context.
    """
    from . import _load_varinfo_tables, _varinfo_tables_datastore

    discipline = _integer_code(discipline, "discipline", 255)
    category = _integer_code(category, "category", 255)
    code = _integer_code(code, "parameter", 255)
    center = None if center is None else _integer_code(center, "center", 65535)
    subcenter = None if subcenter is None else _integer_code(subcenter, "subcenter", 65535)
    local_version = None if local_version is None else _integer_code(local_version, "local table version", 255)
    master_version = None if master_version is None else _integer_code(master_version, "master table version", 255)
    context = dict(center=center, subcenter=subcenter, master_version=master_version, local_version=local_version)

    def result(definition):
        return replace(definition, **context)

    if code == 255:
        return result(ParameterDefinition(discipline, category, code, "missing"))
    is_local = any(192 <= value <= 254 for value in (discipline, category, code))
    if is_local:
        if registry is not None:
            definition = registry.lookup(discipline, category, code, center, local_version, subcenter, master_version)
            if definition is not None:
                return result(definition)
        if not is_builtin_local_parameter(discipline, category, code, center, subcenter, master_version, local_version):
            return result(ParameterDefinition(discipline, category, code, "unknown-local"))
    table_name = f"table_4_2_{discipline}_{category}"
    module = f".section4_discipline{discipline}"
    if table_name not in _varinfo_tables_datastore:
        try:
            _load_varinfo_tables(module)
        except ModuleNotFoundError as exc:
            if not exc.name or not exc.name.endswith(f"section4_discipline{discipline}"):
                raise
    table = _varinfo_tables_datastore.get(table_name, {})
    entry = table.get(str(code))
    snapshot = _wmo_snapshot(master_version, discipline, category) if not is_local else None
    if snapshot is not None:
        wmo_table, provenance = snapshot
        wmo_entry = wmo_table.get(str(code))
        if wmo_entry is None:
            for key, candidate in wmo_table.items():
                bounds = key.split("-")
                if len(bounds) == 2 and all(bound.isdigit() for bound in bounds):
                    if int(bounds[0]) <= code <= int(bounds[1]):
                        wmo_entry = candidate
                        break
        if wmo_entry is not None:
            description, units = wmo_entry
            status = "reserved" if "reserved" in description.lower() else "defined"
            abbreviation = entry[2] if entry is not None and status == "defined" and master_version == 37 else None
            if abbreviation is not None:
                provenance += "; abbreviation from bundled NCEP GRIB2 tables 37.0.0"
            return result(ParameterDefinition(discipline, category, code, status, description, units or None, abbreviation, provenance))
        return result(ParameterDefinition(discipline, category, code, "unknown", provenance=provenance))
    if entry is not None:
        status = "defined"
        if not is_local and master_version is not None and master_version != 37:
            status = "version-unverified"
        return result(ParameterDefinition(discipline, category, code, status, *entry, provenance="bundled NCEP GRIB2 tables 37.0.0 snapshot"))
    for key, value in table.items():
        bounds = key.split("-")
        if len(bounds) == 2 and all(bound.isdigit() for bound in bounds):
            if int(bounds[0]) <= code <= int(bounds[1]):
                description = value[0]
                status = "reserved" if "reserved" in description.lower() else "range"
                if master_version is not None and master_version != 37:
                    status = "version-unverified"
                return result(
                    ParameterDefinition(discipline, category, code, status, description, provenance="bundled NCEP GRIB2 tables 37.0.0 snapshot")
                )
    return result(ParameterDefinition(discipline, category, code, "unknown"))


@dataclass(frozen=True)
class ParameterTableEntry:
    """One literal entry or range from a bundled parameter table."""

    code: str
    description: str
    units: str
    abbreviation: str
    status: str
    provenance: str


def iter_parameter_table(discipline, category, *, master_version=None):
    """Iterate exact entries and ranges from the bundled NCEP table snapshot.

    Entries are source data and have not been resolved against a message's
    center or table-version context.
    """
    from . import _load_varinfo_tables, _varinfo_tables_datastore

    discipline = _integer_code(discipline, "discipline", 255)
    category = _integer_code(category, "category", 255)
    table_name = f"table_4_2_{discipline}_{category}"
    if table_name not in _varinfo_tables_datastore:
        try:
            _load_varinfo_tables(f".section4_discipline{discipline}")
        except ModuleNotFoundError as exc:
            if not exc.name or not exc.name.endswith(f"section4_discipline{discipline}"):
                raise
    table = _varinfo_tables_datastore.get(table_name, {})
    if master_version is not None:
        master_version = _integer_code(master_version, "master table version", 255)
        snapshot = _wmo_snapshot(master_version, discipline, category)
        if snapshot is None:
            raise ValueError("No pinned parameter table snapshot is available for this version and category.")
        wmo_table, source = snapshot
        for code, (description, units) in wmo_table.items():
            label = description.lower()
            if "local use" in label:
                status = "local-use"
            elif "reserved" in label:
                status = "reserved"
            elif label == "missing":
                status = "missing"
            else:
                status = "defined"
            ncep_entry = table.get(code)
            abbreviation = ncep_entry[2] if ncep_entry is not None and status == "defined" and master_version == 37 else None
            provenance = source
            if abbreviation is not None:
                provenance += "; abbreviation from bundled NCEP GRIB2 tables 37.0.0"
            yield ParameterTableEntry(code, description, units, abbreviation, status, provenance)
        return

    for code, (description, units, abbreviation) in table.items():
        label = description.lower()
        if "reserved for local use" in label:
            status = "local-use"
        elif "reserved" in label:
            status = "reserved"
        elif label == "missing":
            status = "missing"
        else:
            status = "defined"
        yield ParameterTableEntry(code, description, units, abbreviation, status, "bundled NCEP GRIB2 tables 37.0.0 snapshot")


@dataclass(frozen=True)
class CodeTableEntry:
    """One literal entry or range from a bundled GRIB2 code table."""

    table: str
    code: str
    definition: object
    status: str
    provenance: str


def iter_code_table(table, *, master_version=None):
    """Iterate literal code entries without expanding potentially large ranges."""
    from . import get_table

    if not isinstance(table, str):
        raise ValueError("Table identifier must be a string.")
    if master_version is not None:
        master_version = _integer_code(master_version, "master table version", 255)
        snapshot = _wmo_code_snapshot(master_version, table)
        if snapshot is None:
            raise ValueError("No pinned code table snapshot is available for this version.")
        entries, source = snapshot
        for code, definition in entries.items():
            yield CodeTableEntry(table, code, definition, _code_status(definition[0]), source)
        return
    for code, definition in get_table(table).items():
        meaning = definition[0] if isinstance(definition, (tuple, list)) else definition
        label = str(meaning).lower()
        if "local use" in label or "local level" in label:
            status = "local-use"
        elif "reserved" in label:
            status = "reserved"
        elif label == "missing":
            status = "missing"
        else:
            status = "defined"
        immutable_definition = tuple(definition) if isinstance(definition, list) else definition
        yield CodeTableEntry(table, code, immutable_definition, status, "bundled NCEP GRIB2 tables 37.0.0 snapshot")


@dataclass(frozen=True)
class CodeDefinition:
    """A code-table lookup with its source and message context."""

    table: str
    code: int
    status: str
    description: str | None = None
    formula: str | None = None
    provenance: str | None = None
    center: int | None = None
    subcenter: int | None = None
    master_version: int | None = None
    local_version: int | None = None


def _is_local_code(table, code):
    if table in {"4.230", "4.233"}:
        return 63000 <= code <= 65534
    if table == "4.240":
        return 49152 <= code <= 65534
    if table in {"4.91", "4.205", "4.238"}:
        return 192 <= code <= 254
    raise ValueError(f"Local-use range is not known for code table {table}.")


class CodeTableRegistry(_RegistryLoader):
    """Isolated local-use definitions for supported chemistry code tables."""

    def __init__(self):
        self._entries = {}

    @property
    def entries(self):
        return MappingProxyType(self._entries)

    def register(self, table, code, *, center, local_version, description, provenance, formula=None, subcenter=None, master_version=None):
        if not isinstance(table, str):
            raise ValueError("Table identifier must be a string.")
        maximum = 255 if table in {"4.91", "4.205", "4.238"} else 65535
        code = _integer_code(code, "code", maximum)
        if not _is_local_code(table, code):
            raise ValueError("A producer definition must use a local-use code.")
        center = _integer_code(center, "center", 65535)
        local_version = _integer_code(local_version, "local table version", 255)
        subcenter = None if subcenter is None else _integer_code(subcenter, "subcenter", 65535)
        master_version = None if master_version is None else _integer_code(master_version, "master table version", 255)
        if not all(isinstance(value, str) and value.strip() for value in (description, provenance)):
            raise ValueError("Description and provenance are required.")
        if formula is not None and not isinstance(formula, str):
            raise ValueError("Formula must be a string or None.")
        key = (table, code, center, local_version, subcenter, master_version)
        if key in self._entries:
            raise ValueError("A definition is already registered for this context.")
        self._entries[key] = CodeDefinition(table, code, "defined", description, formula, provenance)

    def lookup(self, table, code, center, local_version, subcenter, master_version):
        candidates = []
        for sub in (subcenter, None) if subcenter is not None else (None,):
            for master in (master_version, None) if master_version is not None else (None,):
                key = (table, code, center, local_version, sub, master)
                if key in self._entries:
                    candidates.append((int(sub is not None) + int(master is not None), self._entries[key]))
        if not candidates:
            return None
        best = max(score for score, _ in candidates)
        results = [result for score, result in candidates if score == best]
        if len(results) != 1:
            raise ValueError("Ambiguous local code definitions for this context.")
        return results[0]


def _code_status(description):
    label = description.lower()
    if "local use" in label or "local level" in label:
        return "local-use"
    if "reserved" in label:
        return "reserved"
    if label in {"missing", "missing value"}:
        return "missing"
    return "defined"


def _wmo_code_source(table):
    if table in {"4.230", "4.233"}:
        return "WMO C-14 v2026-06-01 (8d5866c2a7b4697d0ac9af332a7706ca931f7fff)"
    return "WMO GRIB2 v37 (a367930f8de4f501f81a02085299593885c87057)"


def _wmo_code_snapshot(version, table):
    if version == 37:
        from ._wmo_v37 import CODE_TABLES

        entries = CODE_TABLES.get(table)
        return (entries, _wmo_code_source(table)) if entries is not None else None
    if version is not None and 22 <= version <= 36:
        from ._wmo_historical import CODE_TABLES, COMMITS

        entries = CODE_TABLES[version].get(table)
        if entries is not None:
            return entries, f"WMO GRIB2 v{version} ({COMMITS[version]})"
    return None


def resolve_code(table, code, *, center=None, subcenter=None, master_version=None, local_version=None, registry=None):
    """Resolve a chemistry code with an explicit master-table version."""
    from ._wmo_v37 import CODE_TABLES

    if not isinstance(table, str):
        raise ValueError("Table identifier must be a string.")
    maximum = 255 if table in {"4.91", "4.205", "4.238"} else 65535
    code = _integer_code(code, "code", maximum)
    center = None if center is None else _integer_code(center, "center", 65535)
    subcenter = None if subcenter is None else _integer_code(subcenter, "subcenter", 65535)
    master_version = None if master_version is None else _integer_code(master_version, "master table version", 255)
    local_version = None if local_version is None else _integer_code(local_version, "local table version", 255)
    context = dict(center=center, subcenter=subcenter, master_version=master_version, local_version=local_version)
    if registry is not None:
        definition = registry.lookup(table, code, center, local_version, subcenter, master_version)
        if definition is not None:
            return replace(definition, **context)
    if table not in CODE_TABLES:
        return CodeDefinition(table, code, "unknown-table", **context)
    snapshot = _wmo_code_snapshot(master_version, table)
    if snapshot is None:
        return CodeDefinition(table, code, "version-unverified", **context)
    entries, source = snapshot
    entry = entries.get(str(code))
    if entry is None:
        for key, candidate in entries.items():
            bounds = key.split("-")
            if len(bounds) == 2 and all(bound.isdigit() for bound in bounds):
                if int(bounds[0]) <= code <= int(bounds[1]):
                    entry = candidate
                    break
    if entry is None:
        return CodeDefinition(table, code, "unknown", provenance=source, **context)
    description, formula = entry
    status = _code_status(description)
    if status == "local-use":
        status = "unknown-local"
    return CodeDefinition(table, code, status, description, formula or None, source, **context)


def iter_parameter_overlays(discipline, category, *, center, local_version, registry, subcenter=None, master_version=None):
    """Lazily enumerate the matching, most-specific producer parameter entries."""
    discipline = _integer_code(discipline, "discipline", 255)
    category = _integer_code(category, "category", 255)
    center = _integer_code(center, "center", 65535)
    local_version = _integer_code(local_version, "local table version", 255)
    subcenter = None if subcenter is None else _integer_code(subcenter, "subcenter", 65535)
    master_version = None if master_version is None else _integer_code(master_version, "master table version", 255)
    if not isinstance(registry, ParameterRegistry):
        raise ValueError("registry must be a ParameterRegistry.")
    codes = sorted({key[2] for key in registry.entries if key[:2] == (discipline, category) and key[3:5] == (center, local_version)})
    for code in codes:
        definition = registry.lookup(discipline, category, code, center, local_version, subcenter, master_version)
        if definition is not None:
            yield replace(definition, center=center, subcenter=subcenter, master_version=master_version, local_version=local_version)


def iter_code_overlays(table, *, center, local_version, registry, subcenter=None, master_version=None):
    """Lazily enumerate the matching, most-specific producer code entries."""
    if not isinstance(table, str):
        raise ValueError("Table identifier must be a string.")
    center = _integer_code(center, "center", 65535)
    local_version = _integer_code(local_version, "local table version", 255)
    subcenter = None if subcenter is None else _integer_code(subcenter, "subcenter", 65535)
    master_version = None if master_version is None else _integer_code(master_version, "master table version", 255)
    if not isinstance(registry, CodeTableRegistry):
        raise ValueError("registry must be a CodeTableRegistry.")
    codes = sorted({key[1] for key in registry.entries if key[0] == table and key[2:4] == (center, local_version)})
    for code in codes:
        definition = registry.lookup(table, code, center, local_version, subcenter, master_version)
        if definition is not None:
            yield replace(definition, center=center, subcenter=subcenter, master_version=master_version, local_version=local_version)
