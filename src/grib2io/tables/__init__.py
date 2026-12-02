"""Functions for retrieving data from NCEP GRIB2 Tables."""

from functools import lru_cache
from typing import Optional, Union, List
from numpy.typing import ArrayLike
import itertools
import importlib

from .section0 import *  # noqa: F403
from .section1 import *  # noqa: F403
from .section3 import *  # noqa: F403
from .section4 import *  # noqa: F403
from .section5 import *  # noqa: F403
from .section6 import *  # noqa: F403
from .originating_centers import *  # noqa: F403
from .ndfd_additionals import *  # noqa: F403
from .cf import *  # noqa: F403
from ._wmo_v37 import DISTRIBUTION_FUNCTIONS as table_4_240

_varinfo_tables_datastore = {}

# Note 209 is MRMS
GRIB2_DISCIPLINES = [0, 1, 2, 3, 4, 10, 20, 209]

AEROSOL_PDTNS = [44, 45, 46, 47, 48, 49, 50, 80, 81, 82, 83, 84, 85]
AEROSOL_PARAMS = list(itertools.chain(range(0, 19), range(50, 82), range(100, 113), range(192, 197)))
CHEMICAL_PDTNS = [40, 41, 42, 43, 57, 58, 67, 68, 76, 77, 78, 79]


def _load_varinfo_tables(modname: str):
    """
    Load variable information tables from sub modules into the local
    varinfo table datastore (_varinfo_tables_datastore).

    Parameters
    ----------
    modname
        Module name to extract variable info tables from.
    """
    module = importlib.import_module(modname, package=__name__)
    names = getattr(module, "__all__", [name for name in dir(module) if name.startswith("table_")])
    _varinfo_tables_datastore.update({name: getattr(module, name) for name in names})


def get_table(table: str, expand: bool = False) -> dict:
    """
    Return GRIB2 code table as a dictionary.

    Parameters
    ----------
    table
        Code table number (e.g. '1.0').

        NOTE: Code table '4.1' requires a 3rd value representing the product
        discipline (e.g. '4.1.0').
    expand
        If `True`, expand output dictionary wherever keys are a range.

    Returns
    -------
    get_table
        GRIB2 code table as a dictionary.
    """
    if len(table) == 3 and table == "4.1":
        raise Exception("GRIB2 Code Table 4.1 requires a 3rd value representing the discipline.")
    if len(table) == 3 and table.startswith("4.2"):
        raise Exception("Use function get_varinfo_from_table() for GRIB2 Code Table 4.2")
    try:
        tbl = globals()["table_" + table.replace(".", "_")]
        if expand:
            _tbl = {}
            for k, v in tbl.items():
                if "-" in k:
                    irng = [int(i) for i in k.split("-")]
                    for i in range(irng[0], irng[1] + 1):
                        _tbl[str(i)] = v
            for k, v in tbl.items():
                if "-" not in k:
                    _tbl[k] = v
            tbl = _tbl
        return tbl
    except KeyError:
        return {}


def get_value_from_table(
    value: Union[int, str],
    table: str,
    expand: bool = False,
) -> Optional[Union[float, int]]:
    """
    Return the definition given a GRIB2 code table.

    Parameters
    ----------
    value
        Code table value.
    table
        Code table number.
    expand
        If `True`, expand output dictionary where keys are a range.

    Returns
    -------
    get_value_from_table
        Table value or `None` if not found.
    """
    try:
        tbl = get_table(table, expand=expand)
        value = str(value)
        return tbl[value]
    except KeyError:
        try:
            numeric_value = int(value)
        except ValueError:
            return None
        for k in tbl:
            if "-" in k:
                bounds = k.split("-")
                if len(bounds) == 2 and all(bound.isdigit() for bound in bounds):
                    if int(bounds[0]) <= numeric_value <= int(bounds[1]):
                        return tbl[k]
        return None


def get_varinfo_from_table(
    discipline: Union[int, str],
    parmcat: Union[int, str],
    parmnum: Union[int, str],
    isNDFD: bool = False,
):
    """
    Return the GRIB2 variable information.

    NOTE: This functions allows for all arguments to be converted to a string
    type if arguments are integer.

    Parameters
    ----------
    discipline
        Discipline code value of a GRIB2 message.
    parmcat
        Parameter Category value of a GRIB2 message.
    parmnum
        Parameter Number value of a GRIB2 message.
    isNDFD: optional
        If `True`, then attempt to get variable information from the
        supplemental NDFD tables, otherwise fallback to default tables.

    Returns
    -------
    full_name
        Full name of the GRIB2 variable. "Unknown" if variable is not found.
    units
        Units of the GRIB2 variable. "Unknown" if variable is not found.
    shortName
        Abbreviated name of the GRIB2 variable. "Unknown" if variable is not
        found.
    """
    template = f"table_4_2_{discipline}_{parmcat}"
    tbls = []
    if isNDFD:
        tbls.append(template + "_ndfd")
    tbls.append(template)
    for tbl in tbls:
        vartbl = None
        modname = f".section4_discipline{discipline}"
        if tbl not in _varinfo_tables_datastore.keys():
            _load_varinfo_tables(modname)
        try:
            vartbl = _varinfo_tables_datastore[tbl][str(parmnum)]
        except KeyError:
            pass
        if vartbl is not None:
            break
    if vartbl is None:
        vartbl = ["Unknown", "Unknown", "Unknown"]
    return vartbl


