#!/bin/bash
# Runs test classes of the built app in one launch of it, in the simulator SIMULATOR_UDID names, and keeps what they
# attached (measurements, screenshots): simulator-tests.sh <a name for the launch> <test class>...
# The app's data stays in the simulator, so a second call finds what the first one saved, in a new process. LAUNCHES runs
# them that many times, each in a new process.
set -eo pipefail
launch=$1
shift
results="$RUNNER_TEMP/results"
bundle="$RUNNER_TEMP/$launch.xcresult"
log="$RUNNER_TEMP/$launch.log"
mkdir -p "$results"
only=()
for class in "$@"; do only+=("-only-testing:WaypointTests/$class"); done
if [ -n "${LAUNCHES:-}" ]; then only+=(-test-iterations "$LAUNCHES" -test-repetition-relaunch-enabled YES); fi
status=0
xcodebuild test-without-building \
  -project Waypoint.xcodeproj \
  -scheme Waypoint \
  -destination "id=$SIMULATOR_UDID" \
  -derivedDataPath build \
  -parallel-testing-enabled NO \
  -resultBundlePath "$bundle" \
  "${only[@]}" > "$log" 2>&1 || status=$?
grep -E "^PHONE-BACKEND|Test Case .*(passed|failed)|error:|Executed |crash|Restarting|Fatal|\*\* TEST" "$log" || true
sed -n 's/^PHONE-BACKEND //p' "$log" > "$results/$launch.txt"
{ echo "### $launch"; echo '```'; cat "$results/$launch.txt"; echo '```'; } >> "${GITHUB_STEP_SUMMARY:-/dev/null}"
xcrun xcresulttool export attachments --path "$bundle" --output-path "$results/$launch" > /dev/null || true
python3 -I PhoneBackend/name-attachments.py "$results/$launch"
if [ "$status" -ne 0 ]; then
  xcrun xcresulttool get test-results tests --path "$bundle" | grep -E '"(name|result)"' | grep -B1 -A1 Fail | head -80 || true
  tail -80 "$log"
fi
exit "$status"
