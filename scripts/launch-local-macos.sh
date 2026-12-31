#!/bin/bash
set -euo pipefail

# Run the checkout with the installed desktop release's models and cache.
cd "$(dirname "$0")/.."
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
