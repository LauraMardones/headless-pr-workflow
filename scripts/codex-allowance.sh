#!/usr/bin/env bash
# Reads the Codex allowance outside the sandbox and prints it for the allowance hook.
#
# The Codex allowance reader and the CODEX_ALLOWANCE_COMMAND hook (issue #639). `read` runs
# outside the Codex sandbox and writes the allowance file; `print` prints that file.
# Setup: docs/DISPATCHER-CODEX-WORKER.md → "Local Codex worker" → "Codex allowance file".
#
# Usage:
#   scripts/codex-allowance.sh read|print
#
# Exit codes: 0 done; 1 unreadable answer or file (one line on stderr); 2 bad arguments.
set -euo pipefail

SCRIPT_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
REPO_ROOT=$(dirname "$SCRIPT_DIR")
PYTHONPATH="$REPO_ROOT/src${PYTHONPATH:+:$PYTHONPATH}"
export PYTHONPATH

exec python -m headless_pr_workflow.dispatcher.codex_allowance "$@"
