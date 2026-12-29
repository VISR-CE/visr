"""The OpenGL backend's stream upload reads only the bytes its caller has.

`gpu_gl_stream` keeps every range 16-byte aligned in the stream buffers. The class of bug: the size rounded up for
the buffer's bookkeeping also used as the length of the caller's data, which reads past its end. The probe runs the
real functions for both backends with data allocated at its exact size, under the address sanitizer.
"""

import subprocess
import tempfile
from pathlib import Path

import pytest
from probekit import cc, source as probe_source


BACKEND = "port/linux/src/gpu_gl.c"

PRELUDE = r"""
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

typedef unsigned int GLenum, GLuint, gpu_buffer;
typedef long GLintptr, GLsizeiptr;
enum { GL_ARRAY_BUFFER, GL_ELEMENT_ARRAY_BUFFER, GL_STREAM_DRAW, GL_MAP_WRITE_BIT = 1, GL_MAP_UNSYNCHRONIZED_BIT = 2,
	GL_MAP_INVALIDATE_RANGE_BIT = 4 };
enum { GPU_STREAM_KIND_VERTEX, GPU_STREAM_KIND_INDEX };
#define STREAM_BUFFER_SIZE 256
#define INDEX_BUFFER_SIZE 128

static struct
{
	GLuint stream_buffer, index_buffer;
	unsigned long stream_offset, index_offset;
} streams = { 1, 2, 0, 0 };
static unsigned char stores[2][256];
static long limits[2] = { STREAM_BUFFER_SIZE, INDEX_BUFFER_SIZE };
static int map_fails;

#define CHECK(x) do { if (!(x)) { printf("line %d: %s\n", __LINE__, #x); exit(1); } } while (0)

static void state_array_buffer(GLuint buffer) { CHECK(buffer == 1); }
static void state_element_array_buffer(GLuint buffer) { CHECK(buffer == 2); }
static void glBufferData(GLenum target, GLsizeiptr size, const void *data, GLenum usage)
{
	CHECK(size == limits[target] && !data && usage == GL_STREAM_DRAW);
}
static void write_store(GLenum target, GLintptr offset, GLsizeiptr size, const void *data)
{
	CHECK(offset >= 0 && offset + size <= limits[target]);
	memcpy(stores[target] + offset, data, (size_t)size);
}
#ifdef GPU_GL_ES
static void *halo_glMapBufferRange(GLenum target, GLintptr offset, GLsizeiptr size, unsigned flags)
{
	(void)flags;
	CHECK(offset + size <= limits[target]);
	return map_fails ? NULL : stores[target] + offset;
}
static void halo_glUnmapBuffer(GLenum target) { (void)target; }
#define halo_glBufferSubData write_store
#else
#define glBufferSubData write_store
#endif
"""

TESTS = r"""
static void stream(uint32_t kind, uint32_t size, unsigned long expected)
{
	unsigned char *data = malloc(size);
	gpu_buffer buffer = 0;
	uint32_t offset;

	for (uint32_t i = 0; i < size; i++)
		data[i] = (unsigned char)(size + i);
	offset = gpu_gl_stream(kind, data, size, &buffer);
	CHECK(offset == expected && offset % 16 == 0);
	CHECK(buffer == (kind == GPU_STREAM_KIND_INDEX ? 2u : 1u));
	CHECK(!memcmp(stores[kind == GPU_STREAM_KIND_INDEX] + offset, data, size));
	free(data);
}

int main(void)
{
	for (map_fails = 0; map_fails < 2; map_fails++)
	{
		streams.stream_offset = streams.index_offset = 0;
		stream(GPU_STREAM_KIND_VERTEX, 1, 0);
		stream(GPU_STREAM_KIND_VERTEX, 20, 16);
		stream(GPU_STREAM_KIND_VERTEX, 32, 48);
		stream(GPU_STREAM_KIND_VERTEX, 170, 80);
		stream(GPU_STREAM_KIND_VERTEX, 6, 0);
		stream(GPU_STREAM_KIND_INDEX, 6, 0);
		stream(GPU_STREAM_KIND_INDEX, 98, 16);
		stream(GPU_STREAM_KIND_INDEX, 18, 0);
	}
	return 0;
}
"""


@pytest.mark.parametrize("defines", [["GPU_GL_ES"], []], ids=["opengl-es", "desktop-opengl"])
def test_a_stream_upload_reads_only_its_data(defines):
    names = (["gl_buffer_write"] if defines else []) + ["gpu_gl_stream_reserve", "gpu_gl_stream"]
    text = PRELUDE + "\n".join(probe_source.function(BACKEND, name) for name in names) + TESTS
    with tempfile.TemporaryDirectory(prefix="gl-stream-bounds-") as tmp:
        path, binary = Path(tmp) / "test.c", Path(tmp) / "test"
        path.write_text(text)
        cc.build([path], output=binary, std="c11", sanitize=True, defines=defines)
        result = subprocess.run([str(binary)], capture_output=True, text=True, check=False)
    assert result.returncode == 0, result.stdout + result.stderr
