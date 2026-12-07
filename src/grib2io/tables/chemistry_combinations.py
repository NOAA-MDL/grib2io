"""Template-aware chemistry selector discovery and validation."""

from __future__ import annotations

from dataclasses import dataclass
from types import MappingProxyType

from .parameter_registry import resolve_code, resolve_parameter


_SELECTOR_TABLES = {
    "constituentType": "4.230",
    "typeOfAerosol": "4.233",
    "sourceSinkIndicator": "4.238",
    "typeOfIntervalForAerosolSize": "4.91",
    "typeOfIntervalForAerosolWavelength": "4.91",
    "typeOfDistributionFunction": "4.240",
}


def native_template_issue(pdtn, version):
    """Return a reason when *pdtn* cannot safely reach this g2c build.

    An absent message means the package has no evidence to block the native
    path; it does not claim that every version has been validated.
    """
    if pdtn in {57, 68}:
        return f"Product definition template 4.{pdtn} is not yet supported."
    if pdtn == 50 and version in {"1.7.0", "2.3.0"}:
        return f"Product definition template 4.50 is incompatible with the NCEPLIBS-g2c {version} layout."
    if version == "1.7.0" and pdtn in {49, 58, 67, 76, 77, 78, 79, 80, 81, 82, 83, 84, 85}:
        return f"Product definition template 4.{pdtn} is unavailable in NCEPLIBS-g2c 1.7.0."
    return None


@dataclass(frozen=True)
class ChemistryTemplateCapability:
    pdtn: int
    selectors: object
    native_status: str
    reason: str | None = None


@dataclass(frozen=True)
class ChemistryCombination:
    capability: ChemistryTemplateCapability
    parameter: object
    qualifiers: object


def describe_chemistry_template(pdtn):
    """Describe code-table selectors and verified native template capability."""
    from .. import g2clib, templates
    from . import AEROSOL_PDTNS, CHEMICAL_PDTNS
    from .parameter_registry import _integer_code

    pdtn = _integer_code(pdtn, "product definition template", 65535)
    if pdtn not in AEROSOL_PDTNS and pdtn not in CHEMICAL_PDTNS:
        raise ValueError(f"Product definition template 4.{pdtn} is not a recognized chemistry template.")
    issue = native_template_issue(pdtn, g2clib.__version__)
    if pdtn in {57, 68}:
        return ChemistryTemplateCapability(
            pdtn,
            MappingProxyType({"constituentType": "4.230", "typeOfDistributionFunction": "4.240"}),
            "unsupported",
            "Native layout is incompatible with the pinned WMO definition.",
        )
    cls = templates.pdt_class_by_pdtn(pdtn)
    selectors = MappingProxyType({name: table for name, table in _SELECTOR_TABLES.items() if name in cls.__dataclass_fields__})
    if issue:
        return ChemistryTemplateCapability(pdtn, selectors, "unsupported", issue)
    if g2clib.__version__ == "1.7.0" and pdtn in {40, 41, 42, 43, 44, 45, 46, 47, 48}:
        reason = "Verified by native metadata and value round trips on NCEPLIBS-g2c 1.7.0."
        return ChemistryTemplateCapability(pdtn, selectors, "supported", reason)
    if g2clib.__version__ != "2.3.0":
        return ChemistryTemplateCapability(pdtn, selectors, "unverified-native", "This native library version has not been validated.")
    reason = "Only one statistical time range is supported." if pdtn == 67 else None
    return ChemistryTemplateCapability(pdtn, selectors, "supported", reason)


def validate_chemistry_combination(
    pdtn,
    discipline,
    category,
    parameter,
    *,
    qualifiers=None,
    center=None,
    subcenter=None,
    master_version=None,
    local_version=None,
    parameter_registry=None,
    code_registry=None,
):
    """Resolve an explicit tuple without treating unknown codes as defined.

    A result reports each lookup's status separately; representable reserved or
    unknown values remain inspectable and do not imply a valid scientific field.
    """
    capability = describe_chemistry_template(pdtn)
    if not isinstance(qualifiers if qualifiers is not None else {}, dict):
        raise ValueError("qualifiers must be a mapping of selector names to codes.")
    qualifiers = qualifiers or {}
    context = dict(center=center, subcenter=subcenter, master_version=master_version, local_version=local_version)
    resolved = {}
    for name, code in qualifiers.items():
        if name not in capability.selectors:
            raise ValueError(f"Selector {name!r} does not apply to template 4.{pdtn}.")
        try:
            resolved[name] = resolve_code(capability.selectors[name], code, registry=code_registry, **context)
        except ValueError as exc:
            raise ValueError(f"Invalid selector {name!r}: {exc}") from exc
    parameter_result = resolve_parameter(discipline, category, parameter, registry=parameter_registry, **context)
    return ChemistryCombination(capability, parameter_result, MappingProxyType(resolved))


def iter_chemistry_selector_entries(pdtn, selector, *, master_version=None, status=None):
    """Lazily enumerate literal codes/ranges for one applicable selector."""
    from .parameter_registry import iter_code_table

    capability = describe_chemistry_template(pdtn)
    if selector not in capability.selectors:
        raise ValueError(f"Selector {selector!r} does not apply to template 4.{pdtn}.")
    for entry in iter_code_table(capability.selectors[selector], master_version=master_version):
        if status is None or entry.status == status:
            yield entry
