"""
Introduction
============
grib2io is a Python package that provides an interface to the [NCEP GRIB2 C
(g2c)](https://github.com/NOAA-EMC/NCEPLIBS-g2c) library for the purpose of
reading and writing WMO GRIdded Binary, Edition 2 (GRIB2) messages. A physical
file can contain one or more GRIB2 messages.

GRIB2 file IO is performed directly in Python.  The unpacking/packing of GRIB2
integer, coded metadata and data sections is performed by the g2c library
functions via the g2clib Cython extension module.  The decoding/encoding of GRIB2
metadata is translated into more descriptive, plain language metadata by providing
a mapping of the integer coded metadata to the appropriate GRIB2 code tables. The
NCEP GRIB2 code tables are a part of the grib2io package.

Index File
==========
As of v2.6.0, grib2io provides the capability to create (and read) an index file for a GRIB2 file.
The index file contents are specific to Python and grib2io in that pickle is used to dump the index
dictionary to file.  Using index files can dramatically improve performance in situations where
the same file will be read multiple times.  The index file name is the original GRIB2 file name
with a hash string appended, followed by the file extension, .grib2ioidx.  The hash string is the
SHA-1 of the GRIB2 file name and the file size.  For example, GRIB2 file,

`gfs.t00z.pgrb2.1p00.f024`

when opened, grib2io will generate an index file with the following name,

`gfs.t00z.pgrb2.1p00.f024_0422a93bfd6d095bd0a942ba5e9fe42e76050123.grib2ioidx`

By default, grib2io will generate an index file or use an existing one.  The generation and usage
of a grib2io index file can be turned off by providing kwargs `use_index=False` and/or
`save_index=False` in `grib2io.open()`.

Interpolation
=============
As of v2.4.0, spatial interpolation via [NCEPLIPS-ip](https://github.com/NOAA-EMC/NCEPLIBS-ip)
Fortran library is now a part of the grib2io package.  Previously, interpolation was handled
by a separate component package, grib2io-interp, which is now deprecated.  grib2io-interp provided
interpolation via a F2PY-generated interface to NCEPLIBS-ip, which has become difficult since the
[removal of distutils](https://peps.python.org/pep-0632/) from Python 3.12+.

NCEPLIBS-ip interpolation Fortran subroutines contain the `BIND(C)` attribute which
provides an equivalent C-interface.  grib2io now provides a Cython-based interface, `iplib`,
to these Fortran subroutines via their C-interface.  If NCEPLIBS-ip was built with
OpenMP support, `iplib` will provide functions for getting and setting the number of
OpenMP threads.

Xarray Backend
==============
grib2io provides a [Xarray backend engine](./grib2io/xarray_backend.html) so that many GRIB2 messages can be represented
as N-dimensional DataArray objects and collected along common coordinates as Datasets or
DataTrees. The Xarray backend engine API is experimental and is subject to change without
backward compatibility.

Tutorials
=========
The following Jupyter Notebooks are available as tutorials:

* [General Usage](https://github.com/NOAA-MDL/grib2io/blob/master/demos/grib2io-v2.ipynb)
* [Plotting Arakawa Rotated Lat/Lon Grids](https://github.com/NOAA-MDL/grib2io/blob/master/demos/plot-arakawa-rotlatlon-grids.ipynb)
* [Subset Example](https://github.com/NOAA-MDL/grib2io/blob/master/demos/subset-example.ipynb)
"""

from dataclasses import dataclass, field
from io import BytesIO
from pathlib import Path
from typing import Literal, Optional, Union, IO
import builtins
import collections
import copy
import datetime
import gzip
import hashlib
import os
import pickle
import re
import struct
import sys
import warnings
import weakref

from numpy.typing import NDArray
import numpy as np
import pyproj

from . import g2clib
from . import tables
from . import templates
from . import utils
from grib2io.utils import spatial

DEFAULT_DRT_LEN = 20
DEFAULT_FILL_VALUE = 9.9692099683868690e36
DEFAULT_NUMPY_INT = np.int64
GRIB2_EDITION_NUMBER = 2
TYPE_OF_VALUES_DTYPE = ("float32", "int32")

_interp_schemes = {
    "bilinear": 0,
    "bicubic": 1,
    "neighbor": 2,
    "budget": 3,
    "spectral": 4,
    "neighbor-budget": 6,
}

_AUTO_NANS = True
_GZIP_HEADER = b"\x1f\x8b"

_latlon_datastore = dict()
_msg_class_store = dict()

# This is for Python 3.8 and 3.9 compatibility
_PathOrStr = Union[str, os.PathLike]


class open:
    """
    GRIB2 File Object.

    This class can accommodate a physical file with one or more GRIB2
    messages or a bytes object containing a GRIB2 messages.

    A physical file can contain one or more GRIB2 messages.  When instantiated,
    class `grib2io.open`, the file named `filename` is opened for reading (`mode
    = 'r'`) and is automatically indexed.  The indexing procedure reads some of
    the GRIB2 metadata for all GRIB2 Messages.  A GRIB2 Message may contain
    submessages whereby Section 2-7 can be repeated.  grib2io accommodates for
    this by flattening any GRIB2 submessages into multiple individual messages.

    It is important to note that GRIB2 files from some Meteorological agencies
    contain other data than GRIB2 messages.  GRIB2 files from ECMWF can contain
    GRIB1 and GRIB2 messages.  grib2io checks for these and safely ignores them.

    Attributes
    ----------
    closed : bool
        `True` is file handle is close; `False` otherwise.
    current_message : int
        Current position of the file in units of GRIB2 Messages. (read only)
    indexfile : str
        Index file for the GRIB2 file.
    levels : tuple
        Tuple containing a unique list of wgrib2-formatted level/layer strings.
    messages : int
        Count of GRIB2 Messages contained in the file.
    mode : str
        File IO mode of opening the file.
    name : str
        Full path name of the GRIB2 file.
    save_index : bool
        Whether to save a pickle-based index file for the GRIB2 file. Default is `True`.
    size : int
        Size of the file in units of bytes.
    use_index
        Whether to use an existing pickle-based index file for the GRIB2 file. Default is `True`.
    variables : tuple
        Tuple containing a unique list of variable short names (i.e. GRIB2
        abbreviation names).
    """

    __slots__ = (
        "_fileid",
        "_filehandle",
        "_hasindex",
        "_index",
        "_msgs",
        "_pos",
        "closed",
        "current_message",
        "indexfile",
        "messages",
        "mode",
        "name",
        "size",
        "save_index",
        "use_index",
    )

    def __init__(
        self,
        filename: Union[bytes, str, Path, IO],
        mode: Literal["r", "w", "x"] = "r",
        *,
        save_index=True,
        use_index=True,
        _xarray_backend=False,
        **kwargs,
    ):
        """
        Initialize GRIB2 File object instance.

        Parameters
        ----------
        filename
            File path containing GRIB2 messages OR bytes OR file-like object.
        mode
            File access mode where "r" opens the files for reading only; "w"
            opens the file for overwriting and "x" for writing to a new file.
        save_index
            Whether to save a pickle-based index file for the GRIB2 file. Default is True.

            .. versionadded:: 2.6.0
        use_index
            Whether to use an existing pickle-based index file for the GRIB2 file. Default is True.

            .. versionadded:: 2.6.0
        """

        # All write modes are read/write; all modes are binary.
        if mode in ("a", "x", "w"):
            mode += "+"
        mode = mode + "b"

        self._hasindex = False
        self.indexfile = None
        self.mode = mode
        self.save_index = save_index
        self.size = 0
        self.use_index = use_index

        if isinstance(filename, bytes):
            if "r" not in self.mode:
                raise ValueError(
                    "Invalid mode for bytes input: GRIB2 data supplied as bytes is read-only. Use mode='r' or provide a filename instead."
                )

            self.current_message = 0
            if filename[:2] == _GZIP_HEADER:
                filename = gzip.decompress(filename)
            if filename[:4] + filename[-4:] != b"GRIB7777":
                raise ValueError("Invalid GRIB bytes")
            self._filehandle = BytesIO(filename)
            self.name = "<in-memory-file>"
            self.size = len(filename)
            self._fileid = hashlib.sha1((self.name + str(self.size)).encode("ASCII")).hexdigest()
            self._index = build_index(self._filehandle)
            self._msgs = msgs_from_index(self._index, filehandle=self._filehandle)
            self.messages = len(self._msgs)

        elif all(hasattr(filename, attr) for attr in ("read", "seek", "tell")):
            # Handle file-like objects (including S3File, etc.)
            self.current_message = 0
            self._filehandle = filename
            self.name = getattr(filename, "name", getattr(filename, "path", filename.__repr__()))
            try:
                self.size = self._filehandle.info().get("size", 0)
            except (AttributeError, TypeError):
                self.size = 0
            self._fileid = hashlib.sha1((self.name + str(self.size)).encode("ASCII")).hexdigest()

            if "r" in self.mode:
                self.indexfile = f"{self.name}.grib2ioidx"
                idx_loaded = False
                if self.use_index:
                    try:
                        import fsspec

                        with fsspec.open(self.indexfile, "rb") as f:
                            self._index = pickle.load(f)
                        idx_loaded = True
                        self._hasindex = True
                    except Exception:
                        pass
                if not idx_loaded:
                    self._index = build_index(self._filehandle)
                self._msgs = msgs_from_index(self._index, filehandle=self._filehandle)
                self.messages = len(self._msgs)

        else:
            self.current_message = 0
            self.name = str(filename)
            is_remote = isinstance(filename, str) and "://" in filename
            if is_remote:
                import fsspec

                self._filehandle = fsspec.open(filename, mode=mode, **kwargs).open()
                self.name = filename
                try:
                    self.size = self._filehandle.info().get("size", 0)
                except (AttributeError, TypeError):
                    self.size = 0
                self._fileid = hashlib.sha1((self.name + str(self.size)).encode("ASCII")).hexdigest()
            else:
                self.name = os.path.abspath(filename)
                if "r" in mode:
                    self._filehandle = builtins.open(filename, mode=mode)
                    # Some GRIB2 files are gzipped, so check for that here, but
                    # raise error when using xarray backend.
                    # Gzip files contain a 2-byte header b'\x1f\x8b'.
                    if self._filehandle.read(2) == _GZIP_HEADER:
                        self._filehandle.close()
                        if _xarray_backend:
                            raise RuntimeError("Gzip GRIB2 files are not supported by the Xarray backend.")
                        self._filehandle = gzip.open(filename, mode=mode)
                    else:
                        self._filehandle.seek(0)
                else:
                    self._filehandle = builtins.open(filename, mode=mode)
                fstat = os.stat(self.name)
                self.size = fstat.st_size
                self._fileid = hashlib.sha1((self.name + str(fstat.st_ino) + str(self.size)).encode("ASCII")).hexdigest()

            if "r" in self.mode:
                index_paths = [f"{self.name}_{self._fileid}.grib2ioidx", f"{self.name}.grib2ioidx"]
                idx_paths = [f"{self.name}.idx"]
                idx_loaded = False
                remote_index_cache_path = None
                if is_remote:
                    cache_root = os.path.join(os.path.expanduser("~"), ".cache", "grib2io")
                    cache_key = hashlib.sha1((self.name + str(self.size)).encode("ASCII")).hexdigest()
                    remote_index_cache_path = os.path.join(cache_root, f"{cache_key}.grib2ioidx")
                if self.use_index:
                    if is_remote and remote_index_cache_path and os.path.exists(remote_index_cache_path):
                        try:
                            with builtins.open(remote_index_cache_path, "rb") as f:
                                self._index = pickle.load(f)
                            self.indexfile = remote_index_cache_path
                            idx_loaded = True
                            self._hasindex = True
                        except Exception:
                            idx_loaded = False
                    for idx_path in index_paths:
                        if idx_loaded:
                            break
                        try:
                            if is_remote:
                                import fsspec

                                with fsspec.open(idx_path, "rb", **kwargs) as f:
                                    self._index = pickle.load(f)
                            else:
                                if os.path.exists(idx_path):
                                    with builtins.open(idx_path, "rb") as f:
                                        self._index = pickle.load(f)
                                else:
                                    continue
                            self.indexfile = idx_path
                            idx_loaded = True
                            self._hasindex = True
                            break
                        except Exception:
                            continue
                    if not idx_loaded:
                        for idx_path in idx_paths:
                            try:
                                if is_remote:
                                    import fsspec

                                    with fsspec.open(idx_path, "r", **kwargs) as f:
                                        offsets = _parse_wgrib2_idx(f)
                                else:
                                    if os.path.exists(idx_path):
                                        with builtins.open(idx_path, "r") as f:
                                            offsets = _parse_wgrib2_idx(f)
                                    else:
                                        continue
                                if offsets:
                                    self._index = build_index(self._filehandle, offsets=offsets)
                                    self.indexfile = idx_path
                                    idx_loaded = True
                                    self._hasindex = True
                                    break
                            except Exception:
                                continue
                    if is_remote and idx_loaded and self.save_index and remote_index_cache_path:
                        if self.indexfile != remote_index_cache_path:
                            try:
                                os.makedirs(os.path.dirname(remote_index_cache_path), exist_ok=True)
                                serialize_index(self._index, remote_index_cache_path)
                            except Exception:
                                pass
                if not idx_loaded:
                    self._index = build_index(self._filehandle)
                    self.indexfile = index_paths[0]
                    if self.save_index:
                        try:
                            if is_remote and remote_index_cache_path:
                                os.makedirs(os.path.dirname(remote_index_cache_path), exist_ok=True)
                                serialize_index(self._index, remote_index_cache_path)
                                self.indexfile = remote_index_cache_path
                            else:
                                serialize_index(self._index, self.indexfile)
                        except Exception as e:
                            warnings.warn(f"index was not serialized for future use: {e}")
                self._msgs = msgs_from_index(self._index, filehandle=self._filehandle)
                self.messages = len(self._msgs)
            elif "w" or "x" in self.mode:
                self.messages = 0
                self.current_message = None

        self.closed = self._filehandle.closed

    def __delete__(self, instance):
        self.close()
        del self._index

    def __enter__(self):
        return self

    def __exit__(self, atype, value, traceback):
        self.close()

    def __iter__(self):
        yield from self._msgs

    def __len__(self):
        return self.messages

    def __repr__(self):
        strings = []
        for k in self.__slots__:
            if k.startswith("_"):
                continue
            strings.append("%s = %s\n" % (k, eval("self." + k)))
        return "".join(strings)

    def __getitem__(self, key):
        if isinstance(key, int):
            if abs(key) >= len(self._msgs):
                raise IndexError("index out of range")
            else:
                return self._msgs[key]
        elif isinstance(key, str):
            if key.startswith("chem1_"):
                return [message for message in self._msgs if message.variableIdentity.short_name == key]
            return self.select(shortName=key)
        elif isinstance(key, slice):
            return self._msgs[key]
        elif isinstance(key, (list, tuple, set)):
            if len(key) == 0:
                return iter(self._msgs)
            indices = sorted(key) if isinstance(key, set) else key

            def _iter_msgs():
                for i in indices:
                    if not isinstance(i, int):
                        raise TypeError(f"indices must be integers; got {type(i).__name__}")
                    if abs(i) >= len(self._msgs):
                        raise IndexError(f"index out of range: {i}")
                    yield self._msgs[i]

            return _iter_msgs()
        else:
            raise KeyError("Key must be an integer, slice, GRIB2 variable shortName, or an iterable of integer indices.")

    @property
    def levels(self):
        """Provides a unique tuple of level strings."""
        if self._hasindex:
            return tuple(sorted(set([msg.level for msg in self._msgs])))
        else:
            return None

    @property
    def variables(self):
        """Provide legacy names, reporting aliases shared by chemistry identities."""
        if not hasattr(self, "_msgs"):
            return None
        groups = collections.defaultdict(list)
        for msg in self._msgs:
            groups[msg.shortName].append(msg)
        for alias, messages in groups.items():
            if len(messages) > 1 and any(message._isChemistryVariable for message in messages):
                identities = {
                    message.variableIdentity.short_name
                    for message in messages
                    if message._isAerosol or message._isChemical or (int(message.section0[2]) == 0 and message.parameterCategory in {13, 14, 20})
                }
                if len(identities) > 1:
                    candidates = sorted({message.canonicalName for message in messages})
                    raise ValueError(
                        f"Ambiguous shortName {alias!r}; readable names: "
                        + ", ".join(candidates)
                        + "; exact identities: "
                        + ", ".join(sorted(identities))
                    )
        return tuple(sorted(groups))

    def close(self):
        """Close the file handle."""
        if not self._filehandle.closed:
            self.messages = 0
            self.current_message = 0
            self._filehandle.close()
            self.closed = self._filehandle.closed

    def read(self, size: Optional[int] = None):
        """
        Read size amount of GRIB2 messages from the current position.

        If no argument is given, then size is None and all messages are returned
        from the current position in the file. This read method follows the
        behavior of Python's builtin open() function, but whereas that operates
        on units of bytes, we operate on units of GRIB2 messages.

        Parameters
        ----------
        size: default=None
            The number of GRIB2 messages to read from the current position. If
            no argument is give, the default value is None and remainder of
            the file is read.

        Returns
        -------
        read
            ``Grib2Message`` object when size = 1 or a list of Grib2Messages
            when size > 1.
        """
        if size is not None and size < 0:
            size = None
        if size is None or size > 1:
            start = self.tell()
            stop = self.messages if size is None else start + size
            if size is None:
                self.current_message = self.messages - 1
            else:
                self.current_message += size
            return self._msgs[slice(start, stop, 1)]
        elif size == 1:
            self.current_message += 1
            return self._msgs[self.current_message]
        else:
            None

    def seek(self, pos: int):
        """
        Set the position within the file in units of GRIB2 messages.

        Parameters
        ----------
        pos
            The GRIB2 Message number to set the file pointer to.
        """
        if self._hasindex:
            self._filehandle.seek(self._index["sectionOffset"][0][pos])
            self.current_message = pos

    def tell(self):
        """Returns the position of the file in units of GRIB2 Messages."""
        return self.current_message

    def select(self, **kwargs):
        """Select GRIB2 messages by `Grib2Message` attributes."""
        # TODO: Added ability to process multiple values for each keyword (attribute)
        idxs = []
        nkeys = len(kwargs.keys())
        for k, v in kwargs.items():
            for m in self._msgs:
                if k == "canonicalName" and isinstance(v, str) and v.startswith("chem1_"):
                    matches = m.variableIdentity.short_name == v
                else:
                    matches = hasattr(m, k) and getattr(m, k) == v
                if matches:
                    idxs.append(m._msgnum)
        idxs = np.array(idxs, dtype=np.int32)
        matches = [self._msgs[i] for i in [ii[0] for ii in collections.Counter(idxs).most_common() if ii[1] == nkeys]]
        readable_name_lookup = "shortName" in kwargs or (
            "canonicalName" in kwargs and not (isinstance(kwargs["canonicalName"], str) and kwargs["canonicalName"].startswith("chem1_"))
        )
        if readable_name_lookup and len(matches) > 1:
            chemistry = [m for m in matches if m._isAerosol or m._isChemical or (int(m.section0[2]) == 0 and m.parameterCategory in {13, 14, 20})]
            if chemistry:
                candidates = sorted({m.canonicalName for m in matches})
            identities = {m.variableIdentity.short_name for m in chemistry}
            if len(identities) > 1:
                requested_name = kwargs.get("shortName", kwargs.get("canonicalName"))
                raise ValueError(
                    f"Ambiguous shortName {requested_name!r}; readable names: "
                    + ", ".join(candidates)
                    + "; exact identities: "
                    + ", ".join(sorted(identities))
                )
        return matches

    def write(self, msg):
        """
        Writes GRIB2 message object to file.

        Parameters
        ----------
        msg
            GRIB2 message objects to write to file.
        """
        if isinstance(msg, list):
            for m in msg:
                self.write(m)
            return

        if issubclass(msg.__class__, _Grib2Message):
            # TODO: We can consider letting pack return packed bytes instead of associating with message object
            if hasattr(msg, "_msg"):
                # write already packed bytes
                self._filehandle.write(msg._msg)
            else:
                # Check if modified data is present
                has_unpacked_data = msg._data_ref is not None and msg._data_ref() is not None
                if msg._signature == msg._generate_signature() and not has_unpacked_data and hasattr(msg._ondiskarray, "filehandle"):
                    # if msg._signature == msg._generate_signature() and msg._data is None and hasattr(msg._ondiskarray, "filehandle"):
                    # write unchanged message from input
                    offset = msg._ondiskarray.filehandle.tell()
                    msg._ondiskarray.filehandle.seek(msg._ondiskarray.offset)
                    self._filehandle.write(msg._ondiskarray.filehandle.read(msg.section0[-1]))
                    msg._ondiskarray.filehandle.seek(offset)
                else:
                    msg.pack()
                    self._filehandle.write(msg._msg)
            self.size = os.path.getsize(self.name)
            self.messages += 1
        else:
            raise TypeError("msg must be a Grib2Message object.")
        return

    def flush(self):
        """Flush the file object buffer."""
        self._filehandle.flush()

    def levels_by_var(self, name: str):
        """
        Return a list of level strings given a variable shortName.

        Parameters
        ----------
        name
            Grib2Message variable shortName

        Returns
        -------
        levels_by_var
            A list of unique level strings.
        """
        return list(sorted(set([msg.level for msg in self.select(shortName=name)])))

    def vars_by_level(self, level: str):
        """
        Return a list of variable shortName strings given a level.

        Parameters
        ----------
        level
            Grib2Message variable level

        Returns
        -------
        vars_by_level
            A list of unique variable shortName strings.
        """
        return list(sorted(set([msg.shortName for msg in self.select(level=level)])))


