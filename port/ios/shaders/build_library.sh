#!/bin/bash
# build_library.sh SDK TARGET OUT: compile the generic shader library (generic_fragment.metal) for one platform
# slice into OUT/generic-safe.metallib, generic-relaxed.metallib and generic-fast.metallib.
# Compile options belong to a compile, not to a library, so the pixel function is compiled once for each math mode
# the Metal backend uses (gpu_metal.m's pixel_compile_options: relaxed where the GPU has it, fast on an A8, else
# safe). SDK is an xcrun SDK name, TARGET a Metal target triple
# (air64-apple-ios16.0, air64-apple-tvos16.0-simulator, air64-apple-macosx14.0, ...). Reads only files in this
# folder and the uniform table (port/linux/src/gpu_uniforms.h), which lays out the buffer the functions read: the
# library holds nothing from a game.
set -eu
sdk=$1
target=$2
out=$3
here=$(cd "$(dirname "$0")" && pwd)
mkdir -p "$out"
for mode in safe relaxed fast; do
	xcrun --sdk "$sdk" metal -std=metal3.0 -target "$target" -fpreserve-invariance "-fmetal-math-mode=$mode" \
		-I "$here/../../linux/src" -c "$here/generic_fragment.metal" -o "$out/generic_fragment-$mode.air"
	xcrun --sdk "$sdk" metallib "$out/generic_fragment-$mode.air" -o "$out/generic-$mode.metallib"
done
