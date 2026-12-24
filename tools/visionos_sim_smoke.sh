#!/bin/bash
# visionOS simulator smoke with the game thread on and off, the host built with Thread Sanitizer.
#
#   tools/visionos_sim_smoke.sh OUT      (from the repository root)
#
# Builds tools/ios_build.py --visionos --simulator --thread-sanitizer, then runs the game for SECONDS (default 60) in the first Apple Vision
# Pro simulator twice, debug.visionos_game_thread true and false, on map a10 with debug.test_theater_reopen (leaves and re-enters the space) and HALO_ABORT_ON_FRAME_HOP=1. OUT/<mode>/ gets mac_run.py's results.
# Exit status 0 when both runs finished, the thread-on run has no "WARNING: ThreadSanitizer" report and the
# thread started only in the on run (the thread-off run's reports are counted in summary.txt, not a failure); the number of
# reports and of "game thread: the game loop runs" log lines is in OUT/summary.txt. Never a measurement.
set -u
out=${1:?usage: visionos_sim_smoke.sh OUT}
# a job argument is not shell-expanded: a leading $HOME or ~ is expanded here, and any other $ is refused
case "$out" in
    '$HOME'/*) out="$HOME/${out#\$HOME/}" ;;
    '~'/*) out="$HOME/${out#\~/}" ;;
    *'$'*) echo "visionos_sim_smoke: OUT contains an unexpanded variable: $out" >&2; exit 2 ;;
esac
seconds=${SECONDS_RUN:-60}
maps=${MAPS:-${HALO_REMOTE_ROOT:+$HALO_REMOTE_ROOT/data/Documents/maps}}
[ -n "$maps" ] || maps="$HOME/Library/Application Support/org.steverice.haloce.mac/runner-data/maps"  # override with MAPS
sim=${SIM:-$(xcrun simctl list devices available | sed -n -E 's/^ +Apple Vision Pro.*\(([0-9A-F-]{36})\).*/\1/p' | head -n 1)}
[ -n "$sim" ] || { echo "visionos_sim_smoke: no Apple Vision Pro simulator (set SIM)" >&2; exit 2; }
mkdir -p "$out"
app=build/visionos/app-simulator/Release-xrsimulator/VISR.app
rm -r -f "$app"
if true; then
    python3 tools/ios_build.py --visionos --simulator --thread-sanitizer > "$out/build.log" 2>&1 || { tail -n 20 "$out/build.log"; echo "build failed" >&2; exit 2; }
fi
# an in-frame blocking hop aborts the game (the simulator launch passes SIMCTL_CHILD_ variables on)
export SIMCTL_CHILD_HALO_ABORT_ON_FRAME_HOP=1
worst=0
: > "$out/summary.txt"
for mode in true false; do
    dir=$out/game-thread-$mode
    rm -r -f "$dir"; mkdir -p "$dir"
    python3 tools/mac_run.py run --simulator "$sim" --app "$app" --maps "$maps" --out "$dir" --exit-after "$seconds" \
        --set "debug.visionos_game_thread=$mode" --set debug.test_theater_reopen=true --init 'map_name a10' > "$dir/mac_run.out" 2>&1
    rc=$?
    reports=$(cat "$dir"/* 2>/dev/null | grep --count "WARNING: ThreadSanitizer")
    lines=$(cat "$dir"/* 2>/dev/null | grep --count "game thread: the game loop runs on its own thread")
    echo "game_thread=$mode exit=$rc tsan_reports=$reports game_thread_lines=$lines" | tee -a "$out/summary.txt"
    [ "$rc" -ne 0 ] && worst=1
    # reports in the game_thread=false path are today's shipping races (the gamepad bridge, host_tv.m): counted, not a failure
    [ "$mode" = true ] && [ "$reports" -ne 0 ] && worst=1
    # the thread must run in the true mode and not in the false mode
    if [ "$mode" = true ] && [ "$lines" -eq 0 ]; then echo "game_thread=true: the game thread never started" | tee -a "$out/summary.txt"; worst=1; fi
    if [ "$mode" = false ] && [ "$lines" -ne 0 ]; then echo "game_thread=false: the game thread started" | tee -a "$out/summary.txt"; worst=1; fi
done
exit $worst