def serialize_index(index: dict, file_name: _PathOrStr):
    """
    Serialize a dictionary to a file atomically.

    This function safely serializes a Python dictionary to disk using the
    `pickle` module. It first writes the object to a temporary file—prefixed
    with a dot and suffixed with the current process ID—to avoid partial writes
    or data corruption, and then renames the temporary file to the final
    destination atomically.

    Parameters
    ----------
    index : dict
        Dictionary object to serialize and write to disk.
    file_name : str or path-like
        Path to the output file where the serialized dictionary will be stored.

    Notes
    -----
    - The function performs an atomic write by writing to a temporary file in
      the same directory, named `.{basename}_{pid}`.
    - If the destination file already exists, the temporary file is deleted and
      the existing file is preserved.
    - If the destination file does not exist, the temporary file is renamed to
      the target filename atomically (on most POSIX filesystems).
    """
    path = Path(file_name)
    directory = path.parent
    basename = path.name
    dotted_basename_withpid = f".{basename}_{os.getpid()}"
    temp_path = directory / dotted_basename_withpid
    with builtins.open(temp_path, "wb") as file:
        pickle.dump(index, file)
    if not os.path.exists(path):
        os.rename(temp_path, path)
    else:
        os.remove(temp_path)


def msgs_from_index(index: dict, filehandle=None):
    """
    Construct a list of Grib2Message objects from an index dictionary.

    This function reconstructs a sequence of `Grib2Message` instances using
    metadata sections stored in an index dictionary. If an open file handle is
    provided, each message is linked to its on-disk binary data through a
    `Grib2MessageOnDiskArray`, allowing deferred reading of the actual data
    values from the GRIB2 file.

    Parameters
    ----------
    index : dict
        Dictionary containing parsed GRIB2 index information, including
        section data arrays such as ``section0`` through ``section5``,
        ``sectionOffset``, ``offset``, and ``bmapflag``.
    filehandle : file-like object, optional
        An open binary file handle to the GRIB2 file corresponding to the index.
        If provided, the returned messages can access on-disk data arrays via
        memory offsets. If not provided, only metadata will be available.

    Returns
    -------
    list of Grib2Message
        List of reconstructed `Grib2Message` objects built from the provided
        index. Each message contains metadata, and if `filehandle` is given,
        also references to on-disk data through a `Grib2MessageOnDiskArray`.

    Notes
    -----
    - Each message is constructed by zipping the corresponding section entries
      (sections 0–5 and bitmap flags).
    - When a file handle is supplied, each message’s `_ondiskarray` attribute is
      initialized to allow direct access to GRIB2 data values without loading
      them fully into memory.
    - The `_msgnum` attribute of each message is assigned sequentially to
      preserve message order.
    """
    n = len(index["section4"])
    for section in index["section4"]:
        if len(section) > 1:
            issue = tables.native_template_issue(int(section[1]), g2clib.__version__)
            if issue:
                raise UnsupportedProductDefinitionTemplateError(issue)

    def _expand(lst):
        if len(lst) < n:
            return [lst[0].copy() for _ in range(n)]
        return lst

    zipped = zip(
        _expand(index["section0"]),
        _expand(index["section1"]),
        index["section2"],
        _expand(index["section3"]),
        index["section4"],
        index["section5"],
        index["bmapflag"],
    )
    msgs = [Grib2Message(*sections) for sections in zipped]

    coordinates = index.get("coordlist")
    if coordinates is None and any(msg.section4[0] for msg in msgs):
        if filehandle is None:
            raise ValueError("Index lacks optional Section 4 coordinates; rebuild it from the GRIB2 file.")
        position = filehandle.tell()
        try:
            coordinates = []
            for msg, offsets, sizes in zip(msgs, index["sectionOffset"], index["sectionSize"]):
                if msg.section4[0]:
                    filehandle.seek(offsets[4])
                    section = filehandle.read(sizes[4])
                    coordinates.append(g2clib.unpack4(section)[2])
                else:
                    coordinates.append(np.zeros(0, dtype=np.float32))
        finally:
            filehandle.seek(position)
    if coordinates is not None:
        for msg, coordlist in zip(msgs, coordinates):
            msg._coordlist = np.asarray(coordlist, dtype=np.float32).copy()
            msg._signature = msg._generate_signature()

    if filehandle is not None:
        for n, (msg, offset, secpos) in enumerate(zip(msgs, index["offset"], index["sectionOffset"])):
            msg._ondiskarray = Grib2MessageOnDiskArray(
                shape=(msg.ny, msg.nx),
                ndim=2,
                dtype=TYPE_OF_VALUES_DTYPE[msg.typeOfValues],
                filehandle=filehandle,
                # A weak reference: the message holds this array, so a strong one would make a reference cycle, and
                # the message with its decoded data would outlive every user reference until a garbage collection.
                msg=weakref.proxy(msg),
                offset=offset,
                bitmap_offset=secpos[6],
                data_offset=secpos[7],
            )
            msg._msgnum = n
    return msgs