@lru_cache(maxsize=None)
def get_shortnames(
    discipline: Optional[Union[int, str]] = None,
    parmcat: Optional[Union[int, str]] = None,
    parmnum: Optional[Union[int, str]] = None,
    isNDFD: bool = False,
) -> List[str]:
    """
    Return a list of variable shortNames.

    If all 3 args are None, then shortNames from all disciplines, parameter
    categories, and numbers will be returned.

    Parameters
    ----------
    discipline
        GRIB2 discipline code value.
    parmcat
        GRIB2 parameter category value.
    parmnum
        Parameter Number value of a GRIB2 message.
    isNDFD: optional
        If `True`, signals function to try to get variable information from the
        supplemental NDFD tables.

    Returns
    -------
    get_shortnames
        list of GRIB2 shortNames.
    """
    shortnames = list()
    if discipline is None:
        discipline = GRIB2_DISCIPLINES
    else:
        discipline = [discipline]
    if parmcat is None:
        parmcat = list()
        for d in discipline:
            parmcat += list(get_table(f"4.1.{d}").keys())
    else:
        parmcat = [parmcat]
    if parmnum is None:
        parmnum = list(range(256))
    else:
        parmnum = [parmnum]
    for d in discipline:
        for pc in parmcat:
            for pn in parmnum:
                shortnames.append(get_varinfo_from_table(d, pc, pn, isNDFD)[2])

    shortnames = sorted(set(shortnames))
    try:
        shortnames.remove("unknown")
        shortnames.remove("Unknown")
    except ValueError:
        pass
    return shortnames


@lru_cache(maxsize=None)
def get_metadata_from_shortname(shortname: str):
    """
    Provide GRIB2 variable metadata attributes given a GRIB2 shortName.

    Parameters
    ----------
    shortname
        GRIB2 variable shortName.

    Returns
    -------
    get_metadata_from_shortname
        list of dictionary items where each dictionary item contains the
        variable metadata key:value pairs.

        NOTE: Some variable shortNames will exist in multiple parameter
        category/number tables according to the GRIB2 discipline.
    """
    metadata = []
    for d in GRIB2_DISCIPLINES:
        parmcat = list(get_table(f"4.1.{d}").keys())
        for pc in parmcat:
            for pn in range(256):
                varinfo = get_varinfo_from_table(d, pc, pn, False)
                if shortname == varinfo[2]:
                    metadata.append(
                        dict(
                            discipline=d,
                            parameterCategory=pc,
                            parameterNumber=pn,
                            fullName=varinfo[0],
                            units=varinfo[1],
                        )
                    )
    return metadata


def get_wgrib2_level_string(pdtn: int, pdt: ArrayLike) -> str:
    """
    Return a string that describes the level or layer of the GRIB2 message.

    The format and language of the string is an exact replica of how wgrib2
    produces the level/layer string in its inventory output.

    Contents of wgrib2 source,
    [Level.c](https://github.com/NOAA-EMC/NCEPLIBS-wgrib2/blob/develop/wgrib2/Level.c),
    were converted into a Python dictionary and stored in grib2io as table
    'wgrib2_level_string'.

    Parameters
    ----------
    pdtn
        GRIB2 Product Definition Template Number
    pdt
        Sequence containing GRIB2 Product Definition Template (Section 4).

    Returns
    -------
    get_wgrib2_level_string
        wgrib2-formatted level/layer string.
    """
    lvlstr = ""
    if pdtn == 32:
        return "no_level"
    elif pdtn in {58, 67}:
        count = int(pdt[6])
        if not 0 <= count <= 255 or len(pdt) < (23 if pdtn == 58 else 34) + 2 * count:
            raise ValueError("Incomplete distribution product definition template.")
        start = 14 + 2 * count
        idxs = slice(start, start + 6)
    elif pdtn in AEROSOL_PDTNS or pdtn in CHEMICAL_PDTNS:
        from .. import templates

        start = templates.TypeOfFirstFixedSurface._key[pdtn]
        idxs = slice(start, start + 6)
    else:
        idxs = slice(9, 15)
    type1, sfac1, sval1, type2, sfac2, sval2 = map(int, pdt[idxs])
    val1 = sval1 / 10**sfac1
    if type1 in [100, 108]:
        val1 *= 0.01
    if type2 != 255:
        # Layer
        # assert type2 == type1, "Surface types are not equal: %g - %g" % (type1,type2)
        val2 = sval2 / 10**sfac2
        if type2 in [100, 108]:
            val2 *= 0.01
        lvlstr = get_value_from_table(type1, table="wgrib2_level_string")[1]
        vals = (val1, val2)
    else:
        # Level
        lvlstr = get_value_from_table(type1, table="wgrib2_level_string")[0]
        vals = val1
    if "%g" in lvlstr:
        lvlstr %= vals
    return lvlstr


