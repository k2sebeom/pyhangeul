"""Interning of header definitions (HWPX borderFill / charPr)."""

import copy

import pyhangeul
from pyhangeul._xml import fromstring, localname
from pyhangeul.hwpx.table import SOLID_BORDER_FILL

HC = 'xmlns:hc="http://www.hancom.co.kr/hwpml/2011/core"'


def _fills(header):
    return next(e for e in header.root.iter() if localname(e.tag) == "borderFills")


def test_border_fill_ignores_namespace_declarations():
    """#13: a template that also declares another namespace is still the same borderFill."""
    h = pyhangeul.new("hwpx").header
    plain = SOLID_BORDER_FILL
    with_hc = plain.replace('xmlns:hh="{hh}"', 'xmlns:hh="{hh}" ' + HC)
    n = len(_fills(h))
    ids = [h.intern_border_fill(t) for t in (plain, with_hc, plain, with_hc)]
    assert len(set(ids)) == 1
    assert len(_fills(h)) == n + 1


def test_border_fill_new_values_get_new_ids():
    h = pyhangeul.new("hwpx").header
    a = h.intern_border_fill(SOLID_BORDER_FILL)
    b = h.intern_border_fill(SOLID_BORDER_FILL.replace("0.12 mm", "0.4 mm"))
    assert a != b
    assert h.intern_border_fill(SOLID_BORDER_FILL.replace("0.12 mm", "0.4 mm")) == b


def test_interned_border_fill_has_no_redundant_declarations():
    d = pyhangeul.new("hwpx")
    with_hc = SOLID_BORDER_FILL.replace('xmlns:hh="{hh}"', 'xmlns:hh="{hh}" ' + HC)
    d.header.intern_border_fill(with_hc.replace("#000000", "#FF0000", 1))
    d.add_paragraph("x")
    xml = d.to_bytes() and d.pkg.read(d.pkg.header_name).decode()
    assert xml.count("xmlns:hh=") == 1


def test_char_pr_ignores_namespace_declarations():
    d = pyhangeul.new("hwpx")
    h = d.header
    base = h.char_props[0]
    n = len(h.char_props)
    # The same charPr, parsed on its own (it declares its namespaces itself).
    from lxml import etree

    alone = fromstring(etree.tostring(copy.deepcopy(base)))
    assert h.intern_char_pr(alone) == base.get("id")
    assert len(h.char_props) == n


def test_repeated_formatting_reuses_definitions():
    d = pyhangeul.new("hwpx")
    for _ in range(5):
        d.add_paragraph("a").add_run("b", bold=True, size=1400)
        d.add_table(2, 2)
    n_char = len(d.header.char_props)
    n_fill = len(_fills(d.header))
    for _ in range(5):
        d.add_paragraph("a").add_run("b", bold=True, size=1400)
        d.add_table(2, 2)
    assert (len(d.header.char_props), len(_fills(d.header))) == (n_char, n_fill)
    assert pyhangeul.open(d.to_bytes()).validate() == []


def test_hwp5_border_fill_cache_sees_new_records():
    """HWP 5 caches the BORDER_FILL records (#57): one interned after a lookup is found by
    id, and interning it again reuses it, also after a save and reopen."""
    d = pyhangeul.new("hwp")
    di = d.docinfo
    first = di.border_fill_payload(1)  # fills the cache
    assert first is not None
    n = len(di._border_fill_records())
    new = bytes([first[0] ^ 1]) + first[1:]
    bid = di.intern_border_fill(new)
    assert bid == n + 1
    assert di.border_fill_payload(bid) == new
    assert di.border_fill_payload(n + 2) is None
    assert di.intern_border_fill(new) == bid
    assert di.intern_border_fill(first) == 1
    back = pyhangeul.open(d.to_bytes()).docinfo
    assert back.border_fill_payload(bid) == new
