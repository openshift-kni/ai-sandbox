.PHONY: setup preflight eval eval-repeat eval-view lint clean openshell-view help

REPO_ROOT := $(abspath ../..)
PROMPTFOO_PYTHON ?= $(REPO_ROOT)/.venv/bin/python
export PROMPTFOO_PYTHON

PROMPTFOO_EVAL_ARGS ?=
OPENSHELL_RESULTS_DIR ?= $(CURDIR)/results/$(if $(strip $(OPENSHELL_SANDBOX)),$(OPENSHELL_SANDBOX),latest)

setup: ## Install pinned eval dependencies (promptfoo + claude-agent-sdk)
	npm ci
	cd ../.. && uv sync

preflight: ## Verify the gateway URL, key and agent model are set before an eval run
	@missing=""; \
	for var in ANTHROPIC_BASE_URL ANTHROPIC_API_KEY RDS_AGENT_MODEL; do \
	  [ -n "$$(printenv $$var)" ] || missing="$$missing $$var"; \
	done; \
	if [ -n "$$missing" ]; then \
	  echo "preflight: unset var(s):$$missing" >&2; \
	  exit 1; \
	fi

# The agent has unrestricted bash and the eval needs no cluster, so KUBECONFIG
# is emptied.
eval: preflight ## Run all evals (single pass)
	KUBECONFIG=/dev/null npx promptfoo eval --no-cache $(PROMPTFOO_EVAL_ARGS)

eval-repeat: preflight ## Run all evals 3x to measure variance
	KUBECONFIG=/dev/null npx promptfoo eval --no-cache --repeat 3 $(PROMPTFOO_EVAL_ARGS)

eval-view: ## View eval results in browser
	npx promptfoo view

lint: ## Lint Python assertion files and the OpenShell scripts
	cd ../.. && uv run ruff check rds-policy/evals/assertions/
	shellcheck scripts/*.sh sandbox/*.sh

clean: ## Clear eval cache
	npx promptfoo cache clear

# ---- Host-side steps: one small script each in scripts/ ----

# `make openshell-run` runs `scripts/run.sh`, and so on. The scripts also run
# directly; settings given to make are passed through to them. Each script's
# header lists the variables it reads.
openshell-%:
	@scripts/$*.sh

openshell-view: ## View downloaded results with the preserved Promptfoo database
	@test -f "$(OPENSHELL_RESULTS_DIR)/promptfoo-state/promptfoo.db" || { echo "no downloaded Promptfoo database in $(OPENSHELL_RESULTS_DIR)" >&2; exit 1; }
	PROMPTFOO_CONFIG_DIR="$(OPENSHELL_RESULTS_DIR)/promptfoo-state" npx promptfoo view

help: ## Show this help
	@grep -E '^[a-zA-Z0-9_-]+:.*?## .*$$' $(MAKEFILE_LIST) | sort | awk 'BEGIN {FS = ":.*?## "}; {printf "\033[36m%-28s\033[0m %s\n", $$1, $$2}'
	@printf '\033[36m%-28s\033[0m %s\n' 'openshell-<script>' 'Run scripts/<script>.sh: setup, run, collect, clean'
