#!/bin/bash
# build.sh REPO OUT: build generic_compare and the generic shader library's Mac slices into OUT.
#   OUT/generic_compare            the tool (compare.m with the translators, translator_shim.sh)
#   OUT/generic-MODE.metallib      generic_fragment.metal compiled with the math mode (safe, relaxed, fast), as the
#                                  app compiles it, and this folder's generic_vertex.metal, always safe with invariance
#   OUT/generic-MODE-salted.metallib  the same with GENERIC_SALT, for the timing runs
set -eu
repo=$1
out=$2
here=$(cd "$(dirname "$0")" && pwd)
mkdir -p "$out"
"$here/translator_shim.sh" "$repo" "$out"
shaders="$repo/port/ios/shaders"
for salted in "" "-salted"; do
	define=()
	[ -n "$salted" ] && define=(-DGENERIC_SALT)
	xcrun --sdk macosx metal -std=metal3.0 -fpreserve-invariance -fmetal-math-mode=safe ${define[@]+"${define[@]}"} \
		-I "$repo/port/linux/src" -c "$here/generic_vertex.metal" -o "$out/generic_vertex$salted.air"
	for mode in safe relaxed fast; do
		xcrun --sdk macosx metal -std=metal3.0 -fpreserve-invariance "-fmetal-math-mode=$mode" ${define[@]+"${define[@]}"} \
			-I "$repo/port/linux/src" -c "$shaders/generic_fragment.metal" -o "$out/generic_fragment-$mode$salted.air"
		xcrun --sdk macosx metallib "$out/generic_fragment-$mode$salted.air" "$out/generic_vertex$salted.air" \
			-o "$out/generic-$mode$salted.metallib"
	done
done
xcrun clang -O2 -fobjc-arc -Wall -I "$repo/port/ios/host" -I "$repo/port/linux/src" -I "$here" "$here/compare.m" \
	"$out/libtranslator.a" -framework Foundation -framework Metal -framework QuartzCore -o "$out/generic_compare"
ls -l "$out"/*.metallib "$out/generic_compare"
