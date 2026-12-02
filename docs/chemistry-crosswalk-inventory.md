# Generated NCEP/ecCodes chemistry crosswalk

The joined NCEP-to-ecCodes crosswalk is not checked into the repository. Generate it from the current NCEP/WMO tables and the standalone ecCodes chemistry-name vocabulary when you need a reviewable snapshot:

```bash
.venv/bin/python make_grib2_tables/generate_ncep_chemistry_crosswalk.py \
  --output /tmp/ncep-ecmwf-chemistry-crosswalk.csv
```

The generator reads NCEP category 20 parameters, constituent table 4.230, aerosol table 4.233, and source/sink table 4.238. It joins chemical constituent codes to the independent ecCodes `chemShortName` definitions; where no ecCodes species concept exists, it derives a readable fallback from the NCEP chemical formula or meaning. Quantity prefixes come from the parameter meaning, and source/sink variants include a readable source and its NCEP code. Aerosol labels are derived from NCEP meanings with compact chemistry terms such as `orgmat`, `soa`, `bc`, and `seasalt`.

The generated matrix currently contains 350,636 defined parameter/species/source-sink combinations. A full scan found 350,636 unique proposed names and no collisions. NCEP red text indicates a changed entry in the cited revision, not a reserved or invalid entry; code 60029 is a defined aromatic peroxide radical.

This matrix is exhaustive as a table combination inventory, not as a claim that every Cartesian combination is a valid or produced physical field. Template, units, size and wavelength bounds, vertical extent, source/sink applicability, and producer semantics still need validation against real files. Re-run the generator after updating NCEP table snapshots; no checked-in joined mapping needs manual synchronization.
