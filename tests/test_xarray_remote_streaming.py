"""Exercise the xarray range reader using GRIB2 fixtures."""

from contextlib import ExitStack
from pathlib import Path

import grib2io
import numpy as np
import pytest
import xarray as xr


def test_remote_aerosol_selection_and_inventory_alias(tmp_path):
    fsspec = pytest.importorskip("fsspec")
    source_path = Path(__file__).parent / "input_data" / "gefs.chem.t00z.a2d_0p25.f000.grib2_subset"
    inventory_fields = {
        "aod550": ("AOTK", "Total aerosol"),
        "duaod550": ("AOTK", "Dust dry"),
        "duaodabs550": ("SCTAOTK", "Dust dry"),
    }
    payload = bytearray()
    inventory = []
    data = source_path.read_bytes()
    with grib2io.open(source_path, save_index=False) as source:
        for msg, offset, size in zip(source, source._index["offset"], source._index["msgSize"]):
            if msg.shortName not in inventory_fields:
                continue
            alias, species = inventory_fields[msg.shortName]
            inventory.append(
                f"{len(inventory) + 1}:{len(payload)}:d=2026120912:{alias}:entire atmosphere:"
                f"anl:aerosol={species}:aerosol_wavelength >=5.45e-07,<=5.65e-07"
            )
            payload.extend(data[offset : offset + size])

    assert len(inventory) == len(inventory_fields)
    fs = fsspec.filesystem("memory")
    uri = f"memory://{tmp_path.name}/aerosol.grib2"
    fs.pipe_file(uri, bytes(payload))
    fs.pipe_file(uri + ".idx", "\n".join(inventory).encode())
    try:
        with pytest.raises(ValueError, match=r"Available names: aod550, duaod550\."):
            xr.open_dataset(uri, engine="grib2io", filters={"shortName": "AOTK"})

        filters = {"shortName": "duaodabs550"}
        with ExitStack() as stack:
            local = stack.enter_context(xr.open_dataset(source_path, engine="grib2io", filters=filters, save_index=False))
            remote = stack.enter_context(xr.open_dataset(uri, engine="grib2io", filters=filters))
            scanned = stack.enter_context(xr.open_dataset(uri, engine="grib2io", filters=filters, use_index=False))
            np.testing.assert_array_equal(remote.duaodabs550.values, local.duaodabs550.values)
            np.testing.assert_array_equal(scanned.duaodabs550.values, local.duaodabs550.values)
    finally:
        fs.rm([uri, uri + ".idx"])


@pytest.mark.parametrize("use_index", [True, False])
def test_remote_unmatched_shortname_raises(tmp_path, use_index):
    fsspec = pytest.importorskip("fsspec")
    source_path = Path(__file__).parent / "input_data" / "gfs.t00z.pgrb2.1p00.f024"
    with grib2io.open(source_path, save_index=False) as source:
        offset, size = next(
            (offset, size)
            for msg, offset, size in zip(source, source._index["offset"], source._index["msgSize"])
            if msg.shortName == "PRMSL"
        )
    with source_path.open("rb") as source:
        source.seek(offset)
        payload = source.read(size)

    fs = fsspec.filesystem("memory")
    uri = f"memory://{tmp_path.name}/pressure.grib2"
    fs.pipe_file(uri, payload)
    fs.pipe_file(uri + ".idx", b"1:0:d=2024040100:PRMSL:mean sea level:anl:\n")
    try:
        with pytest.raises(ValueError, match=r"No remote GRIB2 messages match shortName filter 'mslp'"):
            xr.open_dataset(uri, engine="grib2io", filters={"shortName": "mslp"}, use_index=use_index)
        with xr.open_dataset(uri, engine="grib2io", filters={"shortName": "PRMSL"}, use_index=use_index) as ds:
            assert list(ds.data_vars) == ["PRMSL"]
    finally:
        fs.rm([uri, uri + ".idx"])