class Grib2Message:
    """
    Creation class for a GRIB2 message.

    This class returns a dynamically-created Grib2Message object that
    inherits from `_Grib2Message` and grid, product, data representation
    template classes according to the template numbers for the respective
    sections. If `section3`, `section4`, or `section5` are omitted, then
    the appropriate keyword arguments for the template number `gdtn=`,
    `pdtn=`, or `drtn=` must be provided.

    Parameters
    ----------
    section0
        GRIB2 section 0 array.
    section1
        GRIB2 section 1 array.
    section2
        Local Use section data.
    section3
        GRIB2 section 3 array.
    section4
        GRIB2 section 4 array.
    section5
        GRIB2 section 5 array.

    Returns
    -------
    Msg
        A dynamically-create Grib2Message object that inherits from
        _Grib2Message, a grid definition template class, product
        definition template class, and a data representation template
        class.
    """

    def __new__(
        self,
        section0: Optional[NDArray] = None,
        section1: Optional[NDArray] = None,
        section2: Optional[bytes] = None,
        section3: Optional[NDArray] = None,
        section4: Optional[NDArray] = None,
        section5: Optional[NDArray] = None,
        *args,
        **kwargs,
    ):
        if section0 is None:
            section0 = np.array([struct.unpack(">I", b"GRIB")[0], 0, 0, 2, 0])
        if section1 is None:
            section1 = np.zeros((13), dtype=np.int64)
        if np.all(section1 == 0):
            try:
                # Python >= 3.10
                section1[5:11] = datetime.datetime.fromtimestamp(0, datetime.UTC).timetuple()[:6]
            except AttributeError:
                # Python < 3.10
                section1[5:11] = datetime.datetime.utcfromtimestamp(0).timetuple()[:6]

        bases = list()
        if section3 is None:
            if "gdtn" in kwargs.keys():
                gdtn = kwargs["gdtn"]
                Gdt = templates.gdt_class_by_gdtn(gdtn)
                bases.append(Gdt)
                section3 = np.zeros((Gdt._len + 5), dtype=np.int64)
                section3[4] = gdtn
            else:
                raise ValueError("Must provide GRIB2 Grid Definition Template Number or section 3 array")
        else:
            gdtn = section3[4]
            Gdt = templates.gdt_class_by_gdtn(gdtn)
            bases.append(Gdt)

        if section4 is None:
            if "pdtn" in kwargs.keys():
                pdtn = kwargs["pdtn"]
                Pdt = templates.pdt_class_by_pdtn(pdtn)
                bases.append(Pdt)
                section4 = np.zeros((Pdt._len + 2), dtype=np.int64)
                section4[1] = pdtn
            else:
                raise ValueError("Must provide GRIB2 Production Definition Template Number or section 4 array")
        else:
            pdtn = section4[1]
            Pdt = templates.pdt_class_by_pdtn(pdtn)
            bases.append(Pdt)

        if section5 is None:
            if "drtn" in kwargs.keys():
                drtn = kwargs["drtn"]
                Drt = templates.drt_class_by_drtn(drtn)
                bases.append(Drt)
                section5 = np.zeros((Drt._len + 2), dtype=np.int64)
                section5[1] = drtn
            else:
                raise ValueError("Must provide GRIB2 Data Representation Template Number or section 5 array")
        else:
            drtn = section5[1]
            Drt = templates.drt_class_by_drtn(drtn)
            bases.append(Drt)

        # attempt to use existing Msg class if it has already been made with gdtn,pdtn,drtn combo
        try:
            Msg = _msg_class_store[f"{gdtn}:{pdtn}:{drtn}"]
        except KeyError:

            @dataclass(init=False, repr=False)
            class Msg(_Grib2Message, *bases):
                pass

            _msg_class_store[f"{gdtn}:{pdtn}:{drtn}"] = Msg

        return Msg(section0, section1, section2, section3, section4, section5, *args)


