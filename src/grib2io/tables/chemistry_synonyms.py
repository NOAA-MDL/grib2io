"""Small, source-independent aliases for chemistry formulas and names.

Keys are normalized formula strings or normalized chemical names, never GRIB
codes. NCEP table entries remain the source of species coverage.
"""

FORMULA_SYNONYMS = {
    "aroo": "AROO2",
    "ch3oono2": "CH3O2NO2",
    "hclo": "HOCl",
    "clo2": "OClO",
    "hbro": "HOBr",
    "no2cl": "ClNO2",
    "ch3cooono2": "PAN",
    "ch3so3h": "MSA",
    "ch3sch3": "DMS",
    "ch2cch3cho": "MACR",
    "ch3cochch2": "MVK",
    "ch3coch2oh": "HYAC",
    "hoch2cho": "GLYALD",
    "ochcho": "GLYOXAL",
    "ch3c6h4oh": "CRESOL",
    "c6h5o": "PhO",
    "ch3cocho": "CH3COCHO",
    "ch3coch3": "CH3COCH3",
}

NAME_SYNONYMS = {
    "peroxyacetylradical": "C2O3_r",
    "peraceticacid": "CH3COOOH",
    "peroxyaceticacid": "PAA",
    "isopropylhydroperoxide": "C3H7OOH",
    "ethylhydroperoxide": "C2H5OOH",
    "formylradical": "HCO",
    "organicnitrates": "NO3_org",
    "ketones": "KET",
    "gaseousmolecules": "gasmol",
    "totalaerosol": "Total",
    "biogenicsecondaryorganicaerosol": "SOAbio",
    "anthropogenicsecondaryorganicaerosol": "SOAanthro",
    "seasaltwetat80relativehumidity": "SSWet80p",
    "lumpedpollen": "bio_pol",
    "lumpedfungalspores": "bio_spo",
    "calcite": "dst_calc",
    "chlorite": "dst_chlo",
    "dolomite": "dst_dolo",
    "feldspar": "dst_fsp",
    "goethite": "dst_gth",
    "gypsum": "dst_gyp",
    "hematite": "dst_hem",
    "illite": "dst_ill",
    "kaolinite": "dst_kao",
    "montmorillonite": "dst_mont",
    "quartz": "dst_qtz",
    "vermiculite": "dst_verm",
}
