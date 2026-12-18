# AGENTS.md

Notes for coding agents working on pyhangeul.

## Working conventions

- Work on `main`. Each milestone gets a GitHub issue; close it when the milestone is done.
- Commit subjects follow `type(scope): subject (#N)` and must reference an issue. `.githooks/commit-msg`
  enforces this (`sh scripts/setup-hooks.sh` installs it) and rejects AI attribution trailers.
- Scope: HWP 5.0 and HWPX only. Runtime dependency: lxml.
- Hard requirement: anything pyhangeul writes must open cleanly in Hancom Office / the Hancom viewer.
  Hancom Office 2024 runs on the maintainer's Windows machine and is driven over COM
  (`tests/hancom.py`, `docs/hancom-fixtures.md`); CI has none. Every write feature needs:
  1. validator rules (`hwp5/validate.py`, `hwpx/validate.py`) calibrated so that every
     Hancom-made fixture still passes;
  2. tests that re-read the output: `independent_open` (olefile, zip/XML checks, and, where Hancom
     is installed, Hancom opens it and its saves in both formats read back the same:
     `assert_hancom_keeps`), plus a `@needs_hancom` test on what Hancom wrote back;
  3. a Hancom-made fixture to compare with when the feature builds a structure Hancom also builds
     (a recipe in `scripts/make-fixtures.py`), and a sample in `scripts/make-hancom-check.py` for
     the look in the Hancom viewer (`scripts/render-check.py` prints and compares them:
     `docs/render-check.md`).
- Build new structures the way Hancom writes them (make it in Hancom with a fixture recipe and
  look at what it saved) and record anything non-obvious in `docs/hwp5/hancom-verified-rules.md`.
- Corpus: the Hancom-made fixtures in `tests/fixtures/hancom/` (`tests/corpus.py`). Regenerate
  them with `uv run python scripts/make-fixtures.py [names]` on the Hancom machine and commit
  them with `manifest.json`; the script empties the author and dates Hancom writes. Don't add
  files made by other tools or other people. pyhwp is AGPL: read it, never copy from it.
- Run `uv run ruff check . && uv run ruff format --check . && uv run pytest -q -n auto` before committing.
- Docs: Sphinx builds the API reference from the docstrings (reST: ``` ``code`` ```, `:class:`) and
  the notes in `docs/` (`docs/conf.py`, pages in `docs/api/`). Check with
  `uv run --group docs sphinx-build -W -b html docs docs/_build/html`; `.github/workflows/docs.yml`
  builds it on every push and PR and publishes main to GitHub Pages. A new public class goes in
  `docs/api/`.
- CI (`.github/workflows/ci.yml`): `fast` runs lint and the whole suite over the fixtures on Linux
  (Python 3.11-3.14) and Windows (the Hancom tests skip); `render` compares `to_html` with the
  Hancom viewer's PDFs. The suite must pass anywhere without Hancom: a test that drives Hancom is
  `@needs_hancom`.
- Release (`.github/workflows/release.yml`, `CONTRIBUTING.md`): a `v*` tag matching `__version__`
  tests the sdist against the wheel (also on macOS) and uploads to PyPI by Trusted Publishing.

## Next milestones

1. **Adding sections.** `doc.add_section()` with its own page setup (the page setup of existing
   sections, page numbers and page breaks are done).
2. **HWPX → HWP5 conversion.** HWP5 → HWPX is done (`pyhangeul.conversion`, rules in
   `docs/hwp5/hancom-verified-rules.md`); the reverse direction remains. Every fixture pair
   (`tests.fixtures.pairs()`, one document Hancom saved in both formats) gives expected output.
3. **Document metadata.** Title, author and dates (HWP5 `\x05HwpSummaryInformation`, HWPX OPF
   metadata), and refreshing PrvText.

## Open risks

- HWP5 line cache (`PARA_LINE_SEG`): edits rebuild the edited paragraph's lines from the rules
  in `docs/hwp5/hancom-verified-rules.md` and re-chain the vertical positions of the paragraphs
  below until a page/column start. In some Hancom-saved files (5.0.0.6 and 5.0.2.4 seen) the
  viewer draws the cached lines as they are (what decides it is not found yet, #43), so line
  breaks are estimated from guessed character widths (`pyhangeul._linebreak`, 80% of lines
  break where Hancom did): an edited paragraph is readable there, but its breaks may differ from
  Hancom's by a word or two. HWPX is not affected (Hancom lays it out again on open).
- Text boxes: Hancom does not grow a text box with its text. `add_textbox` estimates the
  height from the text (character widths guessed, no real line breaking), so a long text may
  be cut off; check the `shapes` sample from `scripts/make-hancom-check.py`.
- Forms: `delete_rows`/`delete_cols` follow pyhangeul's own merged-cell rule (no Hancom-saved
  delete pair exists); the 기안문 phone/fax format `전화번호(044) 000-0002` / `팩스번호(044) 000-0003` and keeping unused
  placeholder lines (`leftover="keep"`) are unconfirmed. The Hancom-saved 기안문 template
  (kordoc `일반기안문_서식.hwpx`) puts phone, fax, e-mail and 공개 구분 on one full-width line;
  a filled number does not fit a narrow term cell (#40). Check `table_rows` and
  `example_draft_form` from `scripts/make-hancom-check.py`.
- Hancom checks run only on the maintainer's machine (`@needs_hancom`); CI checks structure and
  the fixtures. What Hancom tolerates silently (a dangling ID reference opens without a word) only
  shows when its saves are compared, so keep `summary` (`tests/hancom.py`) covering what a
  feature writes.
- Fixtures cannot hold groups, OLE objects or files of old Hancom versions (COM cannot make them);
  the old-version line cache cases of #43 are no longer tested.
