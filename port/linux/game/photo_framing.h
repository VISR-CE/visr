#ifndef PHOTO_FRAMING_H
#define PHOTO_FRAMING_H

#include <stddef.h>

/* Mirrors game_engine.h without making the framing format depend on the engine. */
#define PHOTO_VARIANT_VEHICLES 6
#define PHOTO_MAX_VEHICLE_COUNT 4
#define PHOTO_MAX_MOVED_VEHICLES 16
struct photo_mp_scene
{
	/* starting_equipment: 1 for generic, 0 for the map's equipment. */
	int teams, weapon_set, vehicle_set, starting_equipment;
	int no_shields, always_invisible, infinite_grenades;
	int vehicle_sets[2], vehicle_counts[2][PHOTO_VARIANT_VEHICLES];
	int loadout, primary_weapon, secondary_weapon, no_map_weapons, vehicle_respawn_time;
};
struct photo_moved_vehicle
{
	char tag[256];
	float position[3], forward[3], up[3];
};

struct photo_shot
{
	float position[3], forward[3], up[3], fov;
	int bsp, settle_ticks, erase_ai;
	/* 1 when a camera tool solved the pose ("source": "solver"), 0 for a pose set by hand; a missing source is hand */
	int solver;
	float focus[2], safe[4];
	char variant[64];
	int has_mp;
	struct photo_mp_scene mp;
	int moved_vehicle_count;
	struct photo_moved_vehicle moved_vehicles[PHOTO_MAX_MOVED_VEHICLES];
};

/* These helpers have no engine dependencies; tests use synthetic camera values. */
/* 83 degrees across: the stock menu pictures' field of view, measured with no roll. Whole
degrees, so the FOV keys step from it exactly. */
#define PHOTO_ENTRY_FOV (83.f * 3.14159265f / 180.f)
float photo_fov_step(float fov, int steps);
void photo_level_up(const float forward[3], float up[3]);
/* The up axis for a camera rolled by roll radians about forward, the way the flying camera
turns it (positive tilts the top of the view to the right), and the roll an up axis carries. */
void photo_roll_up(const float forward[3], float roll, float up[3]);
float photo_roll_from_up(const float forward[3], const float up[3]);
int photo_stock_scenario(const char *name);
int photo_map_key(const char *scenario, int custom, const unsigned char *hash, char *key, size_t size);
int photo_shot_valid(const struct photo_shot *shot);
/* A 32-bit fingerprint of everything a shot frames or sets up (never 0), so a framing edited without a
revision change still reads as changed. Valid shots only. */
unsigned int photo_shot_hash(const struct photo_shot *shot);
int photo_fragment_read(const char *path, const char *key, struct photo_shot *shot, int *revision);
int photo_fragment_write(const char *path, const char *key, const struct photo_shot *shot);
/* Like photo_fragment_write, but a new file starts above base_revision (the bundled framing it replaces). */
int photo_fragment_write_from(const char *path, const char *key, const struct photo_shot *shot, int base_revision);
/* Before a save replaces the framing at path (the active fragment, "<folder>/<key>.json"): keeps the file it
replaces. A hand-set framing is copied to "<key>.hand.json" (an older, different hand copy there first moves to
"<key>.hand.<stamp>.json"); a solver framing is copied to "<key>.<stamp>.json". 1 when nothing was at path or the
copy is written; 0 when path holds a damaged fragment or a copy failed, and the save must not go ahead. */
int photo_fragment_backup(const char *path, const char *key, const char *stamp);
/* Camera tools (G in photo mode, development hosts only): appends a world point to the landmark file at path,
{"schema": 1, "map": key, "landmarks": [{"index": 1, "point": [x, y, z]}, ...]}, which the Bungie camera solver
reads. The file is parsed and rewritten whole through a temporary file. Returns the new landmark's index (1 for a
new file) or one of these, with nothing written: */
enum
{
	PHOTO_LANDMARK_REFUSED = 0, /* a bad key or a non-finite point */
	PHOTO_LANDMARK_FOREIGN = -1, /* the file is not this map's landmark file (any other JSON, a damaged one) */
	PHOTO_LANDMARK_FULL = -2, /* the file already holds PHOTO_MAX_LANDMARKS */
	PHOTO_LANDMARK_UNWRITABLE = -3
};
#define PHOTO_MAX_LANDMARKS 1000
int photo_landmark_append(const char *path, const char *key, const float point[3]);
/* Camera tools (G in photo mode, development hosts only): writes the loaded BSP's placement volume for the Bungie
camera solver, which refuses a solved pose the game would refuse (inside_bsp in photo_mode.c):
{"schema": 1, "map": key, "bsp": n, "bounds": [x0, x1, y0, y1, z0, z1], "planes": [[i, j, k, d], ...],
"nodes": [[plane, back, front], ...]}. planes and nodes are the collision BSP's 3D tree as bsp3d_test_point walks
it: from node 0, a child is chosen by the sign of the point's distance to the node's plane (front when >= 0); a
negative child ends the walk, -1 meaning solid and any other the leaf (index & 0x7fffffff). Floats print with
9 significant digits, so they read back exactly. Written whole through a temporary file. 1 when written. */
int photo_volume_write(const char *path, const char *key, int bsp, const float bounds[6], int plane_count,
	const float *planes, int node_count, const int *nodes);

