# AGENTS.md

Notes for coding agents working on pyhangeul.

## Working conventions

- Work on `main`. Each milestone gets a GitHub issue; close it when the milestone is done.
- Commit subjects follow `type(scope): subject (#N)` and must reference an issue. `.githooks/commit-msg`
  enforces this (`sh scripts/setup-hooks.sh` installs it) and rejects AI attribution trailers.
- Scope: HWP 5.0 and HWPX only. Runtime dependency: lxml.
- Hard requirement: anything pyhangeul writes must open cleanly in Hancom Office / the Hancom viewer.
  No Hancom is available in CI, so every write feature needs:
  1. validator rules (`hwp5/validate.py`, `hwpx/validate.py`) calibrated so that every
     Hancom-written corpus file still passes;
  2. tests that re-read the output with independent readers (olefile, python-hwpx, and the
     hwplib/hwpxlib oracle from `scripts/build-oracles.sh`, needs a JDK);
  3. a sample in `scripts/make-hancom-check.py` for the manual check in the Hancom viewer.
     On a Windows machine with the Hancom viewer (RDP session), `scripts/render-check.py` prints
     the samples to PDF and compares them (HWP vs HWPX, converted vs original): see
     `docs/render-check.md`.
- Build new structures the way Hancom writes them (look the layout up in Hancom-saved corpus files)
  and record anything non-obvious in `docs/hwp5/hancom-verified-rules.md`.
- Corpus: sample files inside the `references/` submodules (`git submodule update --init --depth 1`).
  Don't copy them into the repo. pyhwp is AGPL: read it, never copy from it.
- Run `uv run ruff check . && uv run ruff format --check . && uv run pytest -q -n auto` before committing.
- CI (`.github/workflows/ci.yml`): `fast` runs lint and the suite without submodules on Linux,
  Windows and macOS (corpus tests skip themselves); `corpus` runs the whole suite with the
  submodules and the Java oracles, after `fast`, on pushes, PRs and nightly. The test suite must
  pass anywhere without the Hancom viewer. A test that reads corpus files guards itself with
  `tests.corpus.needs(...)` or `params(...)` so that it skips when they are missing.

## Next milestones

1. **Adding sections.** `doc.add_section()` with its own page setup (the page setup of existing
   sections, page numbers and page breaks are done).
2. **HWPX → HWP5 conversion.** HWP5 → HWPX is done (`pyhangeul.conversion`, rules in
   `docs/hwp5/hancom-verified-rules.md`); the reverse direction remains. The hwp2hwpx corpus
   pairs give expected output.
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
- No output has been opened in real Hancom yet. Results of the manual check should feed back into
  validator rules and `docs/hwp5/hancom-verified-rules.md`.