def _build_chemical_shortname(obj) -> str:
    """
    Build shortname for chemical constituent GRIB2 messages.
    """
    _CHEMICAL_MAPPING = get_table("4.230")
    _AERO_MAPPING = get_table("4.233")
    _PARAMETER_MAPPING = get_table("aerosol_parameter")
    _LEVEL_MAPPING = get_table("aerosol_level")

    # Get constituent type
    const_metadata = getattr(obj, "constituentType", None)
    constituent_type = str(const_metadata.value) if const_metadata is not None else ""
    chemical_abbr = ""
    if constituent_type in _CHEMICAL_MAPPING:
        chemical_abbr = _CHEMICAL_MAPPING[constituent_type][1]
    elif constituent_type in _AERO_MAPPING:
        chemical_abbr = _AERO_MAPPING[constituent_type][1]

    if chemical_abbr == "unknown":
        chemical_abbr = ""

    # Get parameter type
    param = ""
    if hasattr(obj, "parameterNumber"):
        param_num = str(obj.parameterNumber)
        # Use a specific mapping for chemical parameters
        chemical_params = {
            "0": "mr",  # Mass Density
            "1": "colmd",  # Column-Integrated Mass Density
            "2": "mmr",  # Mass Mixing Ratio
            "52": "vmr",  # Volume Mixing Ratio
        }
        if param_num in chemical_params:
            param = chemical_params[param_num]
        elif param_num in _PARAMETER_MAPPING:
            param = _PARAMETER_MAPPING[param_num]
        else:
            param = f"param{param_num}"

    # Handle source/sink
    source_sink = ""
    if hasattr(obj, "sourceSinkIndicator") and obj.sourceSinkIndicator is not None:
        ss_val = str(obj.sourceSinkIndicator.value)
        if ss_val != "255":
            source_sink = f"ss{ss_val}"

    # Build the final shortname
    parts = []
    if chemical_abbr:
        parts.append(chemical_abbr)
    if param:
        parts.append(param)
    if source_sink:
        parts.append(source_sink)

    if not parts:
        return obj._varinfo[2]

    return "_".join(parts)


