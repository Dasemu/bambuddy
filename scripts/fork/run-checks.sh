#!/usr/bin/env bash
# Run every check the fork must pass: upstream's backend and frontend suites
# (lint, types, tests, i18n, build) plus the fork's own tests.
#
#   scripts/fork/run-checks.sh [--backend-only|--frontend-only]
set -Eeuo pipefail
cd "$(git rev-parse --show-toplevel)"

mode="${1:-all}"
status=0

if [ "$mode" != "--frontend-only" ]; then
  echo "== Fork tests (backend/tests/business)"
  venv/bin/python3 -m pytest backend/tests/business -q || status=1
  echo "== Upstream backend checks (test_backend.sh)"
  ./test_backend.sh || status=1
fi

if [ "$mode" != "--backend-only" ]; then
  echo "== Frontend checks (test_frontend.sh)"
  ./test_frontend.sh || status=1
fi

exit "$status"
