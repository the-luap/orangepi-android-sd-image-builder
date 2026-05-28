#!/usr/bin/env bash
set -euo pipefail

FIRMWARE=${1:?usage: examples/inspect-image.sh <firmware .img or .tar.gz>}
scripts/analyze_allwinner_android_image.sh "$FIRMWARE"