@dataclass
class _Grib2Message:
    """
    GRIB2 Message base class.
    """

    # GRIB2 Sections
    section0: NDArray = field(init=True, repr=False)
    section1: NDArray = field(init=True, repr=False)
    section2: bytes = field(init=True, repr=False)
    section3: NDArray = field(init=True, repr=False)
    section4: NDArray = field(init=True, repr=False)
    section5: NDArray = field(init=True, repr=False)
    bitMapFlag: templates.Grib2Metadata = field(init=True, repr=False, default=255)

    # Section 0 looked up attributes
    indicatorSection: NDArray = field(init=False, repr=False, default=templates.IndicatorSection())
    discipline: templates.Grib2Metadata = field(init=False, repr=False, default=templates.Discipline())

    # Section 1 looked up attributes
    identificationSection: NDArray = field(init=False, repr=False, default=templates.IdentificationSection())
    originatingCenter: templates.Grib2Metadata = field(init=False, repr=False, default=templates.OriginatingCenter())
    originatingSubCenter: templates.Grib2Metadata = field(init=False, repr=False, default=templates.OriginatingSubCenter())
    masterTableInfo: templates.Grib2Metadata = field(init=False, repr=False, default=templates.MasterTableInfo())
    localTableInfo: templates.Grib2Metadata = field(init=False, repr=False, default=templates.LocalTableInfo())
    significanceOfReferenceTime: templates.Grib2Metadata = field(init=False, repr=False, default=templates.SignificanceOfReferenceTime())
    year: int = field(init=False, repr=False, default=templates.Year())
    month: int = field(init=False, repr=False, default=templates.Month())
    day: int = field(init=False, repr=False, default=templates.Day())
    hour: int = field(init=False, repr=False, default=templates.Hour())
    minute: int = field(init=False, repr=False, default=templates.Minute())
    second: int = field(init=False, repr=False, default=templates.Second())
    refDate: datetime.datetime = field(init=False, repr=False, default=templates.RefDate())
    productionStatus: templates.Grib2Metadata = field(init=False, repr=False, default=templates.ProductionStatus())
    typeOfData: templates.Grib2Metadata = field(init=False, repr=False, default=templates.TypeOfData())

    # Section 3 looked up common attributes.  Other looked up attributes are available according
    # to the Grid Definition Template.
    gridDefinitionSection: NDArray = field(init=False, repr=False, default=templates.GridDefinitionSection())
    sourceOfGridDefinition: int = field(init=False, repr=False, default=templates.SourceOfGridDefinition())
    numberOfDataPoints: int = field(init=False, repr=False, default=templates.NumberOfDataPoints())
    interpretationOfListOfNumbers: templates.Grib2Metadata = field(init=False, repr=False, default=templates.InterpretationOfListOfNumbers())
    gridDefinitionTemplateNumber: templates.Grib2Metadata = field(init=False, repr=False, default=templates.GridDefinitionTemplateNumber())
    gridDefinitionTemplate: list = field(init=False, repr=False, default=templates.GridDefinitionTemplate())
    _earthparams: dict = field(init=False, repr=False, default=templates.EarthParams())
    _dxsign: float = field(init=False, repr=False, default=templates.DxSign())
    _dysign: float = field(init=False, repr=False, default=templates.DySign())
    _llscalefactor: float = field(init=False, repr=False, default=templates.LLScaleFactor())
    _lldivisor: float = field(init=False, repr=False, default=templates.LLDivisor())
    _xydivisor: float = field(init=False, repr=False, default=templates.XYDivisor())
    shapeOfEarth: templates.Grib2Metadata = field(init=False, repr=False, default=templates.ShapeOfEarth())
    earthShape: str = field(init=False, repr=False, default=templates.EarthShape())
    earthRadius: float = field(init=False, repr=False, default=templates.EarthRadius())
    earthMajorAxis: float = field(init=False, repr=False, default=templates.EarthMajorAxis())
    earthMinorAxis: float = field(init=False, repr=False, default=templates.EarthMinorAxis())
    resolutionAndComponentFlags: list = field(init=False, repr=False, default=templates.ResolutionAndComponentFlags())
    ny: int = field(init=False, repr=False, default=templates.Ny())
    nx: int = field(init=False, repr=False, default=templates.Nx())
    scanModeFlags: list = field(init=False, repr=False, default=templates.ScanModeFlags())
    projParameters: dict = field(init=False, repr=False, default=templates.ProjParameters())

    # Section 4
    productDefinitionTemplateNumber: templates.Grib2Metadata = field(init=False, repr=False, default=templates.ProductDefinitionTemplateNumber())
    productDefinitionTemplate: NDArray = field(init=False, repr=False, default=templates.ProductDefinitionTemplate())

    # Section 5 looked up common attributes.  Other looked up attributes are
    # available according to the Data Representation Template.
    numberOfPackedValues: int = field(init=False, repr=False, default=templates.NumberOfPackedValues())
    dataRepresentationTemplateNumber: templates.Grib2Metadata = field(init=False, repr=False, default=templates.DataRepresentationTemplateNumber())
    dataRepresentationTemplate: list = field(init=False, repr=False, default=templates.DataRepresentationTemplate())
    typeOfValues: templates.Grib2Metadata = field(init=False, repr=False, default=templates.TypeOfValues())

    def __copy__(self):
        """Shallow copy"""
        new = Grib2Message(
            self.section0,
            self.section1,
            self.section2,
            self.section3,
            self.section4,
            drtn=self.drtn,  # section5=self.section5,
            bitMapFlag=self.bitMapFlag.value,
        )
        # Preserve on-disk array reference for on-demand decoding
        new._ondiskarray = self._ondiskarray
        new._msgnum = self._msgnum
        new._deflist = self._deflist
        new._coordlist = self._coordlist
        new._auto_nans = self._auto_nans

        # Share the weak reference to data if already decoded
        new._data_ref = self._data_ref
        new.bitmap = self.bitmap
        return new

    def __deepcopy__(self, memo):
        """Deep copy"""
        new = Grib2Message(
            np.copy(self.section0),
            np.copy(self.section1),
            copy.deepcopy(self.section2),
            np.copy(self.section3),
            np.copy(self.section4),
            np.copy(self.section5),
            self.bitMapFlag.value,
        )
        memo[id(self)] = new

        new._msgnum = self._msgnum
        new._deflist = np.copy(self._deflist)
        new._coordlist = np.copy(self._coordlist)
        new._auto_nans = self._auto_nans

        # Handle data copy:
        # If the original has an active unpacked array OR no backing file, pin a copy
        arr = self._data_ref() if self._data_ref is not None else None
        if arr is not None:
            # We must assign to a strong reference or ensure setter accommodates pinned data
            copied_arr = np.copy(arr)
            new._data_pinned = copied_arr  # Holds strong ref so weakref doesn't die
            new._data_ref = weakref.ref(copied_arr)
        else:
            # Not yet decoded: clone the ondiskarray reference so it decodes on-demand
            new._ondiskarray = copy.copy(self._ondiskarray)
            new._data_pinned = None
            new._data_ref = None

        new.bitmap = None if self.bitmap is None else np.copy(self.bitmap)
        return new

    def __post_init__(self):
        """Set some attributes after init."""
        self._auto_nans = _AUTO_NANS
        self._coordlist = np.zeros((0), dtype=np.float32)
        # self._data = None
        self._data_ref = None
        self._data_pinned = None
        self._deflist = np.zeros((0), dtype=np.int64)
        self._msgnum = -1
        self._ondiskarray = None
        self._orig_section5 = np.copy(self.section5)
        self._signature = self._generate_signature()
        try:
            self._sha1_section3 = hashlib.sha1(self.section3).hexdigest()
        except TypeError:
            pass
        self.bitMapFlag = templates.Grib2Metadata(self.bitMapFlag, table="6.0")
        self.bitmap = None

    @property
    def variableIdentity(self):
        """Experimental structured variable identity for supported layouts."""
        from .chemistry_identity import identity_from_message

        return identity_from_message(self)

    @property
    def chemistryName(self):
        """Human chemistry concept and provenance for this message's selectors."""
        from .chemistry_identity import chemistry_name_from_message

        result, suffix = chemistry_name_from_message(self)
        return result

    @property
    def chemShortName(self):
        """Human-readable short name for the chemical species or aerosol type."""
        result = self.chemistryName
        if result is None or result.status != "defined" or result.short_name is None:
            return None
        return result.short_name

    @property
    def chemName(self):
        """Full human-readable name for the chemical species or aerosol type."""
        result = self.chemistryName
        if result is None or result.status != "defined":
            return None
        return result.name

    @property
    def canonicalName(self):
        """Readable chemistry name; exact reversible identity is `variableIdentity`."""
        if not self._isChemistryVariable:
            return self.variableIdentity.short_name
        from .tables.curated_product_names import curated_product_name

        product_name = curated_product_name(self.variableIdentity)
        if product_name is not None:
            return product_name
        from .chemistry_identity import chemistry_name_from_message

        result, suffix = chemistry_name_from_message(self)
        definition = self.parameterDefinition
        is_aerosol_template = "typeOfAerosol" in self.__dataclass_fields__
        is_ncep_chemistry = int(self.section4[2]) == 20 and int(self.section0[2]) == 0
        if is_ncep_chemistry:
            from .tables.chemistry_names import (
                ncep_aerosol_product_token,
                ncep_quantity_species_name,
                ncep_chemical_product_token,
            )

            if definition.status not in {"defined", "version-unverified"}:
                species = getattr(result, "short_name", None) or "chemistry"
                if species.startswith("aer_"):
                    species = species[4:]
                name = f"unmapped_{species}"
            elif is_aerosol_template and "typeOfAerosol" in self.__dataclass_fields__:
                value = self.typeOfAerosol
                aerosol_code = int(value.value if hasattr(value, "value") else value)
                species = ncep_aerosol_product_token(aerosol_code)
                name = ncep_quantity_species_name(int(self.section4[3]), species, definition.abbreviation or "")
            else:
                value = getattr(self, "constituentType", 65535)
                constituent = int(value.value if hasattr(value, "value") else value)
                species = ncep_chemical_product_token(constituent) or "unknownSpecies"
                name = ncep_quantity_species_name(int(self.section4[3]), species, definition.abbreviation or "")
        elif definition.abbreviation and definition.status in {"defined", "version-unverified"}:
            alias = definition.abbreviation
        else:
            if self.pdtn in tables.CHEMICAL_PDTNS or self._isChemical:
                alias = tables._build_chemical_shortname(self)
            elif self._isAerosol:
                alias = tables._build_aerosol_shortname(self)
            else:
                alias = self._varinfo[2]
            if not alias or "param" in alias.lower():
                alias = None
        if is_ncep_chemistry:
            name = f"{name}{suffix}"
        elif result is None or result.status != "defined" or result.short_name is None:
            name = alias or "unmapped_chemistry"
        elif alias == result.short_name or (alias and alias.startswith(result.short_name + "_")):
            name = f"{alias}{suffix}"
        else:
            species_name = result.short_name
            if is_aerosol_template and int(self.section4[2]) == 20 and species_name.startswith("aer_"):
                species_name = species_name[4:]
            name = f"{alias}_{species_name}{suffix}" if alias else f"unmapped_{species_name}{suffix}"
        qualifiers = []
        statistical_process = getattr(self, "statisticalProcess", None)
        if statistical_process is not None:
            code = int(statistical_process.value if hasattr(statistical_process, "value") else statistical_process)
            if code != 0:
                description = getattr(statistical_process, "definition", None)
                if description:
                    qualifiers.append(description.lower().replace(" ", "_"))
        statistical_operation = getattr(self, "typeOfStatisticalProcessing", None)
        if statistical_operation is not None:
            code = int(statistical_operation.value if hasattr(statistical_operation, "value") else statistical_operation)
            if code != 0:
                description = getattr(statistical_operation, "definition", None)
                if description:
                    qualifiers.append(description.lower().replace(" ", "_"))
        spatial_points = getattr(self, "numberOfDataPointsForSpatialProcessing", None)
        if spatial_points is not None and int(spatial_points) > 0:
            qualifiers.append(f"{int(spatial_points)}_points")
        source_sink = getattr(self, "sourceSinkIndicator", None)
        if source_sink is not None:
            code = int(source_sink.value if hasattr(source_sink, "value") else source_sink)
            if code != 255:
                from .tables.chemistry_names import _readable_slug, resolve_source_sink_description

                description, _, status = resolve_source_sink_description(
                    code,
                    center=int(self.section1[0]),
                    subcenter=int(self.section1[1]),
                    master_version=int(self.section1[2]),
                    local_version=int(self.section1[3]),
                )
                if status == "defined" and description:
                    if int(self.section4[2]) == 20:
                        qualifiers.append(f"{_readable_slug(description)}_s{code}")
                    else:
                        qualifiers.append(_readable_slug(description))
        return "_".join([name, *qualifiers]) if name and qualifiers else name

    def resolve_parameter(self, registry=None):
        """Resolve parameter metadata using this message's table context."""
        return tables.resolve_parameter(
            self.section0[2],
            self.section4[2],
            self.section4[3],
            center=self.section1[0],
            subcenter=self.section1[1],
            master_version=self.section1[2],
            local_version=self.section1[3],
            registry=registry,
        )

    @property
    def parameterDefinition(self):
        """Context-aware parameter definition and source information."""
        return self.resolve_parameter()

    def resolve_code(self, table, code, registry=None):
        """Resolve a code-table value using this message's table context."""
        return tables.resolve_code(
            table,
            code,
            center=self.section1[0],
            subcenter=self.section1[1],
            master_version=self.section1[2],
            local_version=self.section1[3],
            registry=registry,
        )

    @property
    def _isChemistryVariable(self):
        return self._isAerosol or self._isChemical or (int(self.section0[2]) == 0 and self.parameterCategory in {13, 14, 20})

    @property
    def _isNDFD(self):
        """Check if GRIB2 message is from NWS NDFD"""
        return np.all(self.section1[0:2] == [8, 65535])

    @property
    def _isAerosol(self):
        """Check if GRIB2 message contains aerosol data"""
        is_aero_template = self.productDefinitionTemplateNumber.value in tables.AEROSOL_PDTNS
        is_aero_param = (self.parameterCategory in {13, 20}) and (self.parameterNumber in tables.AEROSOL_PARAMS)
        # Check table 4.205 aerosol presence
        is_aero_type = self.parameterCategory == 205 and self.parameterNumber == 1
        return is_aero_template or is_aero_param or is_aero_type

    @property
    def _isChemical(self):
        """Check if GRIB2 message contains chemical data"""
        is_chem_template = self.productDefinitionTemplateNumber.value in tables.CHEMICAL_PDTNS
        is_chem_param = self.parameterCategory == 20
        return is_chem_template or is_chem_param

    @property
    def gdtn(self):
        """Return Grid Definition Template Number"""
        return self.section3[4]

    @property
    def gdt(self):
        """Return Grid Definition Template."""
        return self.gridDefinitionTemplate

    @property
    def pdtn(self):
        """Return Product Definition Template Number."""
        return self.section4[1]

    @property
    def pdt(self):
        """Return Product Definition Template."""
        return self.productDefinitionTemplate

    @property
    def drtn(self):
        """Return Data Representation Template Number."""
        return self.section5[1]

    @property
    def drt(self):
        """Return Data Representation Template."""
        return self.dataRepresentationTemplate

    @property
    def pdy(self):
        """Return the PDY ('YYYYMMDD')."""
        return "".join([str(i) for i in self.section1[5:8]])

    @property
    def griddef(self):
        """Return a Grib2GridDef instance for a GRIB2 message."""
        return Grib2GridDef.from_section3(self.section3)

    @property
    def lats(self):
        """Return grid latitudes."""
        return self.latlons()[0]

    @property
    def lons(self):
        """Return grid longitudes."""
        return self.latlons()[1]

    @property
    def min(self):
        """Return minimum value of data."""
        return np.nanmin(self.data)

    @property
    def max(self):
        """Return maximum value of data."""
        return np.nanmax(self.data)

    @property
    def mean(self):
        """Return mean value of data."""
        return np.nanmean(self.data)

    @property
    def median(self):
        """Return median value of data."""
        return np.nanmedian(self.data)

    @property
    def shape(self):
        """Return shape of data."""
        return self.griddef.shape

    def __repr__(self):
        """
        Return an unambiguous string representation of the object.

        Returns
        -------
        repr
            A string representation of the object, including information from
            sections 0, 1, 3, 4, 5, and 6.
        """
        info = ""
        for sect in [0, 1, 3, 4, 5, 6]:
            for k, v in self.attrs_by_section(sect, values=True).items():
                info += f"Section {sect}: {k} = {v}\n"
        return info

    def __str__(self):
        """
        Return a readable string representation of the object.

        Returns
        -------
        str
            A formatted string representation of the object, including
            selected attributes.
        """
        pdtn = self.pdtn
        prefix = f"{self._msgnum}:d={self.refDate}:{self.shortName}:{self.fullName}"

        if pdtn in {5, 9}:
            return f"{prefix} (%):{self.level}:{self.leadTime}:{self.duration}:{self.threshold} ({self.parameterUnits})"

        if pdtn in {6, 10}:
            percentile = utils.percentile_string(self.percentileValue)
            return f"{prefix} ({self.units}):{self.level}:{self.leadTime}:{self.duration}:{percentile}"

        if pdtn == 8:
            return f"{prefix} ({self.units}):{self.level}:{self.leadTime}:{self.duration} {self.statisticalProcess.definition}"

        return f"{prefix} ({self.units}):{self.level}:{self.leadTime}"

    def _generate_signature(self):
        """Generature SHA-1 hash string from GRIB2 integer sections."""
        digest = hashlib.sha1(
            np.concatenate(
                (
                    self.section0,
                    self.section1,
                    self.section3,
                    self.section4,
                    self.section5,
                )
            )
        )
        digest.update(self._coordlist.tobytes())
        return digest.hexdigest()

    def attrs_by_section(self, sect: int, values: bool = False):
        """
        Provide a tuple of attribute names for the given GRIB2 section.

        Parameters
        ----------
        sect
            The GRIB2 section number.
        values
            Optional (default is `False`) argument to return attributes values.

        Returns
        -------
        attrs_by_section
            A list of attribute names or dict of name:value pairs if `values =
            True`.
        """
        if sect in {0, 1, 6}:
            attrs = templates._section_attrs[sect]
        elif sect in {3, 4, 5}:

            def _find_class_index(n):
                _key = {3: "Grid", 4: "Product", 5: "Data"}
                for i, c in enumerate(self.__class__.__mro__):
                    if _key[n] in c.__name__:
                        return i
                else:
                    return []

            if sys.version_info.minor <= 8:
                attrs = templates._section_attrs[sect] + [a for a in dir(self.__class__.__mro__[_find_class_index(sect)]) if not a.startswith("_")]
            else:
                attrs = templates._section_attrs[sect] + self.__class__.__mro__[_find_class_index(sect)]._attrs()
        else:
            attrs = []
        if values:
            return {k: getattr(self, k) for k in attrs}
        else:
            return attrs

    def copy(self, deep: bool = True):
        """Returns a copy of this Grib2Message.

        When `deep=True`, a copy is made of each of the GRIB2 section arrays and
        the data are unpacked from the source object and copied into the new
        object. Otherwise, a shallow copy of each array is performed and no data
        are copied.

        Parameters
        ----------
        deep : bool, default: True
            Whether each GRIB2 section array and data are copied onto
            the new object. Default is True.

        Returns
        -------
        object : Grib2Message
            New Grib2Message object.

            .. versionadded:: 2.6.0
        """
        return copy.deepcopy(self) if deep else copy.copy(self)

    def pack(self):
        """
        Pack GRIB2 section data into a binary message.

        It is the user's responsibility to populate the GRIB2 section
        information with appropriate metadata.
        """
        if len(self.section4) < 2:
            raise ValueError("Product definition template section is incomplete.")
        issue = tables.native_template_issue(self.pdtn, g2clib.__version__)
        if issue:
            raise UnsupportedProductDefinitionTemplateError(issue)
        try:
            minimum_length = templates.pdt_class_by_pdtn(self.pdtn)._len + 2
        except KeyError as exc:
            raise ValueError(f"Unsupported product definition template {self.pdtn}.") from exc
        if len(self.section4) < minimum_length:
            raise ValueError(
                f"Product definition template {self.pdtn} requires at least {minimum_length - 2} entries; received {len(self.section4) - 2}."
            )

        if self.pdtn in {58, 67}:
            count = int(self.section4[8])
            if not 0 <= count <= 255 or len(self.section4) < minimum_length + 2 * count:
                raise ValueError(f"Product definition template 4.{self.pdtn} has incomplete distribution parameters.")
            if self.pdtn == 67 and self.numberOfTimeRanges != 1:
                raise UnsupportedProductDefinitionTemplateError("Product definition template 4.67 requires exactly one statistical time range.")
        if self.pdtn in {8, 42, 43, 46, 47, 78, 79, 82, 83, 84, 85}:
            range_index = templates.NumberOfTimeRanges._key[self.pdtn] + 2
            count = int(self.section4[range_index])
            if not 1 <= count <= 255:
                raise ValueError("Statistical time range count must be between 1 and 255.")
            required_length = minimum_length + 6 * (count - 1)
            if len(self.section4) < required_length:
                raise ValueError("Product definition template lacks the declared statistical time range entries.")

        try:
            coordlist = np.asarray(self._coordlist, dtype=np.float32)
        except (TypeError, ValueError, OverflowError) as exc:
            raise ValueError("Optional product coordinates must be numeric values.") from exc
        if coordlist.ndim != 1 or len(coordlist) > 65535:
            raise ValueError("Optional product coordinates must be a one-dimensional list of at most 65535 values.")

        # Create beginning of packed binary message with section 0 and 1 data.
        self._sections = []
        self._msg, self._pos = g2clib.grib2_create(self.indicatorSection[2:4], self.identificationSection)
        self._sections += [0, 1]

        # Add section 2 if present.
        if isinstance(self.section2, bytes) and len(self.section2) > 0:
            self._msg, self._pos = g2clib.grib2_addlocal(self._msg, self.section2)
            self._sections.append(2)

        # Add section 3.
        self.section3[1] = self.nx * self.ny
        self._msg, self._pos = g2clib.grib2_addgrid(
            self._msg,
            self.gridDefinitionSection,
            self.gridDefinitionTemplate,
            self._deflist,
        )
        self._sections.append(3)

        # Prepare data.
        try:
            field = np.copy(self.data)
        except ValueError:
            raise ValueError("Grib2Message object has no data, thus it cannot be packed.")
        if self.scanModeFlags is not None:
            if self.scanModeFlags[3]:
                fieldsave = field.astype("f")  # Casting makes a copy
                field[1::2, :] = fieldsave[1::2, ::-1]
        fld = field.astype("f")

        # Prepare bitmap, if necessary
        bitmapflag = self.bitMapFlag.value
        if bitmapflag == 0:
            if self.bitmap is not None:
                bmap = np.ravel(self.bitmap).astype(DEFAULT_NUMPY_INT)
            else:
                bmap = np.ravel(np.where(np.isnan(fld), 0, 1)).astype(DEFAULT_NUMPY_INT)
        else:
            bmap = None

        # Prepare data for packing if nans are present
        fld = np.ravel(fld)
        if bitmapflag in {0, 254}:
            fld = np.where(np.isnan(fld), 0, fld)
        else:
            if np.isnan(fld).any():
                if hasattr(self, "priMissingValue"):
                    fld = np.where(np.isnan(fld), self.priMissingValue, fld)
            if hasattr(self, "_missvalmap"):
                if hasattr(self, "priMissingValue"):
                    fld = np.where(self._missvalmap == 1, self.priMissingValue, fld)
                if hasattr(self, "secMissingValue"):
                    fld = np.where(self._missvalmap == 2, self.secMissingValue, fld)

        # Add sections 4, 5, 6, and 7.
        self._msg, self._pos = g2clib.grib2_addfield(
            self._msg,
            self.pdtn,
            self.productDefinitionTemplate,
            coordlist,
            self.drtn,
            self.dataRepresentationTemplate,
            fld,
            bitmapflag,
            bmap,
        )
        self._sections.append(4)
        self._sections.append(5)
        self._sections.append(6)
        self._sections.append(7)

        # Finalize GRIB2 message with section 8.
        self._msg, self._pos = g2clib.grib2_end(self._msg)
        self._sections.append(8)
        self.section0[-1] = len(self._msg)

    @property
    def data(self) -> np.ndarray:
        """Access the unpacked data values."""
        # 1. Check pinned strong reference first (for in-memory created messages)
        if self._data_pinned is not None:
            return self._data_pinned

        # 2. Check weak reference (for file-backed messages)
        arr = self._data_ref() if self._data_ref is not None else None
        if arr is not None:
            return arr

        # 3. If missing but ondiskarray exists, decode from disk on demand
        if self._ondiskarray is not None:
            arr = np.asarray(self._ondiskarray)
            self._data_ref = weakref.ref(arr)
            return arr

        raise ValueError("Grib2Message object has no data.")

    @data.setter
    def data(self, arr):
        if not isinstance(arr, np.ndarray):
            raise ValueError("Grib2Message data only supports numpy arrays")
        if self.nx == 0 and self.ny == 0:
            self.ny = arr.shape[0]
            self.nx = arr.shape[1]
        if arr.shape != (self.ny, self.nx):
            raise ValueError(f"Data shape mismatch: expected ({self.ny}, {self.nx}), got {arr.shape}")
        if not arr.flags["C_CONTIGUOUS"]:
            arr = np.ascontiguousarray(arr, dtype=np.float32)

        # If this message is not tied to a file on disk, we MUST pin it strongly
        # so the data does not evaporate immediately.
        if self._ondiskarray is None:
            self._data_pinned = arr
            self._data_ref = None
        else:
            # If user explicitly sets custom data on a file-backed message,
            # pin it too because disk data no longer represents this message.
            self._data_pinned = arr
            self._data_ref = None

    @property
    def _data(self):
        """Backward-compatible view of whether unpacked data is currently held."""
        if self._data_pinned is not None:
            return self._data_pinned
        if self._data_ref is not None:
            return self._data_ref()
        return None

    def flush_data(self):
        """
        Flush the unpacked data values from the Grib2Message object.
        """
        # Only allow flushing if we have a backing file to reload from
        if self._ondiskarray is not None:
            self._data_pinned = None
            self._data_ref = None
        else:
            # In-memory message with no backing file cannot be reloaded
            self._data_pinned = None
            self._data_ref = None

        self.bitmap = None
        if hasattr(self, "_missvalmap"):
            del self._missvalmap

    def __getitem__(self, item):
        return self.data[item]

    def __setitem__(self, item):
        raise NotImplementedError("assignment of data not supported via setitem")

    def latlons(self, *args, **kwrgs):
        """Alias for `grib2io.Grib2Message.grid` method."""
        return self.grid(*args, **kwrgs)

    def grid(self, unrotate: bool = True):
        """
        Return lats,lons (in degrees) of grid.

        Currently can handle reg. lat/lon,cglobal Gaussian, mercator,
        stereographic, lambert conformal, albers equal-area, space-view and
        azimuthal equidistant grids.

        Parameters
        ----------
        unrotate
            If `True` [DEFAULT], and grid is rotated lat/lon, then unrotate the
            grid, otherwise `False`, do not.

        Returns
        -------
        lats, lons : numpy.ndarray
            Returns two numpy.ndarrays with dtype=numpy.float32 of grid
            latitudes and longitudes in units of degrees.
        """
        if self._sha1_section3 in _latlon_datastore.keys():
            return (
                _latlon_datastore[self._sha1_section3]["latitude"],
                _latlon_datastore[self._sha1_section3]["longitude"],
            )
        gdtn = self.gridDefinitionTemplateNumber.value
        reggrid = self.gridDefinitionSection[2] == 0  # This means regular 2-d grid
        if gdtn == 0:
            # Regular lat/lon grid
            lon1, lat1 = self.longitudeFirstGridpoint, self.latitudeFirstGridpoint
            lon2, lat2 = self.longitudeLastGridpoint, self.latitudeLastGridpoint
            dlon = self.gridlengthXDirection
            if lon2 < lon1 and dlon < 0:
                lon1 = -lon1
            lats = np.linspace(lat1, lat2, self.ny)
            if reggrid:
                lons = np.linspace(lon1, lon2, self.nx)
            else:
                lons = np.linspace(lon1, lon2, self.ny * 2)
            lons, lats = np.meshgrid(lons, lats)  # Make 2-d arrays.
        elif gdtn == 1:  # Rotated Lat/Lon grid
            pj = pyproj.Proj(self.projParameters)
            lat1, lon1 = self.latitudeFirstGridpoint, self.longitudeFirstGridpoint
            lat2, lon2 = self.latitudeLastGridpoint, self.longitudeLastGridpoint
            if lon1 > 180.0:
                lon1 -= 360.0
            if lon2 > 180.0:
                lon2 -= 360.0
            lats = np.linspace(lat1, lat2, self.ny)
            lons = np.linspace(lon1, lon2, self.nx)
            lons, lats = np.meshgrid(lons, lats)  # Make 2-d arrays.
            if unrotate:
                from grib2io.utils import rotated_grid

                lats, lons = rotated_grid.unrotate(
                    lats,
                    lons,
                    self.anglePoleRotation,
                    self.latitudeSouthernPole,
                    self.longitudeSouthernPole,
                )
        elif gdtn == 40:  # Gaussian grid (only works for global!)
            from grib2io.utils.gauss_grid import gaussian_latitudes

            lon1, lat1 = self.longitudeFirstGridpoint, self.latitudeFirstGridpoint
            lon2, lat2 = self.longitudeLastGridpoint, self.latitudeLastGridpoint
            nlats = self.ny
            if not reggrid:  # Reduced Gaussian grid.
                nlons = 2 * nlats
                dlon = 360.0 / nlons
            else:
                nlons = self.nx
                dlon = self.gridlengthXDirection
            lons = np.linspace(lon1, lon2, nlons)
            # Compute Gaussian lats (north to south)
            lats = gaussian_latitudes(nlats)
            if lat1 < lat2:  # reverse them if necessary
                lats = lats[::-1]
            lons, lats = np.meshgrid(lons, lats)
        elif gdtn in {10, 20, 30, 31, 110}:
            # Mercator, Lambert Conformal, Stereographic, Albers Equal Area,
            # Azimuthal Equidistant
            dx, dy = self.gridlengthXDirection, self.gridlengthYDirection
            lon1, lat1 = self.longitudeFirstGridpoint, self.latitudeFirstGridpoint
            pj = pyproj.Proj(self.projParameters)
            llcrnrx, llcrnry = pj(lon1, lat1)
            x = llcrnrx + dx * np.arange(self.nx)
            y = llcrnry + dy * np.arange(self.ny)
            x, y = np.meshgrid(x, y)
            lons, lats = pj(x, y, inverse=True)
        elif gdtn == 90:
            # Satellite Projection
            dx = self.gridlengthXDirection
            dy = self.gridlengthYDirection
            pj = pyproj.Proj(self.projParameters)
            x = dx * np.indices((self.ny, self.nx), "f")[1, :, :]
            x -= 0.5 * x.max()
            y = dy * np.indices((self.ny, self.nx), "f")[0, :, :]
            y -= 0.5 * y.max()
            lons, lats = pj(x, y, inverse=True)
            # Set lons,lats to 1.e30 where undefined
            abslons = np.fabs(lons)
            abslats = np.fabs(lats)
            lons = np.where(abslons < 1.0e20, lons, 1.0e30)
            lats = np.where(abslats < 1.0e20, lats, 1.0e30)
        elif gdtn == 32769:
            # Special NCEP Grid, Rotated Lat/Lon, Arakawa E-Grid (Non-Staggered)
            from grib2io.utils import arakawa_rotated_grid

            di, dj = 0.0, 0.0
            do_180 = False
            idir = 1 if self.scanModeFlags[0] == 0 else -1
            jdir = -1 if self.scanModeFlags[1] == 0 else 1
            0 if self.resolutionAndComponentFlags[4] == 0 else 1
            la1 = self.latitudeFirstGridpoint
            lo1 = self.longitudeFirstGridpoint
            clon = self.longitudeCenterGridpoint
            clat = self.latitudeCenterGridpoint
            lasp = clat - 90.0
            losp = clon
            llat, llon = arakawa_rotated_grid.ll2rot(la1, lo1, lasp, losp)
            la2, lo2 = arakawa_rotated_grid.rot2ll(-llat, -llon, lasp, losp)
            rlat = -llat
            rlon = -llon
            if self.nx == 1:
                di = 0.0
            elif idir == 1:
                ti = rlon
                while ti < llon:
                    ti += 360.0
                di = (ti - llon) / float(self.nx - 1)
            else:
                ti = llon
                while ti < rlon:
                    ti += 360.0
                di = (ti - rlon) / float(self.nx - 1)
            if self.ny == 1:
                dj = 0.0
            else:
                dj = (rlat - llat) / float(self.ny - 1)
                if dj < 0.0:
                    dj = -dj
            if idir == 1:
                if llon > rlon:
                    llon -= 360.0
                if llon < 0 and rlon > 0:
                    do_180 = True
            else:
                if rlon > llon:
                    rlon -= 360.0
                if rlon < 0 and llon > 0:
                    do_180 = True
            xlat1d = llat + (np.arange(self.ny) * jdir * dj)
            xlon1d = llon + (np.arange(self.nx) * idir * di)
            xlons, xlats = np.meshgrid(xlon1d, xlat1d)
            rot2ll_vectorized = np.vectorize(arakawa_rotated_grid.rot2ll)
            lats, lons = rot2ll_vectorized(xlats, xlons, lasp, losp)
            if do_180:
                lons = np.where(lons > 180.0, lons - 360.0, lons)
            vector_rotation_angles_vectorized = np.vectorize(arakawa_rotated_grid.vector_rotation_angles)
            rots = vector_rotation_angles_vectorized(lats, lons, clat, losp, xlats)
            del xlat1d, xlon1d, xlats, xlons
        else:
            raise ValueError("Unsupported grid")

        _latlon_datastore[self._sha1_section3] = dict(latitude=lats, longitude=lons)
        try:
            _latlon_datastore[self._sha1_section3]["vector_rotation_angles"] = rots
        except NameError:
            pass

        return lats, lons

    def map_keys(self):
        """
        Unpack data grid replacing integer values with strings.

        These types of fields are categorical or classifications where data
        values do not represent an observable or predictable physical quantity.
        An example of such a field would be [Dominant Precipitation Type -
        DPTYPE](https://www.nco.ncep.noaa.gov/pmb/docs/grib2/grib2_doc/grib2_table4-201.shtml)

        Returns
        -------
        map_keys
            numpy.ndarray of string values per element.
        """
        hold_auto_nans = _AUTO_NANS
        set_auto_nans(False)

        if (np.all(self.section1[0:2] == [7, 14]) and self.shortName == "PWTHER") or (self._isNDFD and self.shortName in {"WX", "WWA"}):
            keys = utils.decode_wx_strings(self.section2)
            if hasattr(self, "priMissingValue") and self.priMissingValue not in [
                None,
                0,
            ]:
                keys[int(self.priMissingValue)] = "Missing"
            if hasattr(self, "secMissingValue") and self.secMissingValue not in [
                None,
                0,
            ]:
                keys[int(self.secMissingValue)] = "Missing"
            u, inv = np.unique(self.data, return_inverse=True)
            fld = np.array([keys[x] for x in u])[inv].reshape(self.data.shape)
        else:
            # For data whose units are defined in a code table (i.e. classification or mask)
            tblname = re.findall(r"\d\.\d+", self.units, re.IGNORECASE)[0]
            fld = self.data.astype(np.int32).astype(str)
            tbl = tables.get_table(tblname, expand=True)
            for val in np.unique(fld):
                fld = np.where(fld == val, tbl[val], fld)
        set_auto_nans(hold_auto_nans)
        return fld

    def to_bytes(self, validate: bool = True):
        """
        Return packed GRIB2 message in bytes format.

        This will be useful for exporting data in non-file formats. For example,
        can be used to output grib data directly to S3 using the boto3 client
        without the need to write a temporary file to upload first.

        Parameters
        ----------
        validate: default=True
            If `True` (DEFAULT), validates first/last four bytes for proper
            formatting, else returns None. If `False`, message is output as is.

        Returns
        -------
        to_bytes
            Returns GRIB2 formatted message as bytes.
        """
        if hasattr(self, "_msg"):
            if validate:
                if self.validate():
                    return self._msg
                else:
                    return None
            else:
                return self._msg
        else:
            return None

    def interpolate(self, method, grid_def_out, method_options=None, drtn=None, num_threads=1):
        """
        Grib2Message Interpolator

        Performs spatial interpolation via the [NCEPLIBS-ip
        library](https://github.com/NOAA-EMC/NCEPLIBS-ip). This interpolate
        method only supports scalar interpolation. If you need to perform
        vector interpolation, use the module-level `grib2io.interpolate`
        function.

        Parameters
        ----------
        method
            Interpolate method to use. This can either be an integer or string
            using the following mapping:

            | Interpolate Scheme | Integer Value |
            | :---:              | :---:         |
            | 'bilinear'         | 0             |
            | 'bicubic'          | 1             |
            | 'neighbor'         | 2             |
            | 'budget'           | 3             |
            | 'spectral'         | 4             |
            | 'neighbor-budget'  | 6             |

        grid_def_out : grib2io.Grib2GridDef
            Grib2GridDef object of the output grid.
        method_options : list of ints, optional
            Interpolation options. See the NCEPLIBS-ip documentation for
            more information on how these are used.
        drtn
            Data Representation Template to be used for the returned
            interpolated GRIB2 message. When `None`, the data representation
            template of the source GRIB2 message is used. Once again, it is the
            user's responsibility to properly set the Data Representation
            Template attributes.
        num_threads : int, optional
            Number of OpenMP threads to use for interpolation. The default
            value is 1. If NCEPLIBS-ip and grib2io's iplib extension module
            was not built with OpenMP, then this keyword argument and value
            will have no impact.

        Returns
        -------
        interpolate
            If interpolating to a grid, a new Grib2Message object is returned.
            The GRIB2 metadata of the new Grib2Message object is identical to
            the input except where required to be different because of the new
            grid specs and possibly a new data representation template.

            If interpolating to station points, the interpolated data values are
            returned as a numpy.ndarray.
        """
        section0 = self.section0
        section0[-1] = 0
        gds = [0, grid_def_out.npoints, 0, 255, grid_def_out.gdtn]
        section3 = np.concatenate((gds, grid_def_out.gdt))
        drtn = self.drtn if drtn is None else drtn

        msg = Grib2Message(
            section0,
            self.section1,
            self.section2,
            section3,
            self.section4,
            None,
            self.bitMapFlag.value,
            drtn=drtn,
        )

        msg._msgnum = -1
        msg._deflist = self._deflist
        msg._coordlist = self._coordlist
        if msg.typeOfValues == 0:
            pass
        elif msg.typeOfValues == 1:
            pass
        newdata = interpolate(
            self.data,
            method,
            Grib2GridDef.from_section3(self.section3),
            grid_def_out,
            method_options=method_options,
            num_threads=num_threads,
        ).reshape(msg.ny, msg.nx)
        msg.section5[0] = grid_def_out.npoints
        # msg._data = newdata.astype(np.float32)
        msg.data = newdata.astype(np.float32)
        return msg

    def subset(self, lats, lons):
        """
        Return a spatial subset.

        Currently only supports regular grids of the following types:

        | Grid Type                                                    | gdtn  |
        | :---:                                                        | :---: |
        | Latitude/Longitude, Equidistant Cylindrical, or Plate Carree | 0     |
        | Rotated Latitude/Longitude                                   | 1     |
        | Mercator                                                     | 10    |
        | Polar Stereographic                                          | 20    |
        | Lambert Conformal                                            | 30    |
        | Albers Equal-Area                                            | 31    |
        | Gaussian Latitude/Longitude                                  | 40    |
        | Equatorial Azimuthal Equidistant Projection                  | 110   |

        Parameters
        ----------
        lats
            List or tuple of latitudes.  The minimum and maximum latitudes will
            be used to define the southern and northern boundaries.

            The order of the latitudes is not important.  The function will
            determine which is the minimum and maximum.

            The latitudes should be in decimal degrees with 0.0 at the equator,
            positive values in the northern hemisphere increasing to 90, and
            negative values in the southern hemisphere decreasing to -90.
        lons
            List or tuple of longitudes.  The minimum and maximum longitudes
            will be used to define the western and eastern boundaries.

            The order of the longitudes is not important.  The function will
            determine which is the minimum and maximum.

            GRIB2 longitudes should be in decimal degrees with 0.0 at the prime
            meridian, positive values increasing eastward to 360.  There are no
            negative GRIB2 longitudes.

            The typical west longitudes that start at 0.0 at the prime meridian
            and decrease to -180 westward, are converted to GRIB2 longitudes by
            '360 - (absolute value of the west longitude)' where typical
            eastern longitudes are unchanged as GRIB2 longitudes.

        Returns
        -------
        subset
            A spatial subset of a GRIB2 message.
        """
        if self.gdtn not in [0, 1, 10, 20, 30, 31, 40, 110]:
            raise ValueError(
                """

Subset only works for
    Latitude/Longitude, Equidistant Cylindrical, or Plate Carree (gdtn=0)
    Rotated Latitude/Longitude (gdtn=1)
    Mercator (gdtn=10)
    Polar Stereographic (gdtn=20)
    Lambert Conformal (gdtn=30)
    Albers Equal-Area (gdtn=31)
    Gaussian Latitude/Longitude (gdtn=40)
    Equatorial Azimuthal Equidistant Projection (gdtn=110)

"""
            )

        if self.nx == 0 or self.ny == 0:
            raise ValueError(
                """

Subset only works for regular grids.

"""
            )

        newmsg = Grib2Message(
            np.copy(self.section0),
            np.copy(self.section1),
            np.copy(self.section2),
            np.copy(self.section3),
            np.copy(self.section4),
            np.copy(self.section5),
        )

        msg_latitude, inlons = self.grid()

        if lats is None:
            lats = (msg_latitude.flatten()[-1], msg_latitude.flatten()[0])

        lats = (min(lats), max(lats))

        if lons is None:
            lons = (inlons.flatten()[0], inlons.flatten()[-1])

        lons = (min(lons), max(lons))

        # Internally work in common lon data representation (0->360 positive eastward from 0)
        lons = np.mod(np.array(lons) + 360, 360)
        msg_longitude = np.mod(inlons + 360, 360)

        spatial.verify_lat_lon_bounds(lats, lons)

        snap_first_point = spatial.snap_to_nearest_cell_center(msg_latitude, msg_longitude, lats[0], lons[0])
        snap_last_point = spatial.snap_to_nearest_cell_center(msg_latitude, msg_longitude, lats[1], lons[1])
        lats = (snap_first_point[0], snap_last_point[0])
        lons = (snap_first_point[1], snap_last_point[1])

        if len(msg_latitude.shape) == 2:
            mask_lats = np.any((msg_latitude >= lats[0]) & (msg_latitude <= lats[1]), axis=1)
        else:
            mask_lats = np.any((msg_latitude >= lats[0]) & (msg_latitude <= lats[1]), axis=0)
        mask_lons = np.any((msg_longitude >= lons[0]) & (msg_longitude <= lons[1]), axis=0)

        newlats = msg_latitude[mask_lats, :][:, mask_lons]
        newlons = msg_longitude[mask_lats, :][:, mask_lons]

        setattr(newmsg, "latitudeFirstGridpoint", newlats.flatten()[0])
        setattr(newmsg, "longitudeFirstGridpoint", newlons.flatten()[0])
        setattr(newmsg, "nx", np.count_nonzero(mask_lons))
        setattr(newmsg, "ny", np.count_nonzero(mask_lats))

        # Set *LastGridpoint attributes even if only used for gdtn=[0, 1, 40].
        # Even though unnecessary for some supported grid types, it won't
        # affect a grib2io message to set them.
        setattr(newmsg, "latitudeLastGridpoint", newlats.flatten()[-1])
        setattr(newmsg, "longitudeLastGridpoint", newlons.flatten()[-1])

        setattr(
            newmsg,
            "data",
            self.data[mask_lats, :][:, mask_lons],
        )

        # Need to reset the '_sha1_section3' attribute to the hash of section 3
        # so the '.grid()' method ignores the cached lat/lon and instead
        # force the '.grid()' method to recompute the lat/lon values for the
        # new, subsetted grid.
        newmsg._sha1_section3 = hashlib.sha1(newmsg.section3).hexdigest()
        newmsg.grid()

        return newmsg

    def validate(self):
        """
        Validate a complete GRIB2 message.

        The g2c library does its own internal validation when g2_gribend() is called, but
        we will check in grib2io also. The validation checks if the first 4 bytes in
        self._msg is 'GRIB' and '7777' as the last 4 bytes and that the message length in
        section 0 equals the length of the packed message.

        Returns
        -------
        `True` if the packed GRIB2 message is complete and well-formed, `False` otherwise.
        """
        valid = False
        if hasattr(self, "_msg"):
            if self._msg[0:4] + self._msg[-4:] == b"GRIB7777":
                if self.section0[-1] == len(self._msg):
                    valid = True
        return valid


