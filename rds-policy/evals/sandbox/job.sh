#!/bin/sh
# Runs inside the sandbox, started by scripts/run.sh. Doesn't use make, which
# can't start commands in an OpenShell 0.1 sandbox.
cd "$(dirname "$0")/.." || exit 1
results=${SANDBOX_RESULTS_DIR:-/sandbox/rds-eval-results}
mkdir -p "$results"
unset VIRTUAL_ENV
PROMPTFOO_PYTHON="$(cd ../.. && pwd)/.venv/bin/python"
export PROMPTFOO_PYTHON PROMPTFOO_DISABLE_TELEMETRY=1

# shellcheck disable=SC2086
{
  npm ci &&
    (cd ../.. && uv sync) &&
    npx promptfoo eval --no-cache --max-concurrency "${PROMPTFOO_CONCURRENCY:-3}" \
      --output "$results/promptfoo.json" ${PROMPTFOO_EVAL_ARGS:-}
} >"$results/eval.log" 2>&1
status=$?

[ ! -d "$HOME/.promptfoo" ] || cp -R "$HOME/.promptfoo" "$results/promptfoo-state"
for path in /tmp/rds-merge-*; do [ ! -e "$path" ] || cp -R "$path" "$results/"; done
echo "$status" >"$results/exit-code"
