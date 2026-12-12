#!/usr/bin/env sh
# One-command setup for Linux and macOS:  sh scripts/setup.sh [--check] [--skip-tests] [--skip-docker]
#   --check        only check prerequisites and print what is missing
#   --skip-tests   do not run pytest -m "not docker" at the end
#   --skip-docker  do not pull sandbox images or build the factory image
# Exit codes: 0 all done, 1 a prerequisite is missing or a step failed, 2 done but Docker steps skipped.
set -u
case "$0" in */*) cd "${0%/*}/.." || exit 1 ;; *) cd .. || exit 1 ;; esac

CHECK=0; SKIP_TESTS=0; SKIP_DOCKER=0
for arg in "$@"; do
  case "$arg" in
    --check) CHECK=1 ;;
    --skip-tests) SKIP_TESTS=1 ;;
    --skip-docker) SKIP_DOCKER=1 ;;
    -h|--help) sed -n '2,6p' "$0"; exit 0 ;;
    *) echo "unknown option: $arg" >&2; exit 1 ;;
  esac
done

MISSING=0; NODOCKER=0; PYTHON=""
say() { printf '%s\n' "$*"; }
ok() { say "  [ok]      $*"; }
miss() { say "  [MISSING] $*"; MISSING=$((MISSING + 1)); }
step() { say ""; say "== $* =="; }

step "Checking prerequisites"
for candidate in python3 python; do
  if command -v "$candidate" >/dev/null 2>&1 &&
     "$candidate" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)' 2>/dev/null; then
    PYTHON="$candidate"; break
  fi
done
if [ -n "$PYTHON" ]; then ok "Python $("$PYTHON" -c 'import platform; print(platform.python_version())')"
else miss "Python 3.11 or newer: install it from https://www.python.org/downloads/ or with your package manager"; fi

if command -v git >/dev/null 2>&1; then ok "$(git --version)"
else miss "Git: install it from https://git-scm.com/downloads"; fi

if [ "$SKIP_DOCKER" -eq 1 ]; then say "  [skipped] Docker (--skip-docker)"; NODOCKER=1
elif ! command -v docker >/dev/null 2>&1; then
  miss "Docker: install Docker Engine or Docker Desktop from https://docs.docker.com/get-docker/"; NODOCKER=1
elif ! docker info >/dev/null 2>&1; then
  miss "Docker is installed but the daemon does not answer: start Docker, or add your user to the docker group"; NODOCKER=1
else ok "Docker $(docker version --format '{{.Server.Version}}' 2>/dev/null)"; fi

# Docker is optional for the core flow's tests (the sandbox falls back to a subprocess), so it
# only blocks the image steps. Python and Git are required.
REQUIRED_MISSING=0
[ -z "$PYTHON" ] && REQUIRED_MISSING=1
command -v git >/dev/null 2>&1 || REQUIRED_MISSING=1
if [ "$CHECK" -eq 1 ]; then
  say ""; [ "$MISSING" -eq 0 ] && say "All prerequisites found." || say "$MISSING prerequisite(s) missing (see above)."
  [ "$MISSING" -eq 0 ] && exit 0 || exit 1
fi
if [ "$REQUIRED_MISSING" -eq 1 ]; then say ""; say "Stopping: install the missing prerequisites above, then run this script again."; exit 1; fi

step "Environment file"
if [ -f .env ]; then say "  .env exists, left as it is"
else cp .env.example .env && say "  created .env from .env.example (LLM_PROVIDER=mock; add keys later)"; fi

step "Python environment"
if [ ! -d .venv ]; then "$PYTHON" -m venv .venv || { say "could not create .venv"; exit 1; }; fi
if [ -x .venv/bin/python ]; then VPY=.venv/bin/python; else VPY=.venv/Scripts/python; fi
"$VPY" -m pip install --quiet --upgrade pip && "$VPY" -m pip install --quiet -e ".[dev]" \
  || { say "pip install failed (see the error above)"; exit 1; }
say "  installed the package and the dev tools"

if [ "$NODOCKER" -eq 0 ]; then
  step "Sandbox images for the enabled language profiles"
  "$VPY" scripts/pull_images.py || say "  some images could not be pulled; the sandbox pulls them on first use"
  step "Factory image"
  docker build -f docker/factory.Dockerfile -t factory:latest . || { say "docker build failed"; exit 1; }
fi

step "Database"
"$VPY" -m factory.storage.migrate || { say "migration failed"; exit 1; }

if [ "$SKIP_TESTS" -eq 0 ]; then
  step "Tests (pytest -m \"not docker\")"
  "$VPY" -m pytest -m "not docker" -q || { say "tests failed (see above)"; exit 1; }
fi

step "Done"
say "  Start the stack:   docker compose up --build"
say "  Open:              http://127.0.0.1:8000"
[ "$NODOCKER" -eq 1 ] && { say "  Docker steps were skipped: install or start Docker, then run this script again."; exit 2; }
exit 0
