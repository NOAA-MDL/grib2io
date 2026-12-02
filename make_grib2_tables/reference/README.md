# GRIB2 reference snapshots

The WMO directories contain verbatim machine-readable GRIB2 tables and templates from the WMO GRIB2 repository. The commit identifiers for versions 22–36 are in each directory's SOURCE file. Version 37 is [WMO GRIB2 commit `a367930f8de4f501f81a02085299593885c87057`](https://github.com/wmo-im/GRIB2/tree/a367930f8de4f501f81a02085299593885c87057). The constituent snapshot is [WMO CCT C14 commit `8d5866c2a7b4697d0ac9af332a7706ca931f7fff`](https://github.com/wmo-im/CCT/blob/8d5866c2a7b4697d0ac9af332a7706ca931f7fff/C14.csv). The additional working-table snapshot is commit `331c0e21ec8be68ced0e1d6e4e82e1b026843485`.

WMO's license for the repository is reproduced in `wmo-v37/LICENSE.md` and `wmo-331c0e21/LICENSE.md`. The pinned tables are reference inputs. They do not imply that all listed product templates can be decoded by the installed native library.

The NCEP directory contains pages retrieved on 2026-11-30. Their exact hashes and retrieval URLs are recorded in `specs/001-chemistry-variable-identity/source-inventory.md`. NCEP does not provide a versioned repository for these captured pages.

Run the generators with `--check` to verify the packaged Python parameter snapshots without writing files or accessing the network.

The pinned v22–v36 directories also include GRIB2 code tables 4.91, 4.205,
and 4.240. Table 4.238 was retrieved for v24–v36; the v22 and v23 pinned
repository paths returned HTTP 404 and are not inferred from a later release.
Historical C-14 snapshots are not included. Checksums for the retrieved
code tables are recorded in `historical-code-tables.sha256`.
