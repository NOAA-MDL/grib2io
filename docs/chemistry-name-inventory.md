# Generated chemistry name inventory

The NCEP chemistry inventory is generated on demand so it can be refreshed from the current bundled tables instead of maintained as a second, hand-edited mapping:

```bash
.venv/bin/python make_grib2_tables/generate_ncep_chemistry_crosswalk.py \
  --output /tmp/chemistry-name-inventory.csv
```

The generator reads NCEP category 20 parameters, constituent table 4.230, aerosol table 4.233, and source/sink table 4.238. It lists defined parameter/species/source-sink combinations and their proposed readable names. Where a specific product name does not apply, the name is derived from the NCEP chemical formula or table meaning. Source/sink variants include a readable source and its NCEP code. Aerosol labels use compact chemistry terms such as `orgmat`, `soa`, `bc`, and `seasalt`.

The generated matrix currently contains 350,636 defined parameter/species/source-sink combinations. A full scan found 350,636 unique proposed names and no collisions. NCEP red text indicates a changed entry in the cited revision, not a reserved or invalid entry; code 60029 is a defined aromatic peroxide radical.

This matrix inventories table combinations; it does not claim that every Cartesian combination is a valid or produced physical field. Template, units, size and wavelength bounds, vertical extent, source/sink applicability, and producer semantics still need validation against real files. Re-run the generator after updating NCEP table snapshots; no joined mapping needs manual synchronization.
