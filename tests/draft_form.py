"""A form built like 「행정업무의 운영 및 혁신에 관한 규정 시행규칙」 [별지 제1호서식] 기안문
(국가법령정보센터 HWP 5; not in the corpus): ``form_like`` of scripts/examples/draft.py.
Its body cell holds 20 blank placeholder lines, the seal (직인, a 1x1 table in front of the
text), 발신명의 (an inline 1x1 table) and 3 blank lines; then the term cells ("기안자
직위(직급) 서명", "공개 구분" …) and the two rows that are not part of the finished document
(규격, 비고)."""

from __future__ import annotations

import importlib.util

from .corpus import ROOT

_spec = importlib.util.spec_from_file_location(
    "example_draft_form", ROOT / "scripts" / "examples" / "draft.py"
)
draft = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(draft)

BODY = draft.BODY_CELL
NOTE = draft.FORM_NOTE
build = draft.form_like
