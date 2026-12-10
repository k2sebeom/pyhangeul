"""Exception types."""


class PyHangeulError(Exception):
    """Base class for all pyhangeul errors."""


class InvalidFileError(PyHangeulError):
    """The input is not a valid (or is a corrupted) HWP / HWPX file."""


class UnsupportedFileError(PyHangeulError):
    """The input is valid but uses a feature pyhangeul does not support yet."""
