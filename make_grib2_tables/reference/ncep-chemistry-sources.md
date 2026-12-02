# NCEP chemistry table snapshots

Chemistry names are derived from captured NCEP definitions and the bundled WMO table registry:

| Source | Snapshot | Reference | SHA-256 |
| --- | --- | --- | --- |
| NCEP GRIB2 Code Table 4.230, Atmospheric Chemical Constituent Type | Captured 2026-11-30; page says revised 2026-06-11 | [NCEP table 4.230](https://www.nco.ncep.noaa.gov/pmb/docs/grib2/grib2_table4-230.shtml) | `425e0f2440ecaca09bbe1c8f66a6eb4a4d1094bff4ce3a45fcebcb9e58c9b474` |
| NCEP GRIB2 Code Table 4.2-0-20, Atmospheric Chemical Constituents | Captured 2026-11-30; page says revised 2026-06-09 | [NCEP table 4.2-0-20](https://www.nco.ncep.noaa.gov/pmb/docs/grib2/grib2_table4-2-0-20.shtml) | `60d32ca39ceceae31f0fe7aeb09dc80ccf59fe0d21f1b8402a22c20d1a6db783` |
| NCEP GRIB2 Code Table 4.233, Aerosol Type | Captured 2026-11-30; page says revised 2026-06-11 | [NCEP table 4.233](https://www.nco.ncep.noaa.gov/pmb/docs/grib2/grib2_table4-233.shtml) | `58ca4d286f1dd844f1dafcda577d9ba243098e4b732eb09d29b3e538595644f0` |
| NCEP GRIB2 Code Table 4.238, Source or Sink | Captured 2026-11-30; page says revised 2025-09-16 | [NCEP table 4.238](https://www.nco.ncep.noaa.gov/pmb/docs/grib2/grib2_table4-238.shtml) | `f795cbcd95f1105a7ef4e963a64b6037ccbe72332d3cc64ae9b111a1f7986afa` |

Chemical species tokens come from the current Table 4.230 formulas and names. `src/grib2io/tables/chemistry_synonyms.py` contains a small set of formula/name aliases for conventional compact forms; it is keyed by text, not by GRIB code. Aerosol and source/sink names derive from their NCEP table meanings. Parameter quantity names derive from the NCEP category-20 parameter table.

Regenerate the captured NCEP aerosol and source/sink name data with `python make_grib2_tables/generate_chemistry_names.py`. Generate a current parameter/species/source-sink inventory with `python make_grib2_tables/generate_ncep_chemistry_inventory.py --output /tmp/chemistry-name-inventory.csv`.
