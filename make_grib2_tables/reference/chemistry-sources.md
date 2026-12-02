# Chemistry name source snapshots

Chemistry table names are derived from the following captured NCEP definitions and the bundled WMO table registry:

| Source | Snapshot | Reference | SHA-256 |
| --- | --- | --- | --- |
| NCEP GRIB2 Code Table 4.230, Atmospheric Chemical Constituent Type | Captured 2026-11-30; page says revised 2026-06-11 | [NCEP table 4.230](https://www.nco.ncep.noaa.gov/pmb/docs/grib2/grib2_table4-230.shtml) | `425e0f2440ecaca09bbe1c8f66a6eb4a4d1094bff4ce3a45fcebcb9e58c9b474` |
| NCEP GRIB2 Code Table 4.2-0-20, Atmospheric Chemical Constituents | Captured 2026-11-30; page says revised 2026-06-09 | [NCEP table 4.2-0-20](https://www.nco.ncep.noaa.gov/pmb/docs/grib2/grib2_table4-2-0-20.shtml) | `60d32ca39ceceae31f0fe7aeb09dc80ccf59fe0d21f1b8402a22c20d1a6db783` |
| NCEP GRIB2 Code Table 4.233, Aerosol Type | Captured 2026-11-30; page says revised 2026-06-11 | [NCEP table 4.233](https://www.nco.ncep.noaa.gov/pmb/docs/grib2/grib2_table4-233.shtml) | `58ca4d286f1dd844f1dafcda577d9ba243098e4b732eb09d29b3e538595644f0` |
| NCEP GRIB2 Code Table 4.238, Source or Sink | Captured 2026-11-30; page says revised 2025-09-16 | [NCEP table 4.238](https://www.nco.ncep.noaa.gov/pmb/docs/grib2/grib2_table4-238.shtml) | `f795cbcd95f1105a7ef4e963a64b6037ccbe72332d3cc64ae9b111a1f7986afa` |

NCEP constituents use table 4.230 formula values as species tokens. Aerosol and source/sink names use the table meanings. Parameter quantity names use the NCEP category-20 descriptions and abbreviations. The NCEP table data and ecCodes vocabulary are independent inputs; their joined crosswalk is generated on demand and is not stored.

## Standalone ecCodes vocabulary

The chemistry-name vocabulary is captured from ecCodes v2.49.0, commit `5fd0b3e927bd48fdcbb07cfbd19e1f7df883da41`. Its source definitions and Apache-2.0 license are stored under `make_grib2_tables/reference/eccodes-2.49.0/`; generated names are in `_eccodes_chemistry_names.py`. This is a standalone ecCodes vocabulary, not an ecCodes-to-NCEP mapping. Regenerate it with `python make_grib2_tables/generate_eccodes_chemistry_names.py`.

| ecCodes definition | SHA-256 |
| --- | --- |
| `chemShortName.def` | `470bec5ff93d7215fea555a9fe4db42193de37cc2695fcf30762bcec150558eb` |
| `chemName.def` | `bc73ce50f9f66231ada3a3fd539cf67e61e0967e7c07c594f458c91717837581` |
| `chemId.def` | `40b5536a95595144cabda79dedaa589b1c3f56395ac745d33dcf10a384f70669` |

`generate_ncep_chemistry_crosswalk.py` joins this vocabulary to current NCEP table entries at generation time. Its output is user-selected and is not checked into the repository.
