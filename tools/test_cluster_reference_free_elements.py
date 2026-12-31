"""debug.reference_free_elements: a cluster reference's free element is found by its bit, 32 at a time.

`datum_new` looks at one element after another from the first that may be free. The cluster partitions keep a bit for
each free element of their two reference arrays and move that start to the element `datum_new` would stop at. The
probe runs the real `data.c` and `cluster_partitions.c` on two partitions given the same random objects, one with the
bits and one without them (which leaves `datum_new` to look, as before), and compares every byte of both after each
step: arrays full and nearly empty, saved states loaded, partitions made valid again and copied.
"""
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from probekit import cc  # noqa: E402
from probe_timeouts import PROBE_RUN_SECONDS  # noqa: E402
from probekit import source as probe_source  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
DATA_C = ROOT / "source/memory/data.c"
DATA_H = ROOT / "source/memory/data.h"
REFERENCES_H = ROOT / "source/objects/reference_lists.h"
PARTITIONS_C = ROOT / "source/structures/cluster_partitions.c"
PARTITIONS_H = ROOT / "source/structures/cluster_partitions.h"

COMMON = r"""
#include <limits.h>
#include <stdarg.h>
#include <stddef.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

/* the game's long is 32 bits */
#define long int
#define __inline static inline
typedef unsigned char boolean;
typedef unsigned char byte;
typedef unsigned short word;
typedef struct { float x, y, z; } real_point3d;
struct location { long leaf_index; short cluster_index; };
#define TRUE 1
#define FALSE 0
#define NONE (-1)
#define SHORT_BITS 16
#undef UNSIGNED_SHORT_MAX
#define UNSIGNED_SHORT_MAX 65535
#define TAG_STRING_LENGTH 31
#define NUMBEROF(array) (sizeof(array) / sizeof((array)[0]))
#define MAX(a, b) ((a) > (b) ? (a) : (b))
#define MIN(a, b) ((a) < (b) ? (a) : (b))
#define PIN(n, low, high) ((n) < (low) ? (low) : (n) > (high) ? (high) : (n))
#define UNUSED_PARAMETER(parameter) (void)(parameter)
#define csmemset memset
#define csmemcpy memcpy
#define csmemmove memmove
#define csstrncpy strncpy
#define csprintf sprintf
static char temporary[1024];
/* a halt ends the probe */
static void check(int ok, char const *what, int line)
{ if (!ok) { printf("HALT %d: %s\n", line, what); exit(3); } }
#define match_assert(file, line, condition) check(!!(condition), #condition, line)
#define match_vassert(file, line, condition, message) check(!!(condition), #condition, line)
#define match_warn(file, line, condition) (void)0
#define match_vwarn(file, line, condition, message) (void)0
#define match_malloc(file, line, size) calloc(1, size)
#define match_free(file, line, pointer) free(pointer)
#define debug_malloc(size, clear, file, line) malloc(size)
#define EXPECT(condition) do { if (!(condition)) \
	{ printf("FAIL %d, step %d: %s\n", __LINE__, step, #condition); exit(1); } } while (0)
enum { _error_immediate, _error_silent, MAXIMUM_CLUSTERS_PER_STRUCTURE = 512 };
#define error(priority, ...) (void)0
void platform_log(const char *format, ...);
static struct { struct { long count; } clusters; } structure;
#define global_structure_bsp_get() (&structure)
static void *game_state_malloc(char const *name, char const *type, long size)
{ (void)name; (void)type; return calloc(1, size); }
static short structure_clusters_in_sphere(short cluster_index, real_point3d const *center, float radius,
	short maximum_count, short *cluster_indices)
{ (void)cluster_index; (void)center; (void)radius; (void)maximum_count; (void)cluster_indices; return 0; }
static int setting = 1;
/* fake: the setting under test */
int config_boolean(const char *name) { check(!strcmp(name, "debug.reference_free_elements"), name, 0); return setting; }
struct data_array;
struct data_array *game_state_data_new(const char *name, short maximum_count, short size);
static unsigned seed = 1;
static unsigned roll(void) { seed = seed * 1103515245u + 12345u; return (seed >> 16) & 0x7fff; }
static int step;
"""

