#!/usr/bin/env bash
set -euo pipefail

# Analyze an Orange Pi / Allwinner PhoenixSuite/PhoenixCard Android image.
# Usage:
#   scripts/analyze_allwinner_android_image.sh /path/to/Orangepi_zero2w_android12_tv_v1.0.tar.gz
#   scripts/analyze_allwinner_android_image.sh /path/to/image.img

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
INPUT="${1:?usage: $0 <android .img or .tar.gz>}"
OUT="$ROOT/analysis/image-$(date +%Y%m%d-%H%M%S)"
mkdir -p "$OUT"

echo "[+] Output: $OUT"
echo "[+] Input: $INPUT" | tee "$OUT/summary.txt"
file "$INPUT" | tee -a "$OUT/summary.txt"
shasum -a 256 "$INPUT" | tee "$OUT/sha256.txt"

IMG="$INPUT"
if [[ "$INPUT" == *.tar.gz || "$INPUT" == *.tgz ]]; then
  echo "[+] Listing tarball" | tee -a "$OUT/summary.txt"
  tar -tzf "$INPUT" | tee "$OUT/tar-list.txt"
  mkdir -p "$OUT/extracted-tar"
  tar -xzf "$INPUT" -C "$OUT/extracted-tar"
  IMG="$(find "$OUT/extracted-tar" -type f \( -name '*.img' -o -name '*.IMG' \) | head -1)"
  if [[ -z "$IMG" ]]; then
    echo "[!] No .img found in tarball" | tee -a "$OUT/summary.txt"
    exit 2
  fi
fi

echo "[+] Firmware IMG: $IMG" | tee -a "$OUT/summary.txt"
file "$IMG" | tee -a "$OUT/summary.txt"
shasum -a 256 "$IMG" | tee "$OUT/img.sha256.txt"

# quick magic scan
python3 - "$IMG" "$OUT" <<'PY'
from pathlib import Path
import sys, mmap
img=Path(sys.argv[1]); out=Path(sys.argv[2])
needles=[b'eGON', b'AWUC', b'IMAGEWTY', b'sys_config.fex', b'sys_partition.fex', b'boot0_sdcard.fex', b'u-boot.fex', b'GPT PART', b'ANDROID!']
with img.open('rb') as f:
    data=f.read(min(img.stat().st_size, 256*1024*1024))
lines=[]
for n in needles:
    offs=[]; start=0
    while True:
        i=data.find(n,start)
        if i<0: break
        offs.append(i); start=i+1
        if len(offs)>=20: break
    lines.append(f'{n.decode(errors="ignore")}: ' + ', '.join(f'0x{x:x}' for x in offs[:20]) if offs else f'{n.decode(errors="ignore")}: not found in first 256MiB')
(out/'magic-scan.txt').write_text('\n'.join(lines)+'\n')
print((out/'magic-scan.txt').read_text())
PY

# Allwinner/PhoenixSuite parser
if [[ -x "$ROOT/tools/sunxi-fw/sunxi-fw" ]]; then
  echo "[+] sunxi-fw info" | tee -a "$OUT/summary.txt"
  "$ROOT/tools/sunxi-fw/sunxi-fw" info -v "$IMG" | tee "$OUT/sunxi-fw-info.txt" || true
  "$ROOT/tools/sunxi-fw/sunxi-fw" info -v -a "$IMG" | tee "$OUT/sunxi-fw-info-scan-all.txt" || true
else
  echo "[!] tools/sunxi-fw/sunxi-fw missing; build it first" | tee -a "$OUT/summary.txt"
fi

if [[ -x "$ROOT/tools/sunxi-tools/phoenix_info" ]]; then
  echo "[+] phoenix_info" | tee -a "$OUT/summary.txt"
  "$ROOT/tools/sunxi-tools/phoenix_info" "$IMG" | tee "$OUT/phoenix_info.txt" || true
fi

# If the image is already a disk image, inspect partitions.
if command -v fdisk >/dev/null 2>&1; then
  fdisk "$IMG" > "$OUT/fdisk.txt" 2>&1 || true
fi

echo "[+] Done. See $OUT" | tee -a "$OUT/summary.txt"
