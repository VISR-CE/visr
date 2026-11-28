#!/usr/bin/env python3
"""Exercise the production ASTC encoder against Arm's decoder."""
import os
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from probekit import cc

ROOT = Path(__file__).resolve().parents[1]
BUILD = ROOT / 'build/ios/probe/astc-encode'


def main():
    BUILD.mkdir(parents=True, exist_ok=True)
    apple = os.uname().sysname == 'Darwin'
    options = ['-O2', '-g']
    cc.build(['port/linux/src/astc_rewrite.c'], output=BUILD / 'rewrite.o', apple=apple, product="object", sanitize=True,
             options=options, includes=['port/linux/src'])
    cc.build(['port/ios/tests/astc_alpha_probe.cpp'], output=BUILD / 'alpha-probe', apple=apple, cxx=True, std='c++14',
             sanitize=True, options=options, includes=['port/linux/src'])
    subprocess.run([str(BUILD / 'alpha-probe')], cwd=ROOT, check=True)
    cc.build(['port/ios/tests/astc_material_probe.c'], output=BUILD / 'material-probe', apple=apple, sanitize=True,
             extra_warnings=True, options=options, port_stubs=True)
    subprocess.run([str(BUILD / 'material-probe')], cwd=ROOT, check=True)
    source = (ROOT / 'port/linux/src/xbox_textures.c').read_text()
    functions = []
    for name in ('expand5', 'expand6', 'expand4', 'argb', 'color565', 'mix', 'dxt_color_block', 'dxt_decode_level'):
        match = re.search(r'^static [^;{]*\b' + name + r'\(', source, re.MULTILINE)
        start = match.start()
        end = source.index('{', start) + 1
        depth = 1
        while depth:
            depth += (source[end] == '{') - (source[end] == '}')
            end += 1
        functions.append(source[start:end])
    reference = '#include <stdint.h>\n#define TRUE 1\n#define FALSE 0\ntypedef int BOOL;\n'
    reference += 'enum { _texel_dxt1, _texel_dxt3, _texel_dxt5 };\n' + '\n'.join(functions)
    reference += '\nvoid dxt_reference(int f,const uint8_t *b,unsigned long *p) { dxt_decode_level(f,b,4,4,1,p); }\n'
    (BUILD / 'reference.c').write_text(reference)
    cc.build([BUILD / 'reference.c'], output=BUILD / 'reference.o', apple=apple, product="object", sanitize=True,
             options=options)
    vendor = ROOT / 'port/third_party/astcenc'
    define = ['ASTCENC_BLOCK_MAX_TEXELS=16']
    includes = ['port/linux/src', vendor]
    vendored = []
    for source in sorted(vendor.glob('*.cpp')):
        # the vendored encoder is not warning-clean: -w for it alone
        vendored.append(BUILD / (source.stem + '.o'))
        cc.build([source], output=vendored[-1], apple=apple, product='object', cxx=True, std='c++14', sanitize=True,
                 quiet=True, options=options, defines=define, includes=includes)
    cc.build(['port/ios/tests/astc_encode_probe.cpp', 'port/linux/src/astc_encode.cpp', *vendored,
              BUILD / 'rewrite.o', BUILD / 'reference.o'],
             output=BUILD / 'probe', apple=apple, cxx=True, std='c++14', sanitize=True, options=options,
             defines=define, includes=includes)
    subprocess.run([str(BUILD / 'probe')], cwd=ROOT, check=True)


if __name__ == '__main__':
    main()