@dataclass
class Grib2MessageOnDiskArray:
    shape: str
    ndim: str
    dtype: str
    filehandle: open
    msg: Grib2Message
    offset: int
    bitmap_offset: int
    data_offset: int

    def __array__(self, dtype=None):
        return np.asarray(
            _data(self.filehandle, self.msg, self.bitmap_offset, self.data_offset),
            dtype=dtype,
        )


def _data(
    filehandle: open,
    msg: Grib2Message,
    bitmap_offset: Optional[int],
    data_offset: int,
) -> np.array:
    """
    Returns an unpacked data grid.

    Parameters
    ----------
    filehandle
        A filehandle object pointing to a GRIB2 message.
    msg
        A Grib2Message object.
    bitmap_offset
        The offset to the beginning of the bitmap section.
    data_offset
        The offset to the beginning of the data section.

    Returns
    -------
    numpy.ndarray
        A numpy.ndarray with shape (ny,nx). By default the array
        dtype=np.float32, but could be np.int32 if Grib2Message.typeOfValues is
        integer.
    """
    gds = msg.section3[0:5]
    gdt = msg.section3[5:]
    drt = msg._orig_section5[2:]
    nx, ny = msg.nx, msg.ny

    # Set the fill value according to how we are handling missing values
    msg._auto_nans = _AUTO_NANS
    if msg._auto_nans:
        fill_value = np.nan
    else:
        if hasattr(msg, "typeOfMissingValueManagement"):
            fill_value = msg.priMissingValue if hasattr(msg, "priMissingValue") else np.nan
        else:
            fill_value = np.nan

    # Read bitmap data.
    if bitmap_offset is not None:
        # Position file pointer to the beginning of bitmap section.
        filehandle.seek(bitmap_offset)
        bmap_size, num = struct.unpack(">IB", filehandle.read(5))
        filehandle.seek(filehandle.tell() - 5)
        ipos = 0
        bmapflag, bmap, ipos = g2clib.unpack6(filehandle.read(bmap_size), msg.section3[1])
        if bmap is not None:
            msg.bitmap = bmap.reshape((ny, nx)).astype(np.int8)

    if hasattr(msg, "scanModeFlags"):
        scanModeFlags = msg.scanModeFlags
        storageorder = "F" if scanModeFlags[2] else "C"

    # Position file pointer to the beginning of data section.
    filehandle.seek(data_offset)
    data_size, secnum = struct.unpack(">IB", filehandle.read(5))
    assert secnum == 7
    filehandle.seek(filehandle.tell() - 5)
    ipos = 0
    npvals = msg.numberOfPackedValues
    ngrdpts = msg.numberOfDataPoints
    fld1, ipos = g2clib.unpack7(
        filehandle.read(data_size),
        msg.gdtn,
        gdt,
        msg.drtn,
        drt,
        npvals,
        storageorder=storageorder,
    )

    # Handle the missing values
    if msg.bitMapFlag in {0, 254}:
        # Bitmap
        fill_value = np.nan  # If bitmap, use nans
        fld = np.full((ngrdpts), fill_value, dtype=np.float32)
        np.put(fld, np.nonzero(bmap), fld1)
    else:
        # No bitmap, check missing values
        if hasattr(msg, "typeOfMissingValueManagement"):
            if msg.typeOfMissingValueManagement in {1, 2}:
                msg._missvalmap = np.zeros(fld1.shape, dtype=np.int8)
                if hasattr(msg, "priMissingValue") and msg.priMissingValue is not None:
                    if msg._auto_nans:
                        fill_value = np.nan
                    msg._missvalmap = np.where(fld1 == msg.priMissingValue, 1, msg._missvalmap)
                    fld1 = np.where(msg._missvalmap == 1, fill_value, fld1)
            if msg.typeOfMissingValueManagement == 2:
                if hasattr(msg, "secMissingValue") and msg.secMissingValue is not None:
                    if msg._auto_nans:
                        fill_value = np.nan
                    msg._missvalmap = np.where(fld1 == msg.secMissingValue, 2, msg._missvalmap)
                    fld1 = np.where(msg._missvalmap == 2, fill_value, fld1)
        fld = fld1

    # Check for reduced grid.
    if gds[3] > 0 and gds[4] in {0, 40} and msg._deflist.shape[0] > 0:
        from . import redtoreg

        nx = 2 * ny
        lonsperlat = msg._deflist
        fld = redtoreg._redtoreg(nx, lonsperlat.astype(np.int64), fld.astype(np.float64), fill_value)
    else:
        fld = np.reshape(fld, (ny, nx))

    # Check scan modes for rect grids.
    if nx is not None and ny is not None:
        if scanModeFlags[3]:
            fldsave = fld.astype(np.float32)  # casting makes a copy
            fld[1::2, :] = fldsave[1::2, ::-1]

    # Default data type is np.float32. Convert to np.int32 according GRIB2
    # metadata attribute typeOfValues.
    if msg.typeOfValues == 1:
        fld = fld.astype(np.int32)

    return fld


