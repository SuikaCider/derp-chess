#!/bin/bash
# Set up Derp Chess on a Mac: installs what is missing (Homebrew, Python, Stockfish, Anki), builds the Python
# environment in this folder, then asks the few questions it needs (setup_wizard.py).
#
#     ./setup.sh
#
# Safe to run again: what is already there is kept, and your settings keep every line you changed.
set -euo pipefail
cd "$(dirname "$0")"

say() { printf '\n\033[1m%s\033[0m\n' "$1"; }

if [ "$(uname)" != "Darwin" ]; then
  echo "STOP: this setup is for a Mac. On another system, follow \"By hand\" in README.md."
  exit 1
fi

load_brew() {   # Homebrew is not on the PATH of a Terminal window opened before it was installed
  local b
  for b in "$(command -v brew || true)" /opt/homebrew/bin/brew /usr/local/bin/brew; do
    if [ -n "$b" ] && [ -x "$b" ]; then eval "$("$b" shellenv)"; return 0; fi
  done
  return 1
}

find_python() {   # the first Python that is 3.11 or newer
  local p
  for p in "$(brew --prefix 2>/dev/null || true)/bin/python3" "$(command -v python3 || true)"; do
    if [ -n "$p" ] && [ -x "$p" ] && "$p" -c 'import sys; sys.exit(sys.version_info < (3, 11))' 2>/dev/null; then
      echo "$p"; return 0
    fi
  done
  return 1
}

has_anki() { [ -d "/Applications/Anki.app" ] || [ -d "$HOME/Applications/Anki.app" ]; }

missing=()
load_brew || missing+=("Homebrew (installs the others)")
find_python >/dev/null || missing+=("Python")
command -v stockfish >/dev/null || missing+=("Stockfish (the chess engine)")
has_anki || missing+=("Anki")

if [ ${#missing[@]} -gt 0 ]; then
  say "Setup will install:"
  printf '  - %s\n' "${missing[@]}"
  read -r -p "Press Return to go on, or Ctrl-C to stop. " _
fi

if ! load_brew; then
  say "Installing Homebrew. It asks for your Mac password; nothing shows as you type it."
  /bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"
  load_brew || { echo "STOP: Homebrew did not install. Read its message above, then run ./setup.sh again."; exit 1; }
fi
find_python >/dev/null || { say "Installing Python"; brew install python; }
command -v stockfish >/dev/null || { say "Installing Stockfish"; brew install stockfish; }
has_anki || { say "Installing Anki"; brew install --cask anki; }

python="$(find_python)" || { echo "STOP: no Python 3.11 or newer found after installing it."; exit 1; }
if ! .venv/bin/python -c 'import sys; sys.exit(sys.version_info < (3, 11))' 2>/dev/null; then
  say "Building the Python environment"
  "$python" -m venv --clear .venv
fi
.venv/bin/python -m pip install --quiet --disable-pip-version-check -r requirements.txt

exec .venv/bin/python setup_wizard.py
