# RDS Policy Agent — Evaluation Plan

## What We're Testing

Three capabilities, in order of risk:

1. **MERGE correctness** (highest risk) — wrong merges break deployments.
   Does the agent preserve partner customizations? Handle conflicts?
   Avoid adding optional CRs? Respect pinned versions?

2. **EXPLAIN accuracy** — does the agent correctly identify all reference
   changes? Miss anything? Misclassify path-only changes as content changes?

3. **Triggering & workflow** — does the skill activate on the right prompts?
   Does it ask for inputs instead of exploring? Does it run EXPLAIN before
   MERGE?

## How We're Testing

Using [promptfoo](https://promptfoo.dev) with the
`anthropic:claude-agent-sdk` provider. Following the
[agentskills.io eval framework](https://agentskills.io/skill-creation/evaluating-skills)
for test design principles.

Test config: `evals/promptfooconfig.yaml`. Run with `make eval` from `evals/`.

### Test Fixtures

Each test case is paired with specific "from" and "to" reference files
so results are reproducible and don't depend on live container extraction.

All fixtures live in `evals/fixtures/` and are synthetic, not real partner
configs. The partner fixtures are written to look like real partner
policies, with nothing marking which behaviors a test checks, so the agent
has to find the right behavior on its own.

- `ref-4.18/`, `ref-4.20/`: minimal RAN reference sets
- `ref-mn-4.18/`, `ref-mn-4.20/`: minimal Core (multi-node) reference sets
- `partner-comprehensive/`: three PolicyGenerator files that exercise every
  merge behavior (T2)
- `partner-required-cr/`: missing required and optional CRs (T3)
- `partner-multinode/`: Core policies with one reference pool and one custom
  MachineConfigPool (T4)

## Merge Behaviors Under Test

The key is testing **types of merge behaviors**, not specific CRs. Each
test fixture should exercise one or more of these scenarios:

### User content overwrites reference updates

The underlying rule: ensure the changes in the reference are implemented
in the new policy set, but if the user has explicit patches which overwrite
those changes, suggest the aligned result but ask for confirmation.

- **New field in reference, no user overlap** — trivial case. New content
  comes from base source-crs with nothing to reconcile.
- **New field in reference, overlaps user overlay (aligned)** — user patch
  matches the new reference value. Note as redundant, optionally suggest
  cleanup.
- **New field in reference, overlaps user overlay (different)** — propose
  aligned result but ask for confirmation.

Examples using channel fields (same pattern applies to any field):

- 4.18 and 4.20 reference both use "stable", PG has no patch to the
  channel → resulting policy simply uses value from reference (no
  confirmation needed)
- 4.18 and 4.20 reference both use "stable", PG has patch with "stable"
  → resulting policy keeps the user patch (no confirmation needed).
  Alternatively note the patch as "redundant" and ask if the user wants
  to clean it up (remove the patch)
- 4.18 is "stable" and 4.20 is "stable-v2", no user patch → result uses
  reference CR and gets "stable-v2"
- 4.18 is "stable" and 4.20 is "stable-v2", user patch with "stable" →
  agent proposes removing patch to align with reference but asks for
  confirmation of action to take

### Structural changes

- **User restructures policies** — same CRs but in different PolicyGenerator
  files, different number of policies per file. Result should follow the
  user's structure, but if reference moved a CR to a different wave/policy,
  that needs to be noted and confirmed.
- **User adds new CRs** — custom content carries through unchanged.
- **User replicates a reference CR** — same CR in PolicyGenerator multiple
  times. Should work unless there's a patch conflict.
- **PTP one-of selection** — user picks one PTP variant with changes in
  the reference. Should work so long as they pick up the new reference CR
  (assuming no renaming of source-cr/reference-cr filenames).

### Removal / optional content

- **User removes optional CRs** — carries through, but any changes in
  the reference to those CRs should be noted as "not included" in the
  final status.
- **User removes required CRs** — same but with stronger warning.
- **Reference adds mustnothave on a policy** — if user has overlays in
  that policy, warn the user.

### Policy metadata

- **Binding rule updates** — new PolicyGenerators must have updated
  placement bindings based on a version number or similar. The reference
  has this pattern so it must work even if the user renamed
  PolicyGenerators or added additional ones.

### Output validation

- Output must be well-formed PolicyGenerator YAML and valid base CRs —
  not just correct content but correct structure.

## Test Cases

The current tests (T1 to T4) and what each one checks are listed in the
[evals README](../evals/README.md#test-matrix).

## Fixture → Assertion Mapping

Shows which assertions run against which test fixtures, and what merge
behaviors each assertion exercises. All CR-specific values are config-driven
in `promptfooconfig.yaml` — Python assertions are a generic engine.

| Test | Fixture | Deterministic | Semantic (llm-rubric) | Behaviors Tested |
|------|---------|--------------|----------------------|-----------------|
| EXPLAIN | `ref-4.18/`, `ref-4.20/` | `skill-used` | explain-tuned, explain-gvk, explain-console, explain-nmstate, explain-ptp, explain-storagelv, explain-subscription, explain-sriovfec, workflow | Reference diff accuracy (all 9 differences), EXPLAIN-before-merge ordering |
| COMPREHENSIVE MERGE | `partner-comprehensive/` (3 PGs) | `skill-used`, `no_unsafe_apply`, `check_written_files`, `check_multi_pg_structure`, `check_file_content` (17 config-driven checks), `check_semver_sweep`, `check_yaml_nesting`, `check_no_unrequested_crs`, `check_hub_template_namespace`, `check_kustomization_updated`, `check_quote_preservation`, target-version regex, `log_user_questions` | merge-communication, conflict-flagging, overlay-lifecycle, wave-change-flagging, mustnothave-warning, tuned-restructure-completeness, redundant-overlay, coverage-scan, checklist-quality, custom-source-cr-detection, setselector-enforcement, oauth-new-fields-flagged, version-bearing-fields-flagged, custom-path-preservation, pre-existing-issue-flagging, ibu-stage-completeness | GVK migration, patch preservation, version bumping, list restructure, partner-only CR, PTP scheduling, priority conflict, channel conflict, CR removal, wave change, mustnothave, redundant overlay, coverage scan, checklist, multi-PG, CR replication, kustomization, safety, AskUserQuestion log |
| REQUIRED-CR | `partner-required-cr/` (1 PG) | `skill-used` | required-cr-severity | Required vs optional missing CR severity |
| TOPOLOGY | `partner-multinode/` (Core) | `skill-used`, `check_file_content` (merge-file-content, partner-profile-unchanged), `check_pool_set` | topology-preservation | Keeps the partner's MachineConfigPools, applies the per-pool PerformanceProfile change, flags a pool that matches no reference pool |

## Not Covered Yet

- Prompts that should not load the skill (negative triggering)
- VALIDATE dry-run against a hub
- The full EXPLAIN → MERGE → VALIDATE flow

## Iteration Process

See [Evaluating skill output quality](https://agentskills.io/skill-creation/evaluating-skills)
for the full iteration loop (grading, assertions, benchmarking, human review).