def set_auto_nans(value: bool):
    """
    Handle missing values in GRIB2 message data.

    Parameters
    ----------
    value
        If `True` [DEFAULT], missing values in GRIB2 message data will be set to
        `np.nan` and if `False`, missing values will present in the data array.
        If a bitmap is used, then `np.nan` will be used regardless of this
        setting.
    """
    global _AUTO_NANS
    if isinstance(value, bool):
        _AUTO_NANS = value
    else:
        raise TypeError("Argument must be bool")


def interpolate(
    a,
    method: Union[int, str],
    grid_def_in,
    grid_def_out,
    method_options=None,
    num_threads=1,
):
    """
    This is the module-level interpolation function.

    This interfaces with the "d" version of[NCEPLIBS-ip library](https://github.com/NOAA-EMC/NCEPLIBS-ip)
    through grib2io's internal iplib Cython extension module. The "d" version
    defines 4-byte integers and 8-byte reals.

    Parameters
    ----------
    a : numpy.ndarray or tuple
        Input data.  If `a` is a `numpy.ndarray`, scalar interpolation will be
        performed.  If `a` is a `tuple`, then vector interpolation will be
        performed with the assumption that u = a[0] and v = a[1] and are both
        `numpy.ndarray`.

        These data are expected to be in 2-dimensional form with shape (ny, nx)
        or 3-dimensional (:, ny, nx) where the 1st dimension represents another
        spatial, temporal, or classification (i.e. ensemble members) dimension.
        The function will properly flatten the (ny,nx) dimensions into (nx * ny)
        acceptable for input into the interpolation subroutines. If needed, these
        data will be converted to `np.float32`.
    method
        Interpolate method to use. This can either be an integer or string using
        the following mapping:

        | Interpolate Scheme | Integer Value |
        | :---:              | :---:         |
        | 'bilinear'         | 0             |
        | 'bicubic'          | 1             |
        | 'neighbor'         | 2             |
        | 'budget'           | 3             |
        | 'spectral'         | 4             |
        | 'neighbor-budget'  | 6             |

    grid_def_in : grib2io.Grib2GridDef
        Grib2GridDef object for the input grid.
    grid_def_out : grib2io.Grib2GridDef
        Grib2GridDef object for the output grid or station points.
    method_options : list of ints, optional
        Interpolation options. See the NCEPLIBS-ip documentation for
        more information on how these are used.
    num_threads : int, optional
        Number of OpenMP threads to use for interpolation. The default
        value is 1. If NCEPLIBS-ip and grib2io's iplib extension module
        was not built with OpenMP, then this keyword argument and value
        will have no impact.

    Returns
    -------
    interpolate
        Returns a `numpy.ndarray` of dtype `np.float32` when scalar interpolation
        is performed or a `tuple` of `numpy.ndarray`s when vector interpolation is
        performed with the assumptions that 0-index is the interpolated u and
        1-index is the interpolated v.
    """

    try:
        from . import iplib
    except ImportError:
        raise ImportError("NCEPLIBS-ip library not found. Interpolation is not available.")

    prev_num_threads = 1
    try:
        prev_num_threads = iplib.openmp_get_num_threads()
        iplib.openmp_set_num_threads(num_threads)
    except AttributeError:
        pass

    print(f"grib2io.interpolate thread report: OpenMP num threads = {iplib.openmp_get_num_threads()}")

    if isinstance(method, int) and method not in _interp_schemes.values():
        raise ValueError("Invalid interpolation method.")
    elif isinstance(method, str):
        if method in _interp_schemes.keys():
            method = _interp_schemes[method]
        else:
            raise ValueError("Invalid interpolation method.")

    if method_options is None:
        method_options = np.zeros((20), dtype=np.int32)
        if method in {3, 6}:
            method_options[0:2] = -1

    mi = grid_def_in.npoints
    mo = grid_def_out.npoints

    # Adjust shape of input array(s)
    a, newshp = _adjust_array_shape_for_interp(a, grid_def_in, grid_def_out)

    # Call interpolation subroutines according to type of a.
    if isinstance(a, np.ndarray):
        # Scalar
        km = a.shape[0]
        if np.any(np.isnan(a)):
            ibi = np.ones((km), dtype=np.int32)
            li = np.where(np.isnan(a), 0, 1).astype(np.uint8)
        else:
            ibi = np.zeros((km), dtype=np.int32)
            li = np.zeros(a.shape, dtype=np.uint8)
        no, rlat, rlon, ibo, lo, go, iret = iplib.interpolate_scalar(
            method,
            method_options,
            grid_def_in.gdtn,
            np.array(grid_def_in.gdt, dtype=np.int32),
            grid_def_out.gdtn,
            np.array(grid_def_out.gdt, dtype=np.int32),
            mi,
            mo,
            km,
            ibi,
            li,
            a.astype(np.float64),
        )
        out = np.where(lo == 0, np.nan, go).reshape(newshp)
    elif isinstance(a, tuple):
        # Vector
        km = a[0].shape[0]
        if np.any(np.isnan(a)):
            ibi = np.ones((km), dtype=np.int32)
            li = np.where(np.isnan(a), 0, 1).astype(np.uint8)
        else:
            ibi = np.zeros((km), dtype=np.int32)
            li = np.zeros(a[0].shape, dtype=np.uint8)
        no, rlat, rlon, crot, srot, ibo, lo, uo, vo, iret = iplib.interpolate_vector(
            method,
            method_options,
            grid_def_in.gdtn,
            np.array(grid_def_in.gdt, dtype=np.int32),
            grid_def_out.gdtn,
            np.array(grid_def_out.gdt, dtype=np.int32),
            mi,
            mo,
            km,
            ibi,
            li,
            a[0].astype(np.float64),
            a[1].astype(np.float64),
        )
        uo = np.where(lo == 0, np.nan, uo).reshape(newshp)
        vo = np.where(lo == 0, np.nan, vo).reshape(newshp)
        out = (uo.astype(np.float32), vo.astype(np.float32))

    try:
        iplib.openmp_set_num_threads(prev_num_threads)
    except AttributeError:
        pass

    return out


