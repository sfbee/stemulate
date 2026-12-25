#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
if ! command -v ffmpeg >/dev/null; then
  echo "Install FFmpeg first: brew install ffmpeg libsndfile" >&2
  exit 1
fi
PYTHON="${PYTHON:-python3.10}"
"$PYTHON" -c 'import sys; assert sys.version_info[:2] == (3,10), "Use Python 3.10 for model compatibility"'
"$PYTHON" -m venv .venv
.venv/bin/python -m pip install --upgrade pip
if [[ "$(uname -s)" == Darwin && "$(uname -m)" == arm64 ]]; then
  .venv/bin/python -m pip install -c docs/requirements-macos-arm64.txt -e '.[desktop,models,mcp,test]'
else
  .venv/bin/python -m pip install -e '.[desktop,models,mcp,test]'
fi
.venv/bin/python -m pip check
.venv/bin/stemscribe-cli doctor
echo "Launch: .venv/bin/stemscribe"
