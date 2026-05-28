#!/usr/bin/env bash
set -euo pipefail

# Example: convert an official Allwinner/PhoenixSuite Android firmware tarball
# into an experimental raw SD-card image file.
#
# This does NOT write to a physical disk.

FIRMWARE=${1:-downloads/android-image.tar.gz}
OUTPUT=${2:-build/android-sd.raw}

scripts/build_raw_android_sd_image.py "$FIRMWARE" "$OUTPUT"
