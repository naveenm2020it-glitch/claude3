#!/usr/bin/env bash
# Compiles the existing project's NSE data code (unchanged) with the validation
# harness and runs it. Read-only with respect to the project.
#
# Usage: ./run_validation.sh /path/to/claude-main
# Needs: JDK 17+ and kotlinc 2.0.x on PATH (https://github.com/JetBrains/kotlin/releases)
set -euo pipefail

PROJECT="${1:?Give the path to the existing project folder (the one containing app/)}"
SRC="$PROJECT/app/src/main/java/com/nifty/sellerfootprint"
HERE="$(cd "$(dirname "$0")" && pwd)"
WORK="$(mktemp -d)"

for f in model/DomainModels.kt data/NseReportParsers.kt data/TempStorageManager.kt data/TradingCalendarEngine.kt; do
  [ -f "$SRC/$f" ] || { echo "Missing $SRC/$f"; exit 1; }
done

kotlinc \
  "$SRC/model/DomainModels.kt" \
  "$SRC/data/NseReportParsers.kt" \
  "$SRC/data/TempStorageManager.kt" \
  "$SRC/data/TradingCalendarEngine.kt" \
  "$HERE/Validation.kt" \
  -include-runtime -d "$WORK/validation.jar"

java -jar "$WORK/validation.jar" | tee "$HERE/results/run.log"
rm -rf "$WORK"
