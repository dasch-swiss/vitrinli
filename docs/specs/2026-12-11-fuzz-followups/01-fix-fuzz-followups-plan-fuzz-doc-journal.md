---
plan: docs/specs/2026-12-11-fuzz-followups/01-fix-fuzz-followups-plan.md
target_repo: /Users/subotic/_github.com/dasch-swiss/vitrinli
base_commit: ce35c25c670ad9c079add45985702e0c5d663e9d
branch: impl/fuzz-followups-fuzz-doc
started: 2026-12-11
unit: fuzz-doc
unit_state: done
final_state: shipped
curated_from: 10184ade58f078b9c58c446380dd74f13cbcdf83
started_from: d0d287f62e195a9aa07a9fcdde0dbf9d5d9e0cda
problem: >
  The fuzzing guide states the codec harness's decode-size skip threshold as
  512 MiB, while `kMaxHarnessDecodeBytes` in `codec_fuzz_harness.h` is 64 MiB,
  sized for the slowest (-O0 ASan) configuration against libFuzzer's 25 s
  per-input timeout (DEV-8542).
status: complete
---

# Execution Journal: 01-fix-fuzz-followups-plan (unit fuzz-doc)

## Phases

| phase | status      | phase_base                 | review_fix_rounds |
|-------|-------------|----------------------------|-------------------|
| 4     | reviewed    | vitrinli@ce35c25c          | 1                 |

## Chunk queue

| id  | files | depends_on | checkboxes | acceptance | context | replaces |
|-----|-------|------------|------------|------------|---------|----------|
| 4.1 | docs/src/development/fuzzing.md | — | "state the cap as kMaxHarnessDecodeBytes, 64 MiB, and the reason"; "grep 512 MiB empty; docs-build green" | REQ-7 checks pass | fuzzing.md § The decode-size budget; codec_fuzz_harness.h comment above kMaxHarnessDecodeBytes | — |

## Chunks

| id | status | commit(s) | summary | blocker |
|----|--------|-----------|---------|---------|
| 4.1 | complete | 2381f0f4 | fuzzing.md names kMaxHarnessDecodeBytes, 64 MiB, and the time-based sizing reason; no 512 MiB left; docs build green | none |
| 4.2 | complete | 8e16ee00 | review fix: the guide keeps 64 MiB (REQ-7) but drops the 60 ms/MB and 4 s figures, pointing at the header comment as their one home | none |

## Deferrals

- none

## Side findings

- Phase 4: `just docs-build` fails in the nix dev shell: `mkdocs` is not provisioned there (only `docs/requirements.txt`, installed by the CI docs job). Built with a scratch venv from `docs/requirements.txt`. `mkdocs build --strict` aborts on 24 pre-existing link warnings (two in fuzzing.md, the ADR-0020 link); the non-strict build `just docs-build` runs is green.
- Phase 4: review suggestions not taken, all on pre-existing lines outside REQ-7: the "275-byte file" figure (fuzzing.md § The decode-size budget) has no source in the harness; the 25 s timeout is stated in fuzz.yml, the harness header and the guide's Per-target knobs; "the full second step, `read`" also covers the ROI read some targets run.

## Deviations

- none

## Final review