/* Where a map's saved framing came from. */
enum { PHOTO_FRAMING_NONE, PHOTO_FRAMING_FRAGMENT, PHOTO_FRAMING_BUNDLED, PHOTO_FRAMING_FEED };
/* A map's saved framing: the data folder's fragment wins; a stock map then uses the framings bundled with
the app (bundle_path, schema 2 with one entry per framed map) and never the feed; any other map asks the feed.
A fragment that is present but damaged is passed over (the file is left untouched) and the bundled or feed framing is
used instead. Returns the PHOTO_FRAMING_ source, or PHOTO_FRAMING_NONE when the map has no framing (automatic camera). */
int photo_framing_lookup(const char *fragment_path, const char *bundle_path, const char *key,
	struct photo_shot *shot, int *revision);
/* Whether a framing from source must pass the map's leaf test as well as its bounds: 0 for a hand-placed shot
bundled with the app or published on the feed (curated and looked at by a person; the leaf tree may call an
open-sky camera outside), 1 for everything else (local fragments, solver output, unsaved cameras). */
int photo_framing_leaf_test(int source, const struct photo_shot *shot);
/* The leaf the renderer should start from for a camera at position looking along forward. A camera in a leaf gets
that leaf. A camera in no leaf (an open-sky hand pose) gets the first leaf along its view ray within
PHOTO_VIEW_LEAF_REACH world units, sampled every PHOTO_VIEW_LEAF_STEP; without it the renderer would reuse
whatever leaf an earlier camera, or an earlier map, left behind and draw the wrong clusters (a black picture).
leaf_at returns a leaf index, or a negative value for no leaf. Returns -1 when nothing within reach is in a leaf:
the pose is refused. */
#define PHOTO_VIEW_LEAF_STEP 0.025f
#define PHOTO_VIEW_LEAF_REACH 1.0f
long photo_framing_view_leaf(const float position[3], const float forward[3],
	long (*leaf_at)(const float point[3], void *context), void *context);
/* photo_framing_lookup with a placement check, used where the map is loaded and the check can run: inside (when
not NULL) returns 0 for a shot whose camera is outside the map; leaf_test is photo_framing_leaf_test's answer for
the shot. A damaged local fragment, or one inside refuses, is skipped with a message to photo_framing_report (the
author is told), and the lookup goes on to the bundled framings or the feed; a refused bundled or feed shot gives
PHOTO_FRAMING_NONE. */
int photo_framing_lookup_checked(const char *fragment_path, const char *bundle_path, const char *key,
	struct photo_shot *shot, int *revision, int (*inside)(const struct photo_shot *shot, int leaf_test, void *context),
	void *context);
/* 1 when two shots frame the same picture (same BSP, position, direction, up and field of view, within float
noise): a solver pose the author saved unchanged stays the solver's, a moved one becomes the author's. */
int photo_shot_same_pose(const struct photo_shot *a, const struct photo_shot *b);
/* Supplied by the caller (the game logs it and shows it in photo mode): a framing was skipped, and why. */
void photo_framing_report(const char *message);
/* Framings published on the framings feed for a custom map ("blake2b:<64 hex>" key): 1 with the shot when the
host has a verified feed file newer than the bundled framings that lists the map, otherwise 0. */
int photo_framing_feed_lookup(const char *key, struct photo_shot *shot, int *revision);
int photo_camera_read(const char *path, struct photo_shot *shot);

/* World units per second the keyboard flies the photo camera at speed step 0. */
#define PHOTO_FLY_SPEED 1.5f
/* Key bits as halo_keyboard_actions reports them (port/linux/include/halo_keyboard.h). */
enum { PHOTO_FLY_FORWARD = 1 << 0, PHOTO_FLY_BACKWARD = 1 << 1, PHOTO_FLY_LEFT = 1 << 2,
	PHOTO_FLY_RIGHT = 1 << 3, PHOTO_FLY_UP = 1 << 4, PHOTO_FLY_DOWN = 1 << 5 };
/* The flying camera's position change for one frame of held keys: i forward, j left, k up. */
void photo_fly_step(unsigned long keys, float seconds, int speed_step, float delta[3]);
/* Radians per second Q and E roll the photo camera at speed step 0. */
#define PHOTO_ROLL_SPEED 0.5235988f
/* The roll after one frame: direction -1 (Q, left), 0 or 1 (E, right); kept within plus or minus pi. */
float photo_roll_step(float roll, int direction, float seconds, int speed_step);

#endif
