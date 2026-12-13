"""Curated names for exactly specified GRIB product identities.

The wavelength ranges are NCEP's nominal AOD bands, not rounded midpoints.
Only the listed producer and product metadata receive these names.
"""

from ..chemistry_identity import VariableIdentity

_BASE = {
    "parameter": [0, 20, 102],
    "parameter_context": [2],
    "qualifier_context": [7, 0, 1],
    "template": 48,
    "typeOfFirstFixedSurface": 10,
    "typeOfSecondFixedSurface": 255,
    "typeOfGeneratingProcess": 2,
    "typeOfIntervalForAerosolSize": 0,
    "FirstSize": ["decimal", 2, 5],
    "SecondSize": ["decimal", 0, 0],
    "typeOfIntervalForAerosolWavelength": 7,
}

_BANDS = {
    "340": (["decimal", 338, 9], ["decimal", 342, 9]),
    "440": (["decimal", 43, 8], ["decimal", 45, 8]),
    "550": (["decimal", 545, 9], ["decimal", 565, 9]),
    "645": (["decimal", 62, 8], ["decimal", 67, 8]),
    "870": (["decimal", 841, 9], ["decimal", 876, 9]),
    "1640": (["decimal", 1628, 9], ["decimal", 1652, 9]),
    "11100": (["decimal", 11, 6], ["decimal", 112, 7]),
}
_SPECIES = {62000: "", 62001: "du", 62008: "ss", 62006: "su", 62010: "om", 62009: "bc"}

_NAME_TO_IDENTITY = {}
for band, (first, second) in _BANDS.items():
    for code, species in _SPECIES.items():
        if code != 62000 and band != "550":
            continue
        name = f"{species}aod{band}"
        fields = dict(_BASE, typeOfAerosol=code, FirstWavelength=first, SecondWavelength=second)
        _NAME_TO_IDENTITY[name] = VariableIdentity.from_mapping(fields)

# NCEP table 4.2-0-20 defines 112 as absorption optical thickness.
for code, species in _SPECIES.items():
    first, second = _BANDS["550"]
    size = ["decimal", 7, 7] if code in {62006, 62009, 62010} else ["decimal", 2, 5]
    fields = dict(_BASE, parameter=[0, 20, 112], typeOfAerosol=code, FirstSize=size, FirstWavelength=first, SecondWavelength=second)
    _NAME_TO_IDENTITY[f"{species}aodabs550"] = VariableIdentity.from_mapping(fields)

for number, name in ((103, "ssa340"), (104, "asy340")):
    fields = dict(_BASE, parameter=[0, 20, number], typeOfAerosol=62000, FirstWavelength=["decimal", 338, 9], SecondWavelength=["decimal", 342, 9])
    _NAME_TO_IDENTITY[name] = VariableIdentity.from_mapping(fields)

# NCEP particulate parameters distinguish fine and coarse modes. The prefix
# identifies the selected aerosol component; it does not imply total PM10.
for name, parameter, aerosol, size in (
    ("duPMTF", 193, 62001, ["decimal", 25, 7]),
    ("duPMTC", 192, 62001, ["decimal", 1, 5]),
    ("ssPMTF", 193, 62008, ["decimal", 25, 7]),
    ("totalPMTC", 192, 62000, ["decimal", 1, 5]),
    ("totalPMTF", 193, 62000, ["decimal", 25, 7]),
):
    fields = dict(
        _BASE,
        parameter=[0, 13, parameter],
        parameter_context=[2, 7, 0, 1],
        typeOfFirstFixedSurface=1,
        typeOfAerosol=aerosol,
        FirstSize=size,
        typeOfIntervalForAerosolWavelength=255,
        FirstWavelength=["decimal", 0, 0],
        SecondWavelength=["decimal", 0, 0],
    )
    _NAME_TO_IDENTITY[name] = VariableIdentity.from_mapping(fields)

if len(set(_NAME_TO_IDENTITY.values())) != len(_NAME_TO_IDENTITY):
    raise ValueError("Multiple curated product names map to one identity")

_IDENTITY_TO_NAME = {identity: name for name, identity in _NAME_TO_IDENTITY.items()}


def curated_product_name(identity):
    return _IDENTITY_TO_NAME.get(identity)


def curated_product_identity(name):
    return _NAME_TO_IDENTITY.get(name)
