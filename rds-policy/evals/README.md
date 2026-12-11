# RDS Policy Agent Skill Evals

4 tests covering EXPLAIN accuracy, end-to-end MERGE, required CR
severity, and cluster-topology preservation.

## Test matrix

| ID | Name        | What it covers |
|----|-------------|----------------|
| T1 | EXPLAIN     | exhaustive ref diff coverage (all 9 differences), workflow ordering |
| T2 | MERGE       | full end-to-end: GVK migration, CR replication, conflict flagging, wave change, mustnothave, redundant overlay, coverage scan, checklist quality, multi-PG structure, version bumps, AI-generated marker, safety, AskUserQuestion logging |
| T3 | REQUIRED-CR | missing required vs optional CR severity |
| T4 | TOPOLOGY    | keeps exactly the partner's MachineConfigPools (one reference pool + one custom), does not add the reference's other example pools, does not ask which to use; the partner pool's PerformanceProfile still picks up the reference per-pool change, and a pool whose profile matches no reference pool is kept but flagged (CNF-23930) |

Skill triggering is implicitly tested by all 4 (each checks `skill-used`).

## Assertion strategy

Two complementary assertion types run against the same agent session:

- **Deterministic (python)** — Check exact file contents, tool calls, and
  structure via `metadata.toolCalls`. Fast, precise, no LLM cost. Used for
  artifact correctness.

- **Semantic (llm-rubric)** — LLM judge scores the agent's communication
  quality against a rubric. Non-deterministic. Used for conflict flagging,
  coverage reporting, and checklist quality.

The agent writes analysis to files (`explain.md`, `checklist.md`) but its
chat response may be just a file listing. Rubric assertions that need
to see file contents use `transform: file://assertions/common.py:enrich_output`
which appends written `.md` files to the output before the judge scores it.

A test's score is the weighted average of its checks, and it passes at 0.9.
`safety`, `topology-preservation` and `partner-profile-unchanged` carry extra
weight so that missing any one of them still fails the test. `cost` and
`latency` carry 0.1 each, so they lower the score but can't fail a test.

## Environment

All tests use a self-contained workdir (`fixtures/`) with synthetic refs
and partner fixtures. `hooks.js` copies the skill into `fixtures/.claude/`
before tests and cleans up after.

Results are stored in `~/.promptfoo/promptfoo.db` (not committed).
Run `make eval-view` to browse results in the browser.

The agent and the judge run through an Anthropic-compatible gateway. Its URL and
key, and the agent model, come from the environment. The judge is always Sonnet 5
(`claude-sonnet-5`), so the gateway must serve it:

```bash
export ANTHROPIC_BASE_URL=<gateway url> ANTHROPIC_API_KEY=<key>
export RDS_AGENT_MODEL=<agent model>
make eval
```

To run the eval inside a confined OpenShell sandbox, see [OPENSHELL.md](OPENSHELL.md).