- Stack adopted in the final worktree: main <- plan/fuzz-followups (#881) <- tiff-pyramid (#882) <- j2k-teardown (#884) <- size (#885) <- fuzz-doc (#886); no features layer (no bdd.yaml).
- Reviewers (sonnet) over main...top: cpp, consistency, code-simplicity, dune, reference, rust, security, performance, devops. No Critical.
- Round 1 fixes (fixups, pushed):
  - tiff-pyramid: valid 16-bit-wide pyramid (16, 16, 12 bits) added to `TiffPyramidLevel.ValidPyramidsDecodeAtEveryLevel` (cpp Warning: no accepted level under a 16-bit first IFD was tested); the row fails when the check is mutated to reject 12 bits. The two malformed-pyramid helpers merged into one taking the expected code (simplicity). The level-check comment says "strip reader" (cpp: a tiled level is rejected later by `read_tiled_data`).
  - size: `redonly_p` / `DecodeDims::reduce_only` docs state an upscale is never reduce-only (dune); the e2e comment no longer claims the follow-up request proves no budget leak (rust).
- Refuted by measurement: security and performance "default admission mode is basic, so the J2K upscale is unbounded" (`SipiConf.h` ships `advanced`; the shell falls back to basic only without an engine); rust "bare byte count may not parse" (`parseSizeString` takes it via `stoll`); devops "five fixtures are orphaned" (`malformed_tiff_test.cpp` reads them through the `:images` glob); simplicity "drop DEV ids from comments" (CONVENTIONS.md allows issue ids); consistency "unplanned check / security.rs under fix(iiifparser)" (owner c1 decisions, both recorded in the commit bodies; the plan forbids a separate test commit).
- Not taken, decided elsewhere: `catch (...)` in the J2K guard and a shared abort lambda (plan Alternatives, j2k journal); dropping the 64 MiB literal from fuzzing.md (REQ-7 requires it); trimming the valid-pyramid table (plan names all four shapes); the reader precondition comments (state what the reader must not break).
- Open for the owner: dune Warning, the supported bits-per-sample set {1,4,8,12,16} is written in `read_image` and again in the strip reader's switches; recommended a follow-up issue (make the readers' `default:` return kUnsupportedFormat and drop the list), not a fixup, since it moves the check the owner placed in c1. The residual of the security Warning (an operator who opts into `basic` gets no byte cap on an upscale, now J2K too) goes with the size unit's provisional c1.
- `just bazel-test` 81/81 on the top after round 1; rustfmt and clippy checks green.

## Owner decisions (final)

- 2026-12-11, size c1 (provisional, option A): answered A only. The e2e test keeps its own advanced-mode server with a fixed 1 GiB envelope; an operator who opts into basic mode has no byte cap on an upscale, the operator's choice, no follow-up issue.
- 2026-12-11, final c1: the accepted TIFF bits-per-sample set written twice (read_image's pyramid check and the strip reader's per-depth switches). Answer: fix in this stack, not the recommended follow-up issue. The readers' `default:` returns kUnsupportedFormat and read_image drops its list, keeping the element-width check; a fixup into the tiff-pyramid layer, re-reviewed.
- 2026-12-11, dune-map: refresh every stale component (format_handlers, iiifparser, and also scripting, cli and server, stale before this stack).
- Round 2 (owner final c1): `read_standard_data`'s four per-depth switches return kUnsupportedFormat for a depth without a case; `read_image` drops its {1,4,8,12,16} list and keeps the element-width check (fixup into the tiff-pyramid commit). The unsupported-depth tests fail with the switches' `default:;` restored. cpp re-review: no Critical; its Warning (a sized header-only read no longer rejects an unsupported level) refuted, since `read_metadata` passes no size. `just bazel-test` 81/81 (55 executed) on the top.
- Ship step 3: ARCH-MAP updated (format_handlers, iiifparser; scripting, cli and server re-verified by Explore agents and corrected, their old fingerprints matching no recent main commit), fingerprints recomputed on the top layer.

## Closeout

- root_cause: the fuzzing guide stated the codec harness's decode-size skip threshold as 512 MiB after `kMaxHarnessDecodeBytes` was lowered to 64 MiB; the figure lived in two places and only the constant changed.
- investigation: none needed; the constant's comment holds the sizing reason (the slowest -O0 ASan pass against libFuzzer's 25 s per-input timeout).
- solution: the guide names `kMaxHarnessDecodeBytes`, states 64 MiB (REQ-7 keeps the literal), and points at the header comment for the cost figures instead of repeating them.
- prevention: the REQ-7 greps (`kMaxHarnessDecodeBytes` present, `512 MiB` absent); the guide defers the arithmetic to the one comment that owns it.
- final: stack review in two rounds (no Critical; fixes folded into tiff-pyramid and size), ARCH-MAP refreshed (five components), three learnings under `docs/learnings/`.
- Ship step 7: every layer curated (plumbing build, tree-equal to the pre-curation heads: plan 87e393d0, tiff-pyramid 8608b309, j2k-teardown f03a3330, size a2eb7f6e, fuzz-doc 75f5f1cc).
- Ship step 8: PR descriptions and titles for #881, #882, #884, #885, #886.
- Before-merge gate: CI green on every layer (#881 asan-ubsan skipped, docs only); no layer over the PR limits. `gh pr ready` for #881, #882, #884, #885, #886.
- Shipped: `shipped https://github.com/dasch-swiss/vitrinli/pull/886` sent to the coordinator; merge command for the owner: `gh stack merge --rebase 886`.
- Follow-up filed: DEV-8551 (`just bench` under `--remote_download_minimal`).
