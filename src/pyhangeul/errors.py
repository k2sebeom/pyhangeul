"""Exception types."""


class PyHangeulError(Exception):
    """Base class for all pyhangeul errors."""


class InvalidFileError(PyHangeulError):
    """The input is not a valid (or is a corrupted) HWP / HWPX file."""


class UnsupportedFileError(PyHangeulError):
    """The input is valid but uses a feature pyhangeul does not support yet."""


class ValidationError(PyHangeulError):
    """The document breaks an invariant Hancom relies on; it was not written."""

    def __init__(self, problems: list[str]):
        self.problems = problems
        more = f" (+{len(problems) - 5} more)" if len(problems) > 5 else ""
        super().__init__("; ".join(problems[:5]) + more)
