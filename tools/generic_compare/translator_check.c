/* translator_check.c: built with the translators (translator_shim.sh) against the real xgpu.h, so that compare.m,
which restates two of its structs, can refuse to run when they have changed */
#include "xgpu.h"

const unsigned long translator_dialect_size = sizeof(struct nv2a_dialect);
const unsigned long translator_key_size = sizeof(struct nv2a_pixel_shader_key);
