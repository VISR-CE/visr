/*
SHADER_RECORD_UNIT.C

The shader record contract (port/runtime/shader_record.c) built into the game: the shader lists' recorder writes
its lines and the warm-up reads them through the contract's own functions (d3d8_device.c), as the host and the
tools do.
*/
#include "../../runtime/shader_record.c"
