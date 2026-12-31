#!/bin/bash
set -euo pipefail

# Both modes use the installed desktop release's models and cache.
cd "$(dirname "$0")/.."
if [[ $# -eq 1 && $1 == --test-build ]]; then
    launcher="$PWD/build/test-build/Stemulate/Contents/MacOS/Stemulate"
    if [[ ! -x "$launcher" ]]; then
        echo "Test build unavailable. Run make test-build from the repository root first." >&2
        exit 1
    fi
    exec "$launcher"
elif [[ $# -ne 0 ]]; then
    echo "Usage: $0 [--test-build]" >&2
    exit 2
fi

root="$HOME/Library/Application Support/Stemulate"
source "$HOME/Applications/Stemulate.app/Contents/Resources/recovery.sh"
IFS= read -r release < "$root/current-release"
valid_release_id "$release" || exit 1
runtime="$root/releases/$release"
configure_runtime_environment "$root" "$runtime"
export PATH="/opt/homebrew/bin:/opt/homebrew/sbin:/usr/bin:/bin:/usr/sbin:/sbin"
export PYTHONPATH="$PWD/src"
export PYTORCH_ENABLE_MPS_FALLBACK=1
exec "$runtime/venv/bin/python" -m stemulate.gui
