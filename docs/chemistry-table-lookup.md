# Chemistry parameter lookup

GRIB2 parameter codes depend on discipline, category and table context. Local-use codes also depend on their producer and local table version. In NCEP category 13, parameter 192 is coarse particulate matter (`PMTC`) and parameter 193 is fine particulate matter (`PMTF`, PM2.5); category 14 parameter 193 is ozone concentration.

Use `message.parameterDefinition` to inspect a message's context-aware result. Its `status`, numeric code, description, units, abbreviation, provenance, originating center and table versions remain available even when the code cannot be identified. For an unresolved local chemistry parameter, the existing name and units properties report an unknown value instead of using another producer’s definition.

```python
definition = message.parameterDefinition
print(definition.status, definition.code, definition.provenance)
```

`grib2io.tables.resolve_parameter` accepts the same context explicitly. The bundled resolver recognizes NCEP’s two parameter-193 definitions and parameter 192 in categories 13 and 14 for the verified NAQFC/GEFS/GFS context of center 7, subcenter 0, master version 2 and local version 1. Other local definitions require a caller-supplied registry. They return `unknown-local` when no applicable definition exists.

```python
from grib2io import tables

registry = tables.ParameterRegistry()
registry.register(
    0, 13, 193,
    center=98,
    local_version=1,
    description="Producer-defined particulate matter",
    units="kg m-3",
    abbreviation="PRODUCER_PM",
    provenance="Producer table, version 1",
)
definition = message.resolve_parameter(registry)
```

A producer can also provide a local code-table entry without changing the
naming algorithm:

```python
codes = tables.CodeTableRegistry()
codes.register(
    "4.238", 193, center=98, local_version=1,
    description="Producer-defined source", provenance="Producer table v1",
)
definition = message.resolve_code("4.238", 193, registry=codes)
```

For existing in-memory producer tables, `ParameterRegistry.from_records(records)`
and `CodeTableRegistry.from_records(records)` validate a sequence of mapping
records and construct isolated registries. Invalid or conflicting records fail
without modifying built-in tables. `iter_parameter_overlays` and
`iter_code_overlays` enumerate the most-specific matches for an explicit
producer context without expanding local-use ranges. Adding a definition does not change a
message's exact `variableIdentity`, which retains its numeric codes and
producer context.

Registries are isolated objects. They do not modify built-in tables. Registration may also constrain `subcenter` and `master_version`. An exact constraint takes precedence over an unconstrained one. If two matches have equal specificity, resolution raises an error rather than choosing one by insertion order.

Standard parameter definitions for discipline 0 and categories 13, 14 and 20 are available against pinned WMO master versions 22 through 37. NCEP abbreviations are supplied separately and their source is included in provenance. For an explicit master version without a pinned snapshot, a current bundled NCEP match is labeled `version-unverified`. It must not be treated as a verified historical definition. If no master version is provided, a current NCEP lookup is returned with its snapshot provenance.

Use `tables.iter_parameter_table(0, 20, master_version=37)` for lazy access to the pinned WMO table, including reserved ranges. Use `tables.iter_parameter_table(0, 20)` for the bundled NCEP snapshot. `tables.iter_code_table("4.230")` enumerates literal entries and ranges from a bundled code table. These enumeration functions expose source entries and do not apply producer context to local-use values.

The WMO parameter modules are generated from checked-in source CSVs. Run `python make_grib2_tables/generate_wmo_v37.py --check` and `python make_grib2_tables/generate_wmo_historical.py --check` to check reproducibility without network access. Master versions before 22, additional built-in producer definitions and broader readable-name mappings remain under development. Code-table overlays are supplied explicitly through `CodeTableRegistry`.

## Human-readable chemistry names and exact identity

`message.chemShortName` and `message.chemName` expose the mapped chemical or
aerosol concept. For NCEP category 20 fields without an exact ecCodes-style
product name, `message.canonicalName` combines a compact quantity token with a
species token derived from the active parameter and species tables. Examples
include `emisCO2`, `drydepNH4`, `wetdepLSNH4`, and `grossprodNO2`. Aerosol species
use readable tokens such as `DU`, `SO4Dry`, `OC`, and `SOAbio`; size and
wavelength selectors remain as qualifiers when needed to distinguish fields.
Standard column-mass cutoffs use the established particulate tokens, such as
`colmassDUPM25` for dust below 2.5 μm and `colmassTotalPM10` for total aerosol
below 10 μm. Other cutoffs stay explicit.
Known source/sink qualifiers retain their table description. `chemName` keeps
the full table meaning.
NAQFC ozone field uses `O3` as its single public name in `shortName`,
`canonicalName`, xarray, and Kerchunk. NCEP Table 4.2's legacy `OZCON` label is
normalized to `O3` in grib2io. NCEP's `PMTF` parameter denotes fine particulate
matter (PM2.5). NAQFC is an end-to-end sample for NCEP chemistry, not a separate
naming rule: the mappings are selected from the GRIB producer and table context
shared with GEFS/GFS.

