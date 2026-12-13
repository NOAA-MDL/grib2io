"""Exercise the xarray range reader using a small aerosol GRIB2 fixture."""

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
