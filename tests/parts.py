"""Edit one part of a saved HWPX package, to stage what Hancom writes in a test."""

import io
import zipfile


def rewrite_hwpx(data: bytes, name: str, edit) -> bytes:
    """``data`` with part ``name`` replaced by ``edit(part bytes)``; the rest kept as is."""
    src, out = zipfile.ZipFile(io.BytesIO(data)), io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        for info in src.infolist():
            body = src.read(info)
            z.writestr(info, edit(body) if info.filename == name else body)
    return out.getvalue()


def replace_in(data: bytes, name: str, old: bytes, new: bytes) -> bytes:
    """Replace ``old`` (which must occur) by ``new`` in part ``name``."""

    def edit(xml: bytes) -> bytes:
        assert old in xml, (name, old)
        return xml.replace(old, new)

    return rewrite_hwpx(data, name, edit)