Aerosol optical fields with exact product names retain concise ecCodes-style
names such as `aod550`, `duaod550`, `ssa340`, and `asy340`. Unmapped optical
products follow the same quantity-plus-species fallback; for example, Angstrom
exponent for total aerosol at 440–870 nm is `angstromTotal_440nm_870nm`.
One-sided wavelength intervals retain their interval meaning in the name and
when assigned back to a message.

Runtime chemistry names use the standalone ecCodes chemistry-name vocabulary where an ecCodes concept matches, with NCEP/WMO descriptions and formulas as fallbacks. The ecCodes concepts are stored independently in `src/grib2io/tables/_eccodes_chemistry_names.py`; there is no checked-in file joining those names to NCEP constituent codes. Generate a current joined NCEP/ecCodes inventory on demand with `python make_grib2_tables/generate_ncep_chemistry_crosswalk.py --output /tmp/ncep-ecmwf-chemistry-crosswalk.csv`. Because the generator reads the current NCEP table modules and snapshots, regenerate the inventory after updating NCEP tables. Regenerate the standalone concept data with `python make_grib2_tables/generate_eccodes_chemistry_names.py --check` and the NCEP aerosol/source-sink table data with `python make_grib2_tables/generate_chemistry_names.py`.

`message.variableIdentity` remains the immutable, exact, reversible identity.
Its `.short_name` serialization uses the versioned `chem1_` encoding. Use that
form when an exact identity token is needed:

```python
import grib2io

identity = message.variableIdentity
same_identity = grib2io.VariableIdentity.from_short_name(identity.short_name)
messages = source[identity.short_name]
```

Chemistry has one public variable name: `shortName` and `canonicalName` return
the same readable value, and xarray and Kerchunk use it directly. Setting
`message.shortName` to a supported
human name applies its parameter and chemistry selectors only when producer
and template context match. Setting it to the exact `chem1_` identity
serialization remains available for exact, reversible initialization. Both
forms validate before mutating the message.

Unknown local, reserved, or ambiguous table combinations do not receive an
invented chemistry alias. Their raw values remain in `variableIdentity`; if
two different exact identities would share one human canonical name, file
inventory, xarray, and Kerchunk report the collision instead of silently
combining those fields. Where a curated name replaces an opaque parameter
abbreviation, that name is used consistently as both `shortName` and
`canonicalName`; the old abbreviation is not a second public alias. Forecast
time and grid coordinates remain record coordinates.

## Template-aware discovery

`tables.describe_chemistry_template(pdtn)` lists the code-table selectors
applicable to a chemistry or aerosol template and reports native support.
`tables.iter_chemistry_selector_entries(pdtn, selector, master_version=37)`
iterates literal table entries and ranges lazily; pass `status="defined"` to
filter them. This does not expand a Cartesian product of codes.

`tables.validate_chemistry_combination(pdtn, discipline, category, parameter,
qualifiers={...}, center=..., subcenter=..., master_version=..., local_version=...)`
checks selector applicability and numeric bounds and returns each resolved
parameter and qualifier with its own status and provenance. An unknown or
reserved code remains inspectable and is not evidence that the combination is
a scientifically defined field. A template can be discoverable even when its
native layout is unsupported. Versioned snapshots cover tables 4.91, 4.205 and 4.240 for master versions
22–37, table 4.238 for versions 24–37, and the pinned C-14 constituent tables
for version 37. Other historical lookups report unavailable or unverified status
rather than assuming a definition.

Native capability is version-specific: g2c 1.7.0 has verified metadata/data
round trips for PDTs 4.40–4.48 and rejects 4.49, 4.50, 4.58, 4.67 and
4.76–4.85 before native calls. g2c 2.3.0 has verified round trips for
4.40–4.49, 4.58, 4.67 with one statistical range, and 4.76–4.85; it rejects
4.50, 4.57 and 4.68 due to incompatible layouts. Other g2c versions are
reported as unverified. Check `native_status` and `reason` on the capability
record before relying on pack/unpack support.
