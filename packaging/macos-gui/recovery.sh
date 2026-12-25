#!/bin/bash
# Sourced by the installer and launcher. All recovery state lives in a new
# release; no project directory, shared cache or old interpreter is removed.
valid_release_id() {
  [[ "$1" =~ ^[0-9]+\.[0-9]+\.[0-9]+\.[A-Za-z0-9]+$ ]]
}

read_generation() {
  local release="$1" generation=""
  if [[ -f "$release/cache-generation" ]]; then
    IFS= read -r generation < "$release/cache-generation" || true
    if valid_release_id "$generation"; then printf '%s\n' "$generation"; fi
  fi
  return 0
}

configure_install_environment() {
  local root="$1" release="$2" mode="$3" cache="$4"
  local previous="" generation=""
  export UV_PYTHON_INSTALL_DIR="$root/python"
  export UV_CACHE_DIR="$cache/uv"
  export TORCH_HOME="$cache/torch"
  if [[ "$mode" == force ]]; then
    generation="$(basename "$release")"
    valid_release_id "$generation" || return 1
    export UV_PYTHON_INSTALL_DIR="$release/python"
    export UV_CACHE_DIR="$release/uv-cache"
    export PIP_NO_CACHE_DIR=1
    echo "Force repair: downloading a fresh managed Python, dependencies and model checkpoints."
  elif [[ -f "$root/current-release" ]]; then
    IFS= read -r previous < "$root/current-release" || true
    if valid_release_id "$previous"; then
      generation="$(read_generation "$root/releases/$previous")"
    fi
  fi
  if [[ -n "$generation" ]]; then
    printf '%s\n' "$generation" > "$release/cache-generation"
    export TORCH_HOME="$root/releases/$generation/torch"
    export STEMULATE_CACHE_GENERATION="$generation"
    echo "Using isolated transcription cache generation: $generation"
  fi
}

configure_runtime_environment() {
  local root="$1" release="$2" generation=""
  generation="$(read_generation "$release")"
  if [[ -n "$generation" ]]; then
    export TORCH_HOME="$root/releases/$generation/torch"
    export STEMULATE_CACHE_GENERATION="$generation"
  else
    unset STEMULATE_CACHE_GENERATION
    export TORCH_HOME="$HOME/Library/Caches/Stemulate/torch"
    if [[ ! -d "$TORCH_HOME" && -d "$HOME/Library/Caches/StemScribe/torch" ]]; then
      export TORCH_HOME="$HOME/Library/Caches/StemScribe/torch"
    fi
  fi
}
