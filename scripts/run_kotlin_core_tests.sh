#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
OUT="$(mktemp --suffix=.jar)"
trap 'rm -f "$OUT"' EXIT

kotlinc \
  "$ROOT/apps/android/urban-capture/app/src/main/java/org/urbanzaragoza/capture/keyframes/KeyframeSelector.kt" \
  "$ROOT/apps/android/urban-capture/app/src/main/java/org/urbanzaragoza/capture/capture/CaptureSessionController.kt" \
  "$ROOT/apps/android/urban-capture/app/src/main/java/org/urbanzaragoza/capture/time/CameraTimestampPolicy.kt" \
  "$ROOT/apps/android/urban-capture/app/src/main/java/org/urbanzaragoza/capture/sensors/SensorSamplingPolicy.kt" \
  "$ROOT/tests/kotlin/KotlinCoreTests.kt" \
  -include-runtime -d "$OUT"
java -jar "$OUT"
