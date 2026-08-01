#!/usr/bin/env bash
# release.sh — publish `june-adk` to PyPI via a v* tag.
#
# Same pattern as june_ai/scripts/release_bench.sh: this script is the safe
# LOCAL PREFLIGHT ONLY — it runs the suite + a hermetic build/twine check
# BEFORE tagging, then pushes the tag. The tag triggers
# .github/workflows/publish.yml, which publishes to PyPI via Trusted
# Publishing (OIDC — no API token stored anywhere, none needed here).
#
# HERMETIC ALL THE WAY: the preflight creates its OWN venv and installs the
# package + dev deps into it, so it never assumes pytest/langgraph/langchain
# exist on the machine, and never inherits the SP-phase private pip index.
#
# One-time PyPI setup (before the FIRST release): on pypi.org → your account →
# Publishing → add a "pending publisher": project `june-adk`, owner
# `Junemind`, repo `june-adk`, workflow `publish.yml`, environment blank.
#
#   bash scripts/release.sh
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_ROOT"

VER="$(python3 -c "import tomllib;print(tomllib.load(open('pyproject.toml','rb'))['project']['version'])")"
TAG="v$VER"
echo "• june-adk version: $VER  → tag: $TAG"

# Guard 0: this must be a pushed git repo — the tag IS the publish trigger.
if ! git rev-parse --git-dir >/dev/null 2>&1; then
  echo "✗ not a git repository yet. First:  git init && git add -A && git commit" >&2
  echo "  then:  gh repo create Junemind/june-adk --public --source=. --push" >&2
  exit 1
fi

# Guard 1: tag must not already exist (locally or on origin).
if git rev-parse -q --verify "refs/tags/$TAG" >/dev/null \
   || git ls-remote --tags origin "$TAG" 2>/dev/null | grep -q "refs/tags/$TAG$"; then
  echo "✗ tag $TAG already exists. Bump version in pyproject.toml first." >&2
  exit 1
fi

# Guard 2: clean tree (the tag must point at a committed state).
if [[ -n "$(git status --porcelain)" ]]; then
  echo "✗ working tree not clean — commit/stash first." >&2
  git status --short; exit 1
fi

# Hermetic pip: a dev machine set up for the SP phase points pip at the
# private `june` runtime index, which does not carry build/twine/pytest.
# Pin the PUBLIC index for everything below, including `python -m build`'s
# PEP 517 isolated env. Override only if you mirror PyPI yourself.
PYPI_PUBLIC_INDEX="${PYPI_PUBLIC_INDEX:-https://pypi.org/simple}"
export PIP_INDEX_URL="$PYPI_PUBLIC_INDEX" PIP_EXTRA_INDEX_URL=""

# Dedicated preflight venv — assume NOTHING about the machine's Python env.
echo "• creating preflight venv ..."
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
python3 -m venv "$WORK/venv"
PY="$WORK/venv/bin/python"
"$PY" -m pip install --quiet --upgrade pip
"$PY" -m pip install --quiet -e ".[db,dev]" build twine

# Preflight 1: suite + lint must pass.
echo "• running test suite + lint ..."
"$PY" -m pytest -q
"$PY" -m ruff check src tests

# Preflight 2: real build + metadata check (mirrors what the Action does).
# Clean ALL stale artifacts — a stale build/ tree can contaminate the wheel.
echo "• build + twine check ..."
rm -rf dist build ./*.egg-info
"$PY" -m build
"$PY" -m twine check dist/*

# Preflight 3: the wheel installs and the console script answers, clean venv.
echo "• wheel smoke (fresh venv) ..."
python3 -m venv "$WORK/smoke"
"$WORK/smoke/bin/pip" install --quiet --index-url "$PYPI_PUBLIC_INDEX" dist/*.whl
"$WORK/smoke/bin/june-adk" --help >/dev/null

# Confirm — this triggers a REAL publish to public PyPI.
echo
read -r -p "Push $TAG to origin (Junemind/june-adk) and publish june-adk $VER to PyPI? [y/N] " ans
[[ "$ans" == "y" || "$ans" == "Y" ]] || { echo "aborted."; exit 0; }

git tag "$TAG"
git push origin "$TAG"

echo
echo "✓ pushed $TAG. The publish Action is now running:"
echo "    https://github.com/Junemind/june-adk/actions/workflows/publish.yml"
echo "  When it's green, verify from a clean env:"
echo "    pip install --no-cache-dir 'june-adk[sqlite]==$VER' && june-adk --help"