def _build_aerosol_shortname(obj) -> str:
    """ """
    _OPTICAL_WAVELENGTH_MAPPING = get_table("aerosol_optical_wavelength")
    _LEVEL_MAPPING = get_table("aerosol_level")
    _PARAMETER_MAPPING = get_table("aerosol_parameter")
    _AERO_TYPE_MAPPING = get_table("aerosol_type")
    _AERO_TABLE_4233 = get_table("4.233")

    # Build shortname from aerosol components
    parts = []

    # Get aerosol type
    aero_metadata = getattr(obj, "typeOfAerosol", None)
    aero_type = str(aero_metadata.value) if aero_metadata is not None else ""

    # Try to get abbreviation from optimized mapping or Table 4.233
    aero_abbr = ""
    if aero_type in _AERO_TYPE_MAPPING:
        aero_abbr = _AERO_TYPE_MAPPING[aero_type]
    elif aero_type in _AERO_TABLE_4233:
        aero_abbr = _AERO_TABLE_4233[aero_type][1]
        if aero_abbr == "unknown":
            aero_abbr = ""

    # Add size information if applicable
    aero_size = ""
    if hasattr(obj, "scaledValueOfFirstSize"):
        if float(obj.scaledValueOfFirstSize) > 0:
            first_size = float(obj.scaledValueOfFirstSize)

            # Map common PM sizes
            size_map = {1: "pm1", 2.5: "pm25", 25: "pm25", 10: "pm10", 20: "pm20"}
            aero_size = size_map.get(first_size, f"pm{int(first_size)}")

            # Check for size intervals
            if (
                hasattr(obj, "scaledValueOfSecondSize")
                and obj.scaledValueOfSecondSize is not None
                and hasattr(obj, "typeOfIntervalForAerosolSize")
                and obj.typeOfIntervalForAerosolSize.value == 6
            ):
                second_size = float(obj.scaledValueOfSecondSize)
                if second_size > 0:
                    if first_size == 2.5 and second_size == 10:
                        aero_size = "pm25to10"
                    elif first_size == 10 and second_size == 20:
                        aero_size = "pm10to20"
                    else:
                        aero_size = f"pm{int(first_size)}to{int(second_size)}"

    # Add optical and wavelength information
    var_wavelength = ""
    if hasattr(obj, "parameterNumber") and hasattr(obj, "scaledValueOfFirstWavelength") and hasattr(obj, "scaledValueOfSecondWavelength"):
        optical_type = str(obj.parameterNumber)
        if obj.scaledValueOfFirstWavelength > 0:
            first_wl = obj.scaledValueOfFirstWavelength
            second_wl = obj.scaledValueOfSecondWavelength

            # Special case for AE between 440-870nm
            if optical_type == "111" and first_wl == 440 and second_wl == 870:
                key = (optical_type, "440TO870")
            else:
                # Find matching wavelength band
                for wl_key, wl_info in _OPTICAL_WAVELENGTH_MAPPING.items():
                    if wl_key[0] != optical_type:
                        continue
                    if int(wl_key[1]) != first_wl:
                        continue
                    if len(wl_key) == 3:
                        if second_wl is not None and int(wl_key[2]) == second_wl:
                            key = wl_key
                            break
                    elif len(wl_key) == 2:
                        if second_wl is None:
                            key = wl_key
                            break
                else:
                    # If no match found, use raw values
                    key = (
                        optical_type,
                        str(first_wl),
                        str(second_wl) if second_wl is not None else "",
                    )

            # FIX THIS...
            if key in _OPTICAL_WAVELENGTH_MAPPING.keys():
                var_wavelength = _OPTICAL_WAVELENGTH_MAPPING[key]

    # Get parameter type
    param = ""
    if hasattr(obj, "parameterNumber"):
        param_num = str(obj.parameterNumber)
        if param_num in _PARAMETER_MAPPING:
            param = _PARAMETER_MAPPING[param_num]
        else:
            param = f"param{param_num}"

    # Handle source/sink
    source_sink = ""
    if hasattr(obj, "sourceSinkIndicator") and obj.sourceSinkIndicator is not None:
        ss_val = str(obj.sourceSinkIndicator.value)
        if ss_val != "255":
            source_sink = f"ss{ss_val}"

    # Build the final shortname
    if var_wavelength and aero_abbr:
        shortname = f"{aero_abbr}{var_wavelength}"
        if source_sink:
            shortname = f"{shortname}_{source_sink}"
    elif aero_abbr:
        parts = []
        parts.append(aero_abbr)
        if aero_size:
            parts.append(aero_size)
        if param:
            parts.append(param)
        if source_sink:
            parts.append(source_sink)
        shortname = "_".join(parts) if len(parts) > 1 else parts[0]
    else:
        return obj._varinfo[2]

    return shortname


@lru_cache(maxsize=None)
def get_table_names(var_tables: bool = False) -> tuple:
    """
    Return the names of available GRIB2 tables.

    The table dictionaries as they exist in grib2io are prefixed
    with "table_". When accessing a table through the available
    functions, the prefix is not necessary.

    Parameters
    ----------
    var_tables : bool, optional
        If True, include names of variable tables.
        If False (default), include only non-variable tables.

    Returns
    -------
    tuple of str
        A tuple sorted names of available tables.
    """
    tables = [name.replace("table_", "") for name, val in globals().items() if isinstance(val, dict) and name.startswith("table_")]

    tables = [t.replace("_", ".") if t.startswith(tuple("0123456789")) else t for t in tables]

    if var_tables:
        for d in GRIB2_DISCIPLINES:
            modname = f".section4_discipline{d}"
            _load_varinfo_tables(modname)
        vt = [t.replace("table_", "").replace("_", ".") for t in _varinfo_tables_datastore.keys()]
        tables.extend(vt)

    return tuple(sorted(tables))


from .parameter_registry import (  # noqa: E402
    CodeDefinition,
    CodeTableEntry,
    CodeTableRegistry,
    ParameterDefinition,
    ParameterRegistry,
    ParameterTableEntry,
    iter_code_overlays,
    iter_code_table,
    iter_parameter_overlays,
    iter_parameter_table,
    resolve_code,
    resolve_parameter,
)

from .chemistry_combinations import (  # noqa: E402
    describe_chemistry_template,
    iter_chemistry_selector_entries,
    native_template_issue,
    validate_chemistry_combination,
)
from .chemistry_names import ChemistryName, resolve_chemistry_name  # noqa: E402
