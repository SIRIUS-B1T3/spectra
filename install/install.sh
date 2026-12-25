#!/bin/sh
# Spectra Unix kurucusu (POSIX sh). Örnek: curl -fsSL https://.../install.sh | sh
set -eu

OWNER="__OWNER__"
PLACEHOLDER="__OWN""ER__"
REPO="spectra"

find_python() {
  for cand in python3 python; do
    if command -v "$cand" >/dev/null 2>&1; then
      if "$cand" -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)" 2>/dev/null; then
        echo "$cand"
        return 0
      fi
    fi
  done
  echo "[install] Python >= 3.10 bulunamadı." >&2
  exit 1
}

PY="$(find_python)"
URL="${SPECTRA_BOOTSTRAP_URL:-}"
if [ -z "$URL" ]; then
  EFF_OWNER="${SPECTRA_OWNER:-$OWNER}"
  if [ -z "$EFF_OWNER" ] || [ "$EFF_OWNER" = "$PLACEHOLDER" ]; then
    echo "[install] SPECTRA_OWNER veya SPECTRA_BOOTSTRAP_URL tanımlı değil." >&2
    exit 1
  fi
  URL="https://github.com/${EFF_OWNER}/${REPO}/releases/latest/download/bootstrap.py"
fi

TMP="$(mktemp "${TMPDIR:-/tmp}/spectra-bootstrap.XXXXXX.py")"
trap 'rm -f "$TMP"' EXIT

if command -v curl >/dev/null 2>&1; then
  curl -fsSL "$URL" -o "$TMP"
elif command -v wget >/dev/null 2>&1; then
  wget -qO "$TMP" "$URL"
else
  "$PY" -c "import urllib.request, sys; open(sys.argv[2], 'wb').write(urllib.request.urlopen(sys.argv[1]).read())" "$URL" "$TMP"
fi

exec "$PY" "$TMP" "$@"
