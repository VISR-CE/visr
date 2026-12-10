#!/bin/bash
# run.sh OUT [CORPUS]: the generic shader library's comparison and Mac timing as one job (kind python: it needs
# Xcode's metal and clang and a GPU, not the heavy line). Run from the repo's root:
#   run-job.sh --kind python --fetch generic-compare-out=LOCAL LABEL WORKTREE tools/generic_compare/run.sh generic-compare-out
# CORPUS is a dump folder (debug.gpu_dump_shaders) whose pixel keys join the lists' and whose vertex programs are
# timed; without one, the lists' keys alone are checked and no vertex program is timed.
#
# Checks that a game shader made by specializing the prebuilt generic function draws exactly what the per-state
# translated source draws, and times making one each way, cold. Run it after changing generic_fragment.metal,
# generic_constants.h or the translator. Timing: label every number with this host's chip.
set -eu
out=$1
corpus=${2:-}
repo=$(pwd)
here=tools/generic_compare
mkdir -p "$out"
"$here/build.sh" "$repo" "$out/build"
corpus_arguments=()
[ -n "$corpus" ] && [ -d "$corpus" ] && corpus_arguments=(--corpus "$corpus")
python3 "$here/cases.py" "$repo" "$out/cases.txt" ${corpus_arguments[@]+"${corpus_arguments[@]}"}
tool="$out/build/generic_compare"
sysctl -n machdep.cpu.brand_string | tee "$out/chip.txt"
uptime | tee -a "$out/chip.txt"
# every mode the app uses (relaxed on newer GPUs, fast on the A8, safe as an override) meets report.py's `verdict`:
# fixture keys draw bit for bit what their source draws, other keys change at most one 8-bit level on at most 1% of pixels
for mode in safe relaxed fast; do
	"$tool" check --library "$out/build/generic-$mode.metallib" --cases "$out/cases.txt" --math "$mode" \
		--out "$out/check-$mode.json" 2> "$out/check-$mode.log" || echo "check $mode: exit $?"
	tail -3 "$out/check-$mode.log"
done
if [ "${GENERIC_COMPARE_TIME:-1}" = 1 ]; then
	programs=()
	if [ -n "$corpus" ] && [ -d "$corpus" ]; then
		python3 "$here/programs.py" "$corpus" "$out/programs.txt"
		programs=(--programs "$out/programs.txt")
	fi
	salt=$(( ( $(date +%s) % 900000 ) + 1 ))
	# the app's pixel math mode on this GPU family (relaxed on a Mac), twice cold, then the first salt again (the
	# system's cache warm)
	"$tool" time --library "$out/build/generic-relaxed-salted.metallib" --cases "$out/cases.txt" --math relaxed \
		--salt "$salt" --sets list:a10,list:bloodgulch ${programs[@]+"${programs[@]}"} --out "$out/time-cold-1.json" > /dev/null
	"$tool" time --library "$out/build/generic-relaxed-salted.metallib" --cases "$out/cases.txt" --math relaxed \
		--salt "$(( salt + 5000000 ))" --sets list:a10,list:bloodgulch ${programs[@]+"${programs[@]}"} --out "$out/time-cold-2.json" > /dev/null
	"$tool" time --library "$out/build/generic-relaxed-salted.metallib" --cases "$out/cases.txt" --math relaxed \
		--salt "$salt" --sets list:a10,list:bloodgulch ${programs[@]+"${programs[@]}"} --out "$out/time-warm.json" > /dev/null
	uptime | tee -a "$out/chip.txt"
fi
python3 "$here/report.py" "$out" > "$out/report.md"
cat "$out/report.md"
python3 "$here/report.py" --verdict "$out"
