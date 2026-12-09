#!/usr/bin/env bash
# Codespaces bootstrap: typst (PDF engine for pandoc) and the optional browser fallback.
set -euo pipefail
if ! command -v typst >/dev/null; then
  arch=$(uname -m)
  curl -fsSL "https://github.com/typst/typst/releases/latest/download/typst-${arch}-unknown-linux-musl.tar.xz" \
    | tar -xJ --strip-components=1 -C /tmp "typst-${arch}-unknown-linux-musl/typst"
  sudo install /tmp/typst /usr/local/bin/typst
fi
[ -f data.toml ] || cp data.example.toml data.toml
echo "Ready. Edit data.toml, then: python scripts/lint.py data.toml && python scripts/prospero.py run data.toml"
echo "Browser fallback (optional): pip install playwright && playwright install --with-deps chromium"