PROBE = r"""
enum { CAPACITY = HALO_PORT_MAXIMUM_CLUSTER_REFERENCES, OBJECTS = OBJECT_COUNT, CLUSTERS = 24 };

struct data_array *game_state_data_new(const char *name, short maximum_count, short size)
{
	struct data_array *data = calloc(1, data_allocation_size(maximum_count, size));

	data_initialize(data, name, maximum_count, size);
	return data;
}

/* the game's state: what a save holds, and what every machine must agree on */
struct state
{
	struct data_array arrays[2];
	struct data_reference elements[2][CAPACITY];
	long first[MAXIMUM_CLUSTERS_PER_STRUCTURE];
	long objects[OBJECTS];
};

/* [0] with the bits, [1] without */
static struct cluster_partition partitions[2], copies[2];
static long objects[2][OBJECTS];
static struct state states[2], saved;

static void state_get(struct state *state, struct cluster_partition const *partition, long const *references)
{
	memset(state, 0, sizeof(*state));
	state->arrays[0] = *partition->data_reference_data;
	state->arrays[1] = *partition->cluster_reference_data;
	memcpy(state->elements[0], partition->data_reference_data->data, sizeof(state->elements[0]));
	memcpy(state->elements[1], partition->cluster_reference_data->data, sizeof(state->elements[1]));
	memcpy(state->first, partition->cluster_first_data_references, sizeof(state->first));
	if (references) memcpy(state->objects, references, sizeof(state->objects));
	state->arrays[0].data = state->arrays[1].data = NULL; /* (where they are differs) */
}

static void state_put(struct state const *state, struct cluster_partition *partition, long *references)
{
	void *data[2] = { partition->data_reference_data->data, partition->cluster_reference_data->data };

	*partition->data_reference_data = state->arrays[0];
	*partition->cluster_reference_data = state->arrays[1];
	partition->data_reference_data->data = data[0];
	partition->cluster_reference_data->data = data[1];
	memcpy(data[0], state->elements[0], sizeof(state->elements[0]));
	memcpy(data[1], state->elements[1], sizeof(state->elements[1]));
	memcpy(partition->cluster_first_data_references, state->first, sizeof(state->first));
	memcpy(references, state->objects, sizeof(state->objects));
}

static void compare(struct cluster_partition const *pair, long (*references)[OBJECTS])
{
	state_get(&states[0], &pair[0], references ? references[0] : NULL);
	state_get(&states[1], &pair[1], references ? references[1] : NULL);
	EXPECT(!memcmp(&states[0], &states[1], sizeof(states[0])));
	EXPECT(!pair[1].port_data_free_elements.valid && !pair[1].port_cluster_free_elements.valid);
	if (!setting)
		EXPECT(!pair[0].port_data_free_elements.valid && !pair[0].port_cluster_free_elements.valid);
}

int main(int argc, char **argv)
{
	short clusters[CLUSTERS];
	int which, index, target = OBJECTS, full = 0, reused = 0, loads = 0, by_bits = 0;

	seed = (unsigned)atoi(argv[1]);
	setting = atoi(argv[2]);
	(void)argc;
	structure.clusters.count = CLUSTERS;
	for (which = 0; which < 2; which++)
	{
		cluster_partition_new(&partitions[which], "probe");
		cluster_partition_new(&copies[which], "copy");
	}
	partitions[1].port_data_free_elements.bits = partitions[1].port_cluster_free_elements.bits = NULL;
	copies[1].port_data_free_elements.bits = copies[1].port_cluster_free_elements.bits = NULL;
	for (which = 0; which < 2; which++)
	{
		cluster_partition_make_valid(&partitions[which]);
		cluster_partition_make_valid(&copies[which]);
	}
	memset(objects, NONE, sizeof(objects));
	state_get(&saved, &partitions[0], objects[0]);

	for (step = 0; step < STEPS; step++)
	{
		int const action = roll() % 1000;

		if (action == 0)
		{
			for (which = 0; which < 2; which++) cluster_partition_make_valid(&partitions[which]);
			memset(objects, NONE, sizeof(objects));
		}
		else if (action < 4)
			state_get(&saved, &partitions[0], objects[0]);
		else if (action < 8)
		{
			/* (as a load does: the partitions forget, then the image is put in place) */
			cluster_partitions_port_forget();
			for (which = 0; which < 2; which++) state_put(&saved, &partitions[which], objects[which]);
			loads++;
		}
		else if (action < 12)
		{
			for (which = 0; which < 2; which++)
			{
				cluster_partition_make_valid(&copies[which]);
				cluster_partition_copy(&copies[which], &partitions[which]);
			}
			compare(copies, NULL);
		}
		else if (action < 20)
			target = roll() % (OBJECTS + 1); /* how many of the objects are in the world */
		else
		{
			/* an object moves: it leaves its clusters and joins others */
			int const object = roll() % OBJECTS;
			short const count = object < target ? (short)(roll() % (roll() % 8 ? 5 : CLUSTERS + 1)) : 0;
			int const before = partitions[0].data_reference_data->first_free_absolute_index;

			for (index = 0; index < count; index++) clusters[index] = (short)(roll() % CLUSTERS);
			for (which = 0; which < 2; which++)
			{
				cluster_partition_disconnect(&partitions[which], object, &objects[which][object]);
				cluster_partition_port_reconnect_clusters(&partitions[which], object, &objects[which][object],
					clusters, count);
			}
			full += partitions[0].data_reference_data->actual_count == CAPACITY;
			reused += count && before < partitions[0].data_reference_data->count;
			by_bits += partitions[0].port_data_free_elements.valid;
		}
		compare(partitions, objects);
		for (index = 0; index < CAPACITY; index++)
		{
			/* (where each reference is, for those there are) */
			if (states[0].elements[0][index].identifier)
				EXPECT(partitions[0].port_previous_references[index] == partitions[1].port_previous_references[index]);
			if (states[0].elements[1][index].identifier)
				EXPECT(partitions[0].port_cluster_data_references[index] ==
					partitions[1].port_cluster_data_references[index]);
		}
	}
	EXPECT(reused > 100 && loads > 3);
	EXPECT(full > 0 || CAPACITY > 1000);
	EXPECT(setting ? by_bits > STEPS / 2 : by_bits == 0);
	printf("ok\n");
	return 0;
}
"""