def interpolate_to_stations(
    a,
    method: Union[int, str],
    grid_def_in,
    lats,
    lons,
    method_options=None,
    num_threads=1,
):
    """
    Module-level interpolation function for interpolation to stations.

    Interfaces with the "d" version of [NCEPLIBS-ip library](https://github.com/NOAA-EMC/NCEPLIBS-ip)
    via grib2io's iplib Cython exntension module. It supports scalar and
    vector interpolation according to the type of object a.

    Parameters
    ----------
    a : numpy.ndarray or tuple
        Input data.  If `a` is a `numpy.ndarray`, scalar interpolation will be
        performed.  If `a` is a `tuple`, then vector interpolation will be
        performed with the assumption that u = a[0] and v = a[1] and are both
        `numpy.ndarray`.

        These data are expected to be in 2-dimensional form with shape (ny, nx)
        or 3-dimensional (:, ny, nx) where the 1st dimension represents another
        spatial, temporal, or classification (i.e. ensemble members) dimension.
        The function will properly flatten the (ny,nx) dimensions into (nx * ny)
        acceptable for input into the interpolation subroutines. If needed, these
        data will be converted to `np.float32`.
    method
        Interpolate method to use. This can either be an integer or string using
        the following mapping:

        | Interpolate Scheme | Integer Value |
        | :---:              | :---:         |
        | 'bilinear'         | 0             |
        | 'bicubic'          | 1             |
        | 'neighbor'         | 2             |
        | 'budget'           | 3             |
        | 'spectral'         | 4             |
        | 'neighbor-budget'  | 6             |

    grid_def_in : grib2io.Grib2GridDef
        Grib2GridDef object for the input grid.
    lats : numpy.ndarray or list
        Latitudes for station points
    lons : numpy.ndarray or list
        Longitudes for station points
    method_options : list of ints, optional
        Interpolation options. See the NCEPLIBS-ip documentation for
        more information on how these are used.
    num_threads : int, optional
        Number of OpenMP threads to use for interpolation. The default
        value is 1. If NCEPLIBS-ip and grib2io's iplib extension module
        was not built with OpenMP, then this keyword argument and value
        will have no impact.

    Returns
    -------
    interpolate_to_stations
        Returns a `numpy.ndarray` of dtype `np.float32` when scalar
        interpolation is performed or a `tuple` of `numpy.ndarray`s
        when vector interpolation is performed with the assumptions
        that 0-index is the interpolated u and 1-index is the
        interpolated v.
    """
    try:
        from . import iplib
    except ImportError:
        raise ImportError("NCEPLIBS-ip library not found. Interpolation is not available.")

    # Define function to apply mask when stations are outside grid domain
    def _reshape_and_mask_post_interp(a, shape, mask):
        a = a.reshape(shape)
        if a.shape[-1] != mask.shape[0]:
            raise ValueError("Station mask length does not match interpolated data.")
        a[..., mask] = np.nan
        return a

    prev_num_threads = 1
    try:
        prev_num_threads = iplib.openmp_get_num_threads()
        iplib.openmp_set_num_threads(num_threads)
    except AttributeError:
        pass

    if isinstance(method, int) and method not in _interp_schemes.values():
        raise ValueError("Invalid interpolation method.")
    elif isinstance(method, str):
        if method in _interp_schemes.keys():
            method = _interp_schemes[method]
        else:
            raise ValueError("Invalid interpolation method.")

    if method_options is None:
        method_options = np.zeros((20), dtype=np.int32)
        if method in {3, 6}:
            method_options[0:2] = -1

    # Check lats and lons
    if isinstance(lats, list):
        nlats = len(lats)
    elif isinstance(lats, np.ndarray) and len(lats.shape) == 1:
        nlats = lats.shape[0]
    else:
        raise ValueError("Station latitudes must be a list or 1-D NumPy array.")
    if isinstance(lons, list):
        nlons = len(lons)
    elif isinstance(lons, np.ndarray) and len(lons.shape) == 1:
        nlons = lons.shape[0]
    else:
        raise ValueError("Station longitudes must be a list or 1-D NumPy array.")
    if nlats != nlons:
        raise ValueError("Station lats and lons must be same size.")

    mi = grid_def_in.npoints
    mo = nlats

    # Adjust shape of input array(s)
    a, newshp = _adjust_array_shape_for_interp_stations(a, grid_def_in, mo)

    # Use gdtn = -1 for stations and an empty template array
    gdtn_out = -1
    gdt_out = np.zeros((200), dtype=np.int32)

    # Before we interpolate, get the grid coordinates for stations.
    xloc, yloc = utils.latlon_to_ij(
        grid_def_in.gdtn,
        grid_def_in.gdt,
        np.array(lats, dtype=np.float32),
        np.array(lons, dtype=np.float32),
    )
    xloc_mask = np.where(np.isnan(xloc), True, False)
    yloc_mask = np.where(np.isnan(yloc), True, False)
    mask = xloc_mask & yloc_mask

    # Call interpolation subroutines according to type of a.
    if isinstance(a, np.ndarray):
        # Scalar
        km = a.shape[0]
        ibi = np.zeros((km), dtype=np.int32)
        li = np.zeros(a.shape, dtype=np.uint8)
        no, rlat, rlon, ibo, lo, go, iret = iplib.interpolate_scalar(
            method,
            method_options,
            grid_def_in.gdtn,
            np.array(grid_def_in.gdt, dtype=np.int32),
            gdtn_out,
            gdt_out,
            mi,
            mo,
            km,
            ibi,
            li,
            a.astype(np.float64),
            lats=np.array(lats, dtype=np.float64),
            lons=np.array(lons, dtype=np.float64),
        )
        out = _reshape_and_mask_post_interp(go, newshp, mask)

    elif isinstance(a, tuple):
        # Vector
        km = a[0].shape[0]
        ibi = np.zeros((km), dtype=np.int32)
        li = np.zeros(a[0].shape, dtype=np.uint8)
        no, rlat, rlon, crot, srot, ibo, lo, uo, vo, iret = iplib.interpolate_vector(
            method,
            method_options,
            grid_def_in.gdtn,
            np.array(grid_def_in.gdt, dtype=np.int32),
            gdtn_out,
            gdt_out,
            mi,
            mo,
            km,
            ibi,
            li,
            a[0].astype(np.float64),
            a[1].astype(np.float64),
            lats=np.array(lats, dtype=np.float64),
            lons=np.array(lons, dtype=np.float64),
        )
        out = (
            _reshape_and_mask_post_interp(uo.astype(np.float32), newshp, mask),
            _reshape_and_mask_post_interp(vo.astype(np.float32), newshp, mask),
        )

    try:
        iplib.openmp_set_num_threads(prev_num_threads)
    except AttributeError:
        pass

    return out


