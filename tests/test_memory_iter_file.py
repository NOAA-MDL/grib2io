import gc
import os
from pathlib import Path

import grib2io
import psutil
import pytest


def get_rss_bytes() -> int:
    """Return current process Resident Set Size (RSS) in bytes (works on macOS & Linux)."""
    return psutil.Process(os.getpid()).memory_info().rss


def test_message_data_garbage_collected(request: pytest.FixtureRequest):
    """
    Verify that unpacked GRIB2 message data is garbage collected as messages
    go out of scope, keeping process RSS bounded rather than growing linearly
    with total unpacked data size.
    """
    data_dir = Path(request.config.rootdir) / "tests" / "input_data"
    grib2_path = data_dir / "gfs.t00z.pgrb2.1p00.f024"

    gc.collect()
    baseline_rss = get_rss_bytes()

    total_unpacked_bytes = 0
    max_single_msg_bytes = 0
    peak_rss = baseline_rss
    msg_count = 0

    with grib2io.open(grib2_path, mode="r", use_index=False, save_index=False) as f:
        for msg in f:
            # Accessing .data triggers g2c unpacking into a NumPy array
            arr = msg.data
            msg_bytes = arr.nbytes

            total_unpacked_bytes += msg_bytes
            max_single_msg_bytes = max(max_single_msg_bytes, msg_bytes)
            msg_count += 1

            # Drop references to the unpacked array and message before next iteration
            #del arr
            #del msg
            #gc.collect()

            current_rss = get_rss_bytes()
            peak_rss = max(peak_rss, current_rss)

    gc.collect()
    final_rss = get_rss_bytes()
    rss_growth = peak_rss - baseline_rss

    # Sanity check: ensure the file has enough messages/data to prove GC
    assert msg_count >= 5, "Test file needs multiple messages to validate GC behavior."
    assert total_unpacked_bytes > max_single_msg_bytes * 3, (
        "Total unpacked data must exceed several single messages to detect leaks."
    )

    # Allow overhead for Python/NumPy allocator fragmentation, C buffers, and metadata,
    # while ensuring RSS never approaches the cumulative unpacked data size.
    allowed_overhead = max(max_single_msg_bytes * 4, 25 * 1024 * 1024)

    assert rss_growth < allowed_overhead, (
        f"Potential memory leak detected!\n"
        f"  Messages processed:    {msg_count}\n"
        f"  Total unpacked data:   {total_unpacked_bytes / (1024**2):.2f} MiB\n"
        f"  Max single msg size:   {max_single_msg_bytes / (1024**2):.2f} MiB\n"
        f"  Baseline RSS:          {baseline_rss / (1024**2):.2f} MiB\n"
        f"  Peak RSS:              {peak_rss / (1024**2):.2f} MiB\n"
        f"  Final RSS:             {final_rss / (1024**2):.2f} MiB\n"
        f"  Net RSS growth:        {rss_growth / (1024**2):.2f} MiB "
        f"(limit: {allowed_overhead / (1024**2):.2f} MiB)"
    )
