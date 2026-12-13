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
- Build new structures the way Hancom writes them (look the layout up in Hancom-saved corpus files)
  and record anything non-obvious in `docs/hwp5/hancom-verified-rules.md`.
- Corpus: sample files inside the `references/` submodules (`git submodule update --init --depth 1`).
  Don't copy them into the repo. pyhwp is AGPL: read it, never copy from it.
- Run `uv run ruff check . && uv run ruff format --check . && uv run pytest -q` before committing.

## Next milestones

1. **Headers and footers.** Add, read and edit headers and footers (HWP5 `head`/`foot` controls
   with a LIST_HEADER sub-list; HWPX `hp:header`/`hp:footer`), including both/odd/even pages.
2. **Merging table cells.** `table.merge(r1, c1, r2, c2)`: update spans, remove the covered cells,
   keep the TABLE per-row cell counts and HWPX `cellSpan`/`cellAddr` consistent.
   Optionally add per-cell borders and fills.
3. **Page setup.** Read and write paper size, orientation and margins (HWP5 PAGE_DEF, HWPX `pagePr`),
   page breaks, and adding sections.
4. **HWP5 ↔ HWPX conversion.** Build on the hwp2hwpx mapping (`docs/hwp5-hwpx-mapping.md`);
   the 41 hwp2hwpx corpus pairs give expected output.
5. **Document metadata.** Title, author and dates (HWP5 `\x05HwpSummaryInformation`, HWPX OPF
   metadata), and refreshing PrvText.

## Open risks

- After inserting a table or picture in the middle of an HWP5 document, the cached vertical
  positions (`PARA_LINE_SEG` vpos) of the following paragraphs are not recomputed. If Hancom trusts
  that cache, text below could overlap the new object. HWPX is not affected (Hancom lays it out
  again on open). Confirm with the samples from `scripts/make-hancom-check.py`, and add vpos
  re-chaining if needed.
- No output has been opened in real Hancom yet. Results of the manual check should feed back into
  validator rules and `docs/hwp5/hancom-verified-rules.md`.