@dataclass
class Grib2GridDef:
    """
    Class for Grid Definition Template Number and Template as attributes.

    This allows for cleaner looking code when passing these metadata around.
    For example, the `grib2io._Grib2Message.interpolate` method and
    `grib2io.interpolate` function accepts these objects.
    """

    gdtn: int
    gdt: NDArray

    @classmethod
    def from_section3(cls, section3):
        return cls(section3[4], section3[5:])

    @property
    def nx(self):
        """Number of grid points in x-direction."""
        return int(self.gdt[7])

    @property
    def ny(self):
        """Number of grid points in y-direction."""
        return int(self.gdt[8])

    @property
    def npoints(self):
        """Total number of grid points."""
        return int(self.gdt[7] * self.gdt[8])

    @property
    def shape(self):
        """Shape of the grid."""
        return (int(self.ny), int(self.nx))

    def to_section3(self):
        """Return a full GRIB2 section3 array."""
        return np.array([0, self.npoints, 0, 0, self.gdtn] + list(self.gdt)).astype(np.int64)


def _adjust_array_shape_for_interp(a, grid_def_in, grid_def_out):
    """
    Adjust shape of input data array for interpolation to grids.

    Returned array will conform to the dimensionality and type used in the NCEPLIBS-ip
    interpolation subroutine arguments for grids.

    Parameters
    ----------
    a : numpy.ndarray or tuple
        Input data.  If `a` is a `numpy.ndarray`, scalar interpolation will be
        performed.  If `a` is a `tuple`, then vector interpolation will be
        performed with the assumption that u = a[0] and v = a[1] and are both
        `numpy.ndarray`.

        These data are expected to be in 2-dimensional form with shape (ny, nx)
        or 3-dimensional (:, ny, nx) where the 1st dimension represents another
        spatial, temporal, or classification (i.e. ensemble members) dimension.
        The function will properly flatten the (ny,nx) dimensions into (nx * ny)
        acceptable for input into the interpolation subroutines.
    grid_def_in : grib2io.Grib2GridDef
        Grib2GridDef object for the input grid.
    grid_def_out : grib2io.Grib2GridDef
        Grib2GridDef object for the output grid or station points.

    Returns
    -------
    _adjust_array_shape_for_interp
        Returns a `tuple` of the adjusted array and the new shape.
    """
    if isinstance(a, tuple):
        a0, newshp = _adjust_array_shape_for_interp(a[0], grid_def_in, grid_def_out)
        a1, newshp = _adjust_array_shape_for_interp(a[1], grid_def_in, grid_def_out)
        return (a0, a1), newshp

    if isinstance(a, np.ndarray):
        # Change type if needed.
        if a.dtype != np.float32:
            a = a.astype(np.float32)

        if len(a.shape) == 2 and a.shape == grid_def_in.shape:
            newshp = tuple([grid_def_out.ny, grid_def_out.nx])
            a = np.expand_dims(a.flatten(), axis=0)
        elif len(a.shape) == 3 and a.shape[-2:] == grid_def_in.shape:
            newshp = tuple([a.shape[0], grid_def_out.ny, grid_def_out.nx])
            a = a.reshape(*a.shape[:-2], -1)
        else:
            raise ValueError("Input array shape must be either (ny,nx) or (:,ny,nx).")

    return a, newshp


def _adjust_array_shape_for_interp_stations(a, grid_def_in, nstations):
    """
    Adjust shape of input data array for interpolation to stations.

    Returned array will conform to the dimensionality and type used in the NCEPLIBS-ip
    interpolation subroutine arguments for grids.

    Parameters
    ----------
    a : numpy.ndarray or tuple
        Input data.  If `a` is a `numpy.ndarray`, scalar interpolation will be
        performed.  If `a` is a `tuple`, then vector interpolation will be
        performed with the assumption that u = a[0] and v = a[1] and are both
        `numpy.ndarray`.

        These data are expected to be in 2-dimensional form with shape (ny, nx)
        or 3-dimensional (:, ny, nx) where the 1st dimension represents another
        spatial, temporal, or classification (i.e. ensemble members) dimension.
        The function will properly flatten the (ny,nx) dimensions into (nx * ny)
        acceptable for input into the interpolation subroutines.
    grid_def_in : grib2io.Grib2GridDef
        Grib2GridDef object for the input grid.
    grid_def_out : grib2io.Grib2GridDef
        Grib2GridDef object for the output grid or station points.

    Returns
    -------
    _adjust_array_shape_for_interp
        Returns a `tuple` of the adjusted array and the new shape.
    """
    if isinstance(a, tuple):
        a0, newshp = _adjust_array_shape_for_interp_stations(a[0], grid_def_in, nstations)
        a1, newshp = _adjust_array_shape_for_interp_stations(a[1], grid_def_in, nstations)
        return (a0, a1), newshp

    if isinstance(a, np.ndarray):
        # Change type if needed.
        if a.dtype != np.float32:
            a = a.astype(np.float32)

        if len(a.shape) == 2 and a.shape == grid_def_in.shape:
            newshp = tuple([nstations])
            a = np.expand_dims(a.flatten(), axis=0)
        elif len(a.shape) == 3 and a.shape[-2:] == grid_def_in.shape:
            newshp = tuple([a.shape[0], nstations])
            a = a.reshape(*a.shape[:-2], -1)
        else:
            raise ValueError("Input array shape must be either (ny,nx) or (:,ny,nx).")

    return a, newshp


def _parse_wgrib2_idx(filehandle):
    offsets = []
    for line in filehandle:
        if isinstance(line, str):
            parts = line.split(":")
        else:
            parts = line.decode("utf-8").split(":")
        if len(parts) >= 2:
            try:
                offsets.append(int(parts[1]))
            except ValueError:
                continue
    return offsets


class UnsupportedProductDefinitionTemplateError(ValueError):
    """A product definition template cannot be safely decoded."""


def build_index(filehandle, offsets=None):
    index = dict()
    index["section0"] = []
    index["section1"] = []
    index["section2"] = []
    index["section3"] = []
    index["section4"] = []
    index["coordlist"] = []
    index["section5"] = []
    index["bmapflag"] = []
    index["offset"] = []
    index["sectionOffset"] = []
    index["sectionSize"] = []
    index["msgSize"] = []
    index["msgNumber"] = []
    index["isSubmessage"] = []

    messages = 0
    init_offset = filehandle.tell()

    if offsets:
        for pos in offsets:
            try:
                filehandle.seek(pos)
                header_bytes = filehandle.read(4)
                if not header_bytes:
                    break
                header = struct.unpack(">I", header_bytes)[0]
                if header.to_bytes(4, "big") != b"GRIB":
                    continue

                _process_message(filehandle, index, pos, header, messages)
                messages = len(index["offset"])
            except UnsupportedProductDefinitionTemplateError:
                raise
            except (struct.error, ValueError):
                continue
        return index

    while True:
        try:
            pos = filehandle.tell()
            header_found = False
            for test_offset in range(2048):
                filehandle.seek(pos + test_offset)
                header_bytes = filehandle.read(4)
                if not header_bytes:
                    break
                header = struct.unpack(">I", header_bytes)[0]
                if header.to_bytes(4, "big") == b"GRIB":
                    pos = pos + test_offset
                    header_found = True
                    break

            if not header_found or not header_bytes:
                break

            _process_message(filehandle, index, pos, header, messages)
            messages = len(index["offset"])

        except struct.error:
            filehandle.seek(init_offset)
            break

    return index


def _process_message(filehandle, index, pos, header, messages):
    _secpos = dict.fromkeys(range(8))
    _secsize = dict.fromkeys(range(8))
    _last_bitmap_pos = None
    _secpos[0] = pos
    _secsize[0] = 16
    secmsg = filehandle.read(12)
    section0 = np.concatenate(([header], list(struct.unpack(">HBBQ", secmsg))), dtype=np.int64)

    if section0[3] != 2:
        if secmsg[3] == 1:
            warnings.warn("GRIB version 1 message detected.  Ignoring...")
            grib1_size = int.from_bytes(secmsg[:3], "big")
            filehandle.seek(pos + grib1_size)
            return
        else:
            raise ValueError("Bad GRIB version number.")

    section2 = b""
    _isSubmessage = False
    while 1:
        secmsg = filehandle.read(5)
        if not secmsg:
            break
        secsize, secnum = struct.unpack(">iB", secmsg)

        _secpos[secnum] = filehandle.tell() - 5
        _secsize[secnum] = secsize
        if secnum in {1, 3, 4, 5}:
            secmsg += filehandle.read(secsize - 5)

        if secnum == 1:
            section1, _ = g2clib.unpack1(secmsg)
            index["section1"].append(section1)
            index["section0"].append(section0)
        elif secnum == 2:
            section2 = filehandle.read(secsize - 5)
        elif secnum == 3:
            gds, gdt, _, _ = g2clib.unpack3(secmsg)
            section3 = np.concatenate((gds.tolist(), gdt.tolist()))
            section3 = np.where(section3 == 4294967295, -1, section3)
            index["section3"].append(section3)
        elif secnum == 4:
            if len(secmsg) >= 9:
                template_number = int.from_bytes(secmsg[7:9], "big")
                issue = tables.native_template_issue(template_number, g2clib.__version__)
                if issue:
                    raise UnsupportedProductDefinitionTemplateError(issue)
                if template_number in {58, 67}:
                    if len(secmsg) < 20:
                        raise ValueError(f"Incomplete product definition template 4.{template_number}.")
                    parameter_count = secmsg[19]
                    coordinate_count = int.from_bytes(secmsg[5:7], "big")
                    if len(secmsg) < (46 if template_number == 58 else 67) + 5 * parameter_count + 4 * coordinate_count:
                        raise ValueError(f"Incomplete product definition template 4.{template_number}.")
                    if template_number == 67 and secmsg[50 + 5 * parameter_count] != 1:
                        raise UnsupportedProductDefinitionTemplateError(
                            "Product definition template 4.67 requires exactly one statistical time range."
                        )
            pdtnum, pdt, coordlist, numcoord, _ = g2clib.unpack4(secmsg)
            index["coordlist"].append(coordlist)
            section4 = np.concatenate((np.array((numcoord, pdtnum)), pdt.tolist()))
            index["section4"].append(section4)
        elif secnum == 5:
            drtn, drt, npts, _ = g2clib.unpack5(secmsg)
            section5 = np.concatenate((np.array((npts, drtn)), drt))
            section5 = np.where(section5 == 4294967295, -1, section5)
            index["section5"].append(section5)
        elif secnum == 6:
            bmapflag = struct.unpack(">B", filehandle.read(1))[0]
            index["bmapflag"].append(bmapflag)
            if bmapflag == 0:
                _last_bitmap_pos = _secpos[6]
            elif bmapflag == 254 and _last_bitmap_pos is not None:
                # A bitmap previously defined in the same GRIB2 message applies.
                _secpos[6] = _last_bitmap_pos
            filehandle.seek(filehandle.tell() + secsize - 6)
        elif secnum == 7:
            filehandle.seek(filehandle.tell() + secsize - 5)
            index["sectionOffset"].append(copy.deepcopy(_secpos))
            index["sectionSize"].append(copy.deepcopy(_secsize))
            index["msgSize"].append(section0[-1])
            index["msgNumber"].append(len(index["offset"]))
            index["isSubmessage"].append(_isSubmessage)
            index["section2"].append(section2)
            index["offset"].append(pos)

            trailer_bytes = filehandle.read(4)
            if not trailer_bytes:
                break
            trailer = struct.unpack(">i", trailer_bytes)[0]
            if trailer.to_bytes(4, "big") == b"7777":
                break
            else:
                nextsec = struct.unpack(">B", filehandle.read(1))[0]
                if nextsec not in {2, 3, 4}:
                    raise ValueError("Bad GRIB2 message structure.")
                filehandle.seek(filehandle.tell() - 5)
                _isSubmessage = True
                continue
