# FINAL quality continuity — mandatory for future releases

Original creator and project owner: Christian Köhler.

## Rule QA-CONTINUITY-001

A previous green FINAL audit is the authoritative test baseline, not simply the
tests currently found on a DEV branch. Before any new FINAL cycle:

1. Pin the previous published release, its audited source SHA, and the audited
   test/fixture/tool tree (Git blobs, test identifiers, report and runtime scope).
2. Compare the current DEV test and fixture blobs against that audit tree.
   Restore prior approved test corrections into an isolated QA checkout before
   interpreting a red test count. Merge later tests/additions rather than deleting
   them. Keep the recovered changes and run commands independently archived.
3. Check current manifest, loader, API semantics and explicitly approved additive
   contracts using exact positive and negative checks. Historic fixed-version
   byte comparisons run on the historical pinned source, not a later release.
   Record both results; do not silently skip, rewrite or weaken those assertions.
4. Distinguish stale test expectations, intentional contract evolution, test
   environment limitations and actual regressions. Re-test genuine changes.
   A known resolved test-harness mismatch is **not a new release blocker**; a
   genuine unresolved regression remains a blocker.
5. The canonical private DEV handover must identify the tested QA revision or
   reconcile its test tree; future releases must verify that this was done.
   Never copy private tests, fixtures or diagnostics into the public repo.
6. Retain the complete test evidence and independent source backup, check that
   private DEV refs and the public release history remain intact, and report real
   HA/device validation separately from automated tests.

## Verified case: 1.0.4 -> 1.0.7

The 1.0.4 stabilization audit corrected test expectations on an isolated branch.
75 Python test files differed in the subsequent DEV tree, three of them absent.
113 of 114 local failed identities matched the older pre-stabilization record;
the other was an exact 1.0.4.2 freeze assertion. The approved historical test
corrections were restored locally, the new DEV tests were retained, exact
current release metadata and the documented GBIF policy were checked, and
the two version-specific byte checks were run against the original frozen source.
Result: 2,342 passed, zero failed, one skipped, 260 subtests passed in the
current-release run; three checks passed in the historical-scope run (including
both frozen assertions); 24 public tests passed. All 222 original candidate
runtime files were unchanged by test reconciliation. Three attribution/license
documents were subsequently added; both redistributed BUFR JSON assets are
byte-identical to the tested assets.

No private CI, HA installation or production change was performed. The private
QA checkpoint includes the historical and reconciled harnesses and logs.
