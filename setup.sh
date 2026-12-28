#!/bin/bash
# Shkarkon yt-dlp, deno, ffmpeg dhe ffprobe në bin/. Me --update i rifreskon.
set -euo pipefail
cd "${MX_HOME:-$(dirname "$0")}"
mkdir -p bin
TMP="$(mktemp -d)"; trap 'rm -rf "$TMP"' EXIT
case "$(uname -m)" in
  arm64|aarch64) DENO=aarch64; FF=arm64 ;;
  *)             DENO=x86_64;  FF=amd64 ;;
esac
if [ "$(uname -s)" = Linux ]; then
  PY=python3; DENO="$DENO-unknown-linux-gnu"; CF="cloudflared-linux-$FF"
  if [ "$FF" = arm64 ]; then YT=yt-dlp_linux_aarch64; else YT=yt-dlp_linux; fi
else
  PY=/usr/bin/python3; DENO="$DENO-apple-darwin"; CF="cloudflared-darwin-$FF.tgz"; YT=yt-dlp_macos
fi
UPDATE="${1:-}"
need() { [ "$UPDATE" = "--update" ] || [ ! -x "bin/$1" ]; }
get()  { curl -fL --proto '=https' --retry 4 --retry-delay 3 --retry-all-errors --progress-bar -o "$2" "$1"; }
sha()  { if command -v sha256sum >/dev/null; then sha256sum "$1"; else shasum -a 256 "$1"; fi | cut -d' ' -f1; }
check() { # skedari, hash-i i pritur
  [ -n "$2" ] && [ "$(sha "$1")" = "$2" ] || { echo "Checksum i gabuar: $1" >&2; exit 1; }
}
install_bin() { chmod +x "$1"; mv -f "$1" "bin/$2"; }

if [ "$UPDATE" = "--web" ]; then
  # Vetëm lidhja nga interneti: Cloudflare Tunnel, me checksum nga GitHub.
  echo "cloudflared (20 MB)"
  get https://api.github.com/repos/cloudflare/cloudflared/releases/latest "$TMP/rel.json"
  read -r URL SUM < <("$PY" -I -c 'import json,sys
for a in json.load(open(sys.argv[1]))["assets"]:
    if a["name"] == sys.argv[2]: print(a["browser_download_url"], (a.get("digest") or "").replace("sha256:", ""))' "$TMP/rel.json" "$CF")
  get "$URL" "$TMP/cf.tgz"; check "$TMP/cf.tgz" "$SUM"
  case "$CF" in *.tgz) tar -xzf "$TMP/cf.tgz" -C "$TMP" cloudflared ;; *) mv "$TMP/cf.tgz" "$TMP/cloudflared" ;; esac
  install_bin "$TMP/cloudflared" cloudflared
  echo "Gati."; exit 0
fi

if need yt-dlp; then
  echo "yt-dlp (38 MB)"
  B=https://github.com/yt-dlp/yt-dlp/releases/latest/download
  get "$B/$YT" "$TMP/yt-dlp"; get "$B/SHA2-256SUMS" "$TMP/sums"
  check "$TMP/yt-dlp" "$(awk -v n="$YT" '$2==n{print $1}' "$TMP/sums")"
  install_bin "$TMP/yt-dlp" yt-dlp
fi
if need deno; then
  echo "deno (40 MB)"
  Z="deno-$DENO.zip"; B=https://github.com/denoland/deno/releases/latest/download
  get "$B/$Z" "$TMP/deno.zip"; get "$B/$Z.sha256sum" "$TMP/deno.sum"
  check "$TMP/deno.zip" "$(grep -oE '[0-9a-fA-F]{64}' "$TMP/deno.sum" | head -1 | tr 'A-F' 'a-f')"
  "$PY" -I -m zipfile -e "$TMP/deno.zip" "$TMP"; install_bin "$TMP/deno" deno
fi
if [ "$(uname -s)" = Linux ] && { [ ! -x bin/ffmpeg ] || [ ! -x bin/ffprobe ]; }; then
  echo "ffmpeg (60 MB)"
  N=linux64; [ "$FF" = arm64 ] && N=linuxarm64
  Z="ffmpeg-master-latest-$N-gpl.tar.xz"; B=https://github.com/yt-dlp/FFmpeg-Builds/releases/latest/download
  get "$B/$Z" "$TMP/ff.tar.xz"; get "$B/checksums.sha256" "$TMP/ff.sums"
  check "$TMP/ff.tar.xz" "$(awk -v n="$Z" '$2==n{print $1}' "$TMP/ff.sums")"
  "$PY" -I -c 'import sys,tarfile,shutil
with tarfile.open(sys.argv[1]) as t:
    for m in t:
        n = m.name.rsplit("/", 1)[-1]
        if m.isfile() and "/bin/" in m.name and n in ("ffmpeg", "ffprobe"):
            with t.extractfile(m) as a, open(sys.argv[2] + "/" + n, "wb") as b: shutil.copyfileobj(a, b)' "$TMP/ff.tar.xz" "$TMP"
  for t in ffmpeg ffprobe; do install_bin "$TMP/$t" "$t"; done
fi
for t in ffmpeg ffprobe; do
  # ffmpeg ndryshon rrallë, prandaj --update nuk e prek.
  if [ ! -x "bin/$t" ]; then
    echo "$t (29 MB)"
    get "https://ffmpeg.martin-riedl.de/redirect/latest/macos/$FF/release/$t.zip" "$TMP/$t.zip"
    unzip -qo "$TMP/$t.zip" "$t" -d "$TMP"; install_bin "$TMP/$t" "$t"
  fi
done
echo "Gati."
