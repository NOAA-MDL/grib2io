# NCEP chemistry table sources

`generate_chemistry_names.py` fetches these current NCEP pages when run and regenerates the bundled aerosol and source/sink name data:

| GRIB2 table | Description | Source |
| --- | --- | --- |
| 4.233 | Aerosol type | [NCEP table 4.233](https://www.nco.ncep.noaa.gov/pmb/docs/grib2/grib2_doc/grib2_table4-233.shtml) |
| 4.238 | Source or sink | [NCEP table 4.238](https://www.nco.ncep.noaa.gov/pmb/docs/grib2/grib2_doc/grib2_table4-238.shtml) |

NCEP does not provide versioned source files for these tables. The generated Python data records the source URLs and is bundled with grib2io, so reading GRIB messages does not require a network connection.
