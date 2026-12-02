---
id: TASK-174
title: >-
  binder: bind match/case patterns (value patterns as attribute refs, captures
  as definitions)
status: In Progress
assignee:
  - '@claude'
created_date: '2026-12-02T17:55:08Z'
updated_date: '2026-12-02T18:00:45Z'
labels:
  - binder
  - bug
  - size-2
dependencies: []
priority: high
---

## Description

<!-- SECTION:DESCRIPTION:BEGIN -->
no-unresolved-refs reports false positives on match statements. The binder has no match_statement handler, so the generic walker reads every identifier inside a case pattern as a bare name: in `case Color.RED:` (a dotted_name in tree-sitter, not an attribute) `RED` becomes an unresolved bare read, and `case _ as x:` never declares `x`, so the binding and every use of it are flagged.

Reported against 0.2.0 at cd78c2c with a repro of value patterns via `from m import Color` and `m.Color`, or-patterns, a single-case match, and `case _ as unreachable` + `assert_never(unreachable)`; seen in scrumkit (domain.TaskState.X) and opskit edges.py.
<!-- SECTION:DESCRIPTION:END -->

## Acceptance Criteria
<!-- AC:BEGIN -->
- [x] #1 A value pattern (dotted name with a dot, e.g. Color.RED or kinds.Color.RED) emits a read of its root plus attribute references with receiver metadata, the same shape as the expression Color.RED, so no-unresolved-refs reports nothing for it in single cases, or-patterns, class-pattern keywords, sequences and mapping keys
- [x] #2 Capture targets (bare names, as targets, *rest and **rest) are declared as variables in the enclosing scope, so the binding is not a reference and later uses in the guard and body resolve
- [x] #3 Class names in class patterns and the subject and guard expressions are still recorded as references; keyword names in class patterns are not references
- [x] #4 The reported repro produces zero findings, and scripts/verify-repo.sh passes
<!-- AC:END -->

## Implementation Plan

<!-- SECTION:PLAN:BEGIN -->
1. references.py: emit_dotted_value_reference - root READ plus one <unresolved>.attr reference per later part, with receiver root/chain, mirroring _emit_attribute_reference.
2. New binder/patterns.py: visit_match_statement visits the subject, then per case_clause binds the pattern (captures declared via declare_variable, value patterns and class names via step 1, keyword names skipped), then the guard and body.
3. Dispatch match_statement in binder.visit_node.
4. Tests in tests/test_binder_match_patterns.py (binder shape) and a no-unresolved-refs check over the repro.
5. verify-repo.sh, then release 0.2.1.
<!-- SECTION:PLAN:END -->

## Implementation Notes

<!-- SECTION:NOTES:BEGIN -->
- Cause: no match_statement handler; the generic walk read pattern identifiers as bare names. tree-sitter writes value patterns as dotted_name, not attribute, and case-level as_pattern has no as_pattern_target.
- binder/patterns.py binds patterns; references.emit_dotted_name_reference gives Color.RED in a case the same reference shape as the expression.
- Side effect: find-references and rename --include-receivers now reach enum members in case patterns (rename used to miss them).
- move-symbol's _binder_blind_bindings scanned case captures because the binder could not see them; following the TASK-159 type-parameter precedent the scan now covers only the unpacking as-target, and test_binder_blind_bindings pins the new premise. The move-symbol case_* bodies still pass, now through the binder.
- Repro (11 findings on cd78c2c) -> 0. Undefined roots (case Missing.X, case Nope()) and guards are still reported.
- verify-repo.sh: PASS (3924 passed, ruff, self-lint). check --strict findings unchanged vs main (2 pre-existing heuristics in refactor/batch.py).
<!-- SECTION:NOTES:END -->

## Final Summary

<!-- SECTION:FINAL_SUMMARY:BEGIN -->
Bind match/case patterns as patterns, not expressions.

no-unresolved-refs flagged every enum member in a value pattern (case Color.RED:, case kinds.Color.RED:, or-patterns) and every capture used after case _ as x:, because the binder had no match_statement handler and read pattern identifiers as bare names.

Changes:
- binder/patterns.py: value patterns and class names are read as attribute chains (same reference shape as the expression), captures (bare names, as, *rest, **rest) are declared in the enclosing scope before the guard and body, keyword names in class patterns are syntax.
- references.emit_dotted_name_reference: the dotted_name equivalent of _emit_attribute_reference.
- refactor/preconditions/move.py: the binder-blind scan drops case captures (the binder declares them now) and keeps the unpacking as-target.

User impact: exhaustive match + assert_never is clean under no-unresolved-refs; find-references and rename --include-receivers now include enum members used in case patterns.

Tests: tests/test_binder_match_patterns.py (14, 11 fail without the fix); test_binder_blind_bindings updated to the new premise; scripts/verify-repo.sh PASS.
<!-- SECTION:FINAL_SUMMARY:END -->
