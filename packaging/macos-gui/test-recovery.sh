#!/bin/bash
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd -P)"
source "$HERE/recovery.sh"
TEST_ROOT="$(mktemp -d)"
trap 'rm -rf "$TEST_ROOT"' EXIT
export HOME="$TEST_ROOT/home"
ROOT="$HOME/Library/Application Support/Stemulate"
CACHE="$HOME/Library/Caches/Stemulate"
OLD="$ROOT/releases/0.1.9.old"
NEW="$ROOT/releases/0.1.10.fresh"
NORMAL="$ROOT/releases/0.1.10.normal"
mkdir -p "$OLD" "$NEW" "$NORMAL" "$CACHE/torch" "$ROOT/python"
echo 'old model' > "$CACHE/torch/checkpoint"
echo 'old Python' > "$ROOT/python/marker"
printf '%s\n' '0.1.9.old' > "$ROOT/current-release"
configure_install_environment "$ROOT" "$NEW" force "$CACHE"
[[ "$UV_PYTHON_INSTALL_DIR" == "$NEW/python" ]]
[[ "$UV_CACHE_DIR" == "$NEW/uv-cache" ]]
[[ "$TORCH_HOME" == "$NEW/torch" ]]
[[ "$PIP_NO_CACHE_DIR" == 1 ]]
[[ "$(read_generation "$NEW")" == 0.1.10.fresh ]]
[[ "$(cat "$ROOT/current-release")" == 0.1.9.old ]]
[[ "$(cat "$CACHE/torch/checkpoint")" == 'old model' ]]
[[ "$(cat "$ROOT/python/marker")" == 'old Python' ]]
configure_runtime_environment "$ROOT" "$NEW"
[[ "$STEMULATE_CACHE_GENERATION" == 0.1.10.fresh && "$TORCH_HOME" == "$NEW/torch" ]]
printf '%s\n' '0.1.10.fresh' > "$ROOT/current-release"
configure_install_environment "$ROOT" "$NORMAL" full "$CACHE"
[[ "$(read_generation "$NORMAL")" == 0.1.10.fresh ]]
[[ "$TORCH_HOME" == "$NEW/torch" ]]
configure_runtime_environment "$ROOT" "$NORMAL"
[[ "$STEMULATE_CACHE_GENERATION" == 0.1.10.fresh ]]
configure_runtime_environment "$ROOT" "$OLD"
[[ -z "${STEMULATE_CACHE_GENERATION:-}" && "$TORCH_HOME" == "$CACHE/torch" ]]
printf '%s\n' '../malicious' > "$OLD/cache-generation"
[[ -z "$(read_generation "$OLD")" ]]
# Test the real GUI wrapper against a fake engine; no macOS setup is executed.
mkdir -p "$TEST_ROOT/wrapper/resources" "$TEST_ROOT/wrapper/session"
cat > "$TEST_ROOT/wrapper/resources/install-engine.sh" <<'STUB'
#!/bin/bash
printf 'args: %s\n' "$*"
exit 7
STUB
if /bin/bash "$HERE/run-setup.sh" "$TEST_ROOT/wrapper/resources" "$TEST_ROOT/wrapper/session" force; then
  echo "Expected fake engine failure" >&2; exit 1
fi
[[ "$(cat "$TEST_ROOT/wrapper/session/result")" == 7 ]]
grep -Fq 'args: --force' "$TEST_ROOT/wrapper/session/setup.log"
echo "Force recovery environment, persistence, preserved old files, invalid generation, and wrapper dispatch/exit status passed."