def without_includes(path):
    text = probe_source.text(path, errors="surrogateescape")
    return re.sub(r'^#(include "[^"\n]*"|pragma once)', "", text, flags=re.M)


def program_text(capacity, objects, steps, partitions=None):
    macros = "\n".join(probe_source.macro(ROOT / "source/cseries/cseries.h", name) for name in (
        "DATUM_INDEX_NEW", "DATUM_INDEX_TO_ABSOLUTE_INDEX", "DATUM_INDEX_TO_IDENTIFIER"))
    # (the size of an iterator is that of a machine with 32-bit pointers)
    header = without_includes(DATA_H).replace("== 0x10", "> 0")
    return "\n".join((
        f"#define HALO_PORT_MAXIMUM_CLUSTER_REFERENCES {capacity}",
        f"#define OBJECT_COUNT {objects}",
        f"#define STEPS {steps}",
        COMMON, macros, header, without_includes(DATA_C), without_includes(REFERENCES_H),
        without_includes(PARTITIONS_H), partitions or without_includes(PARTITIONS_C), PROBE))


@unittest.skipUnless(cc.available(), "needs a C compiler")
class ClusterReferenceFreeElementsTests(unittest.TestCase):
    def run_probe(self, text, seeds=(1,), setting=1):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "probe.c"
            program = Path(directory) / "probe"
            source.write_text(text, encoding="utf-8", errors="surrogateescape")
            cc.build([source], output=program, port_stubs=True, relaxed=[
                "unused-function", "unused-variable", "pointer-to-int-cast", "void-pointer-to-int-cast"])
            for seed in seeds:
                result = subprocess.run([str(program), str(seed), str(setting)], capture_output=True, text=True,
                                        check=False, timeout=PROBE_RUN_SECONDS)
                if result.returncode or "ok" not in result.stdout:
                    return f"seed {seed}: exit {result.returncode}: {result.stdout}{result.stderr}"
        return ""

    def test_the_same_references_as_looking_at_each_element(self):
        # (capacities that are and are not whole words of bits, and one that the objects never fill)
        for capacity, objects, steps in ((32, 12, 20000), (77, 24, 20000), (200, 60, 20000), (1100, 200, 6000)):
            with self.subTest(capacity=capacity):
                self.assertEqual(self.run_probe(program_text(capacity, objects, steps), seeds=(1, 2, 3)), "")

    def test_the_setting_off_keeps_no_bits(self):
        self.assertEqual(self.run_probe(program_text(77, 24, 5000), setting=0), "")

    def test_a_freed_element_not_noted_is_caught(self):
        text = without_includes(PARTITIONS_C)
        wrong = probe_source.mutated(
            text, "free_elements->bits[absolute_index >> 5] |= 1UL << (absolute_index & 31);", "(void)absolute_index;")
        self.assertIn("FAIL", self.run_probe(program_text(77, 24, 20000, wrong)))

    def test_bits_kept_over_a_load_are_caught(self):
        text = without_includes(PARTITIONS_C)
        forget = probe_source.function_in(text, "cluster_partition_port_forget", "cluster_partitions.c")
        kept = re.sub(r"[^\n]*free_elements\.valid = FALSE;", "", forget)
        self.assertNotEqual(kept, forget)
        wrong = probe_source.mutated(text, forget, kept)
        self.assertIn("FAIL", self.run_probe(program_text(77, 24, 20000, wrong)))


if __name__ == "__main__":
    unittest.main()
