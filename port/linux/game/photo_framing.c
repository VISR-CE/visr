/* Numeric framing files shared by photo mode and asset-free native probes. */
#include "photo_framing.h"
#include "../../runtime/stock_maps.h"
#include <ctype.h>
#include <limits.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

/* Whole degrees from 12 to 148, so stepping from any loaded value lands on 90. */
float photo_fov_step(float fov, int steps)
{
	float degrees = roundf(fov * 180.f / 3.14159265f) + (float)steps;
	degrees = fminf(148.f, fmaxf(12.f, degrees));
	return degrees * 3.14159265f / 180.f;
}

void photo_level_up(const float forward[3], float up[3])
{
	float horizontal = hypotf(forward[0], forward[1]);
	if (horizontal < 1e-6f)
	{
		/* At a pole, any horizontal up axis is level; choose a stable one. */
		up[0] = 1; up[1] = 0; up[2] = 0;
	}
	else
	{
		float length = hypotf(horizontal, forward[2]);
		up[0] = -forward[0] * forward[2] / (horizontal * length);
		up[1] = -forward[1] * forward[2] / (horizontal * length);
		up[2] = horizontal / length;
	}
}

/* flying_camera_update rotates the level up axis about forward with rotate_vector_about_axis:
up cos(roll) + (forward x up) sin(roll). */
void photo_roll_up(const float forward[3], float roll, float up[3])
{
	float level[3], side[3], c = cosf(roll), s = sinf(roll);
	int i;
	photo_level_up(forward, level);
	side[0] = forward[1] * level[2] - forward[2] * level[1];
	side[1] = forward[2] * level[0] - forward[0] * level[2];
	side[2] = forward[0] * level[1] - forward[1] * level[0];
	for (i = 0; i < 3; i++) up[i] = level[i] * c + side[i] * s;
}

float photo_roll_from_up(const float forward[3], const float up[3])
{
	float level[3], side[3];
	photo_level_up(forward, level);
	side[0] = forward[1] * level[2] - forward[2] * level[1];
	side[1] = forward[2] * level[0] - forward[0] * level[2];
	side[2] = forward[0] * level[1] - forward[1] * level[0];
	return atan2f(up[0] * side[0] + up[1] * side[1] + up[2] * side[2],
		up[0] * level[0] + up[1] * level[1] + up[2] * level[2]);
}

float photo_roll_step(float roll, int direction, float seconds, int speed_step)
{
	const float pi = 3.14159265f;
	if (direction && seconds > 0.f) roll += (float)direction * PHOTO_ROLL_SPEED * powf(2.f, (float)speed_step) * seconds;
	while (roll > pi) roll -= 2.f * pi;
	while (roll < -pi) roll += 2.f * pi;
	return roll;
}

int photo_map_key(const char *scenario, int custom, const unsigned char *hash, char *key, size_t size)
{
	const char *name = scenario, *p;
	size_t n;
	if (!scenario || !size) return 0;
	if (custom)
	{
		if (!hash || size < 73) return 0;
		strcpy(key, "blake2b:");
		for (n = 0; n < 32; n++) sprintf(key + 8 + n * 2, "%02x", hash[n]);
		return 1;
	}
	for (p = scenario; *p; p++) if (*p == '/' || *p == '\\') name = p + 1;
	n = strlen(name);
	if (!n || n + 7 > size) return 0;
	strcpy(key, "stock:");
	for (p = name; *p; p++)
	{
		unsigned char ch = (unsigned char)tolower((unsigned char)*p);
		if (!((ch >= 'a' && ch <= 'z') || (ch >= '0' && ch <= '9') || ch == '_')) return 0;
		key[6 + p - name] = ch;
	}
	key[6 + n] = 0;
	return 1;
}

int photo_stock_scenario(const char *name)
{
	char key[256];
	const struct stock_map *stock;
	if (!photo_map_key(name,0,NULL,key,sizeof(key))) return 0;
	/* (the Xbox disc's levels: its campaign and multiplayer maps) */
	stock = stock_map_named(key+6, strlen(key+6));
	return stock && (stock->flags & (STOCK_MAP_CAMPAIGN | STOCK_MAP_XBOX_MULTIPLAYER)) && !strcmp(key+6, stock->file);
}

static int key_valid(const char *key)
{
	char derived[256];
	size_t i;
	if (!strncmp(key, "stock:", 6))
		return photo_map_key(key + 6, 0, NULL, derived, sizeof(derived)) && !strcmp(key, derived);
	if (strncmp(key, "blake2b:", 8) || strlen(key) != 72) return 0;
	for (i = 8; i < 72; i++) if (!strchr("0123456789abcdefABCDEF", key[i])) return 0;
	return 1;
}

static int vector_valid(const float *v, int n, int bounded)
{
	int i;
	for (i = 0; i < n; i++) if (!__builtin_isfinite(v[i]) || (bounded && (v[i] < 0 || v[i] > 1))) return 0;
	return 1;
}

static int axes_valid(const float *forward, const float *up)
{
	float f = 0, u = 0, dot = 0;
	int i;
	if (!vector_valid(forward,3,0) || !vector_valid(up,3,0)) return 0;
	for (i=0;i<3;i++) { f += forward[i]*forward[i]; u += up[i]*up[i]; dot += forward[i]*up[i]; }
	return fabsf(sqrtf(f)-1) <= 0.001f && fabsf(sqrtf(u)-1) <= 0.001f && fabsf(dot) <= 0.001f;
}
static int between(int n, int low, int high) { return n >= low && n <= high; }
static int printable(const char *s, size_t size)
{
	size_t i;
	for (i=0;i<size;i++) { if (!s[i]) return i > 0; if ((unsigned char)s[i] < 32 || (unsigned char)s[i] > 126) return 0; }
	return 0;
}
static int mp_valid(const struct photo_mp_scene *m)
{
	int side, i;
	if (!between(m->teams,0,1) || !between(m->weapon_set,0,13) || !between(m->vehicle_set,0,255) ||
		!between(m->starting_equipment,0,1) || !between(m->no_shields,0,1) ||
		!between(m->always_invisible,0,1) || !between(m->infinite_grenades,0,1) ||
		!between(m->loadout,0,1) || !between(m->primary_weapon,0,9) || !between(m->secondary_weapon,0,9) ||
		!between(m->no_map_weapons,0,1) || !between(m->vehicle_respawn_time,0,32767)) return 0;
	for (side=0;side<2;side++)
	{
		if (!between(m->vehicle_sets[side],0,255)) return 0;
		for (i=0;i<PHOTO_VARIANT_VEHICLES;i++) if (!between(m->vehicle_counts[side][i],0,PHOTO_MAX_VEHICLE_COUNT)) return 0;
	}
	return 1;
}
int photo_shot_valid(const struct photo_shot *s)
{
	int i;
	if (!between(s->has_mp,0,1) || (s->has_mp && !mp_valid(&s->mp)) ||
		!between(s->moved_vehicle_count,0,PHOTO_MAX_MOVED_VEHICLES)) return 0;
	for (i=0;i<s->moved_vehicle_count;i++)
	{
		const struct photo_moved_vehicle *v = &s->moved_vehicles[i];
		if (!printable(v->tag,sizeof(v->tag)) || !vector_valid(v->position,3,0) || !axes_valid(v->forward,v->up)) return 0;
	}
	if (!vector_valid(s->position, 3, 0) || !vector_valid(s->forward, 3, 0) ||
		!vector_valid(s->up, 3, 0) || !vector_valid(s->focus, 2, 1) || !vector_valid(s->safe, 4, 1)) return 0;
	return axes_valid(s->forward,s->up) &&
		__builtin_isfinite(s->fov) && s->fov >= 0.2f && s->fov <= 2.6f && s->bsp >= 0 &&
		s->settle_ticks >= 0 && s->settle_ticks <= 600 && s->safe[0] < s->safe[2] && s->safe[1] < s->safe[3] &&
		(s->erase_ai == 0 || s->erase_ai == 1) && (s->solver == 0 || s->solver == 1) && memchr(s->variant, 0, sizeof(s->variant));
}

/* A bounded JSON reader. Token subtrees end at next, so object lookup cannot
   accidentally pick a field from another map or shot. Tag paths decode JSON
   escapes to printable ASCII; keys are literal identifiers. */
struct token { const char *start; int length, next; char type; };
struct json { const char *p; struct token t[16384]; int count, depth, bad; };
static void space(struct json *j) { while (isspace((unsigned char)*j->p)) j->p++; }
static int value(struct json *j)
{
	int index = ++j->count;
	struct token *t;
	char close;
	if (index >= 16384 || ++j->depth > 24) { j->bad = 1; return 0; }
	space(j); t = &j->t[index]; t->start = j->p; t->type = *j->p;
	if (*j->p == '{' || *j->p == '[')
	{
		close = *j->p++ == '{' ? '}' : ']'; space(j);
		if (*j->p != close) for (;;)
		{
			if (close == '}')
			{
				space(j); if (*j->p != '"') { j->bad = 1; break; }
				value(j); space(j); if (*j->p++ != ':') { j->bad = 1; break; }
			}
			value(j); space(j);
			if (j->bad || *j->p != ',') break;
			j->p++;
		}
		if (!j->bad && *j->p == close) j->p++; else j->bad = 1;
	}
	else if (*j->p == '"')
	{
		j->p++;
		while (*j->p && *j->p != '"')
		{
			if ((unsigned char)*j->p < 32) { j->bad = 1; break; }
			if (*j->p == '\\')
			{
				int k;
				j->p++;
				if (*j->p == 'u') { for (k=0;k<4;k++) { j->p++; if (!isxdigit((unsigned char)*j->p)) { j->bad=1; break; } } }
				else if (!*j->p || !strchr("\"\\/bfnrt",*j->p)) j->bad=1;
				if (j->bad) break;
			}
			j->p++;
		}
		if (!j->bad && *j->p == '"') j->p++; else j->bad = 1;
	}
	else if (!strncmp(j->p,"true",4)) { j->p += 4; t->type = 't'; }
	else if (!strncmp(j->p,"false",5)) { j->p += 5; t->type = 'f'; }
	else
	{
		const char *begin = j->p;
		char *end;
		if (*j->p == '-') j->p++;
		if (*j->p == '0') j->p++;
		else if (*j->p >= '1' && *j->p <= '9') while (isdigit((unsigned char)*j->p)) j->p++;
		else j->bad = 1;
		if (*j->p == '.') { j->p++; if (!isdigit((unsigned char)*j->p)) j->bad = 1; while (isdigit((unsigned char)*j->p)) j->p++; }
		if (*j->p == 'e' || *j->p == 'E') { j->p++; if (*j->p == '+' || *j->p == '-') j->p++; if (!isdigit((unsigned char)*j->p)) j->bad = 1; while (isdigit((unsigned char)*j->p)) j->p++; }
		if (!__builtin_isfinite(strtod(begin, &end)) || end != j->p) j->bad = 1;
		t->type = 'n';
	}
	t->length = (int)(j->p - t->start); t->next = j->count + 1; j->depth--;
	return index;
}
static int equal(struct json *j, int i, const char *s)
{
	return i && j->t[i].type == '"' && j->t[i].length == (int)strlen(s)+2 && !strncmp(j->t[i].start+1, s, strlen(s));
}
static int field(struct json *j, int object, const char *name)
{
	int i, found = 0;
	if (!object || j->t[object].type != '{') return 0;
	for (i = object+1; i < j->t[object].next; i = j->t[i+1].next)
	{
		if (equal(j, i, name)) { if (found) { j->bad=1; return 0; } found = i+1; }
	}
	return found;
}
static int integer(struct json *j, int i, int *out)
{
	double v;
	if (!i || j->t[i].type != 'n') return 0;
	/* Require JSON integer syntax, including for schema and revision. */
	{ int k; for (k = 0; k < j->t[i].length; k++) if (strchr(".eE", j->t[i].start[k])) return 0; }
	v = strtod(j->t[i].start, NULL);
	if (v < 0 || v > INT_MAX) return 0;
	*out = (int)v; return 1;
}
static int array(struct json *j, int i, float *out, int count)
{
	int k, item = i+1;
	if (!i || j->t[i].type != '[') return 0;
	for (k = 0; k < count; k++, item++)
	{
		if (item >= j->t[i].next || j->t[item].type != 'n') return 0;
		out[k] = (float)strtod(j->t[item].start, NULL);
	}
	return item == j->t[i].next;
}
static int string_read(struct json *j, int i, char *out, size_t size)
{
	int k; size_t n=0;
	if (!i || j->t[i].type != '"') return 0;
	for (k=1;k<j->t[i].length-1;k++)
	{
		unsigned char c = (unsigned char)j->t[i].start[k];
		if (c == '\\')
		{
			c = (unsigned char)j->t[i].start[++k];
			if (c == 'u')
			{
				char hex[5]; unsigned long decoded;
				memcpy(hex,j->t[i].start+k+1,4); hex[4]=0; decoded=strtoul(hex,NULL,16); k+=4;
				if (decoded < 32 || decoded > 126) return 0;
				c=(unsigned char)decoded;
			}
			else if (!strchr("\"\\/",c)) return 0;
		}
		if (c < 32 || c > 126 || n+1 >= size) return 0;
		out[n++]=(char)c;
	}
	out[n]=0; return 1;
}
static int boolean_read(struct json *j, int i, int *out)
{
	if (!i || (j->t[i].type != 't' && j->t[i].type != 'f')) return 0;
	*out = j->t[i].type == 't'; return 1;
}
static int integers(struct json *j, int i, int *out, int count)
{
	int k, item=i+1;
	if (!i || j->t[i].type != '[') return 0;
	for (k=0;k<count;k++,item++) if (item >= j->t[i].next || !integer(j,item,&out[k])) return 0;
	return item == j->t[i].next;
}
static int mp_read(struct json *j, int i, struct photo_mp_scene *m)
{
	int counts=field(j,i,"vehicle_counts"), row, side;
	if (!boolean_read(j,field(j,i,"teams"),&m->teams) ||
		!integer(j,field(j,i,"weapon_set"),&m->weapon_set) || !integer(j,field(j,i,"vehicle_set"),&m->vehicle_set) ||
		!boolean_read(j,field(j,i,"no_shields"),&m->no_shields) ||
		!boolean_read(j,field(j,i,"always_invisible"),&m->always_invisible) ||
		!boolean_read(j,field(j,i,"infinite_grenades"),&m->infinite_grenades) ||
		!integers(j,field(j,i,"vehicle_sets"),m->vehicle_sets,2) ||
		!integer(j,field(j,i,"loadout"),&m->loadout) || !integer(j,field(j,i,"primary_weapon"),&m->primary_weapon) ||
		!integer(j,field(j,i,"secondary_weapon"),&m->secondary_weapon) ||
		!boolean_read(j,field(j,i,"no_map_weapons"),&m->no_map_weapons) ||
		!integer(j,field(j,i,"vehicle_respawn_time"),&m->vehicle_respawn_time) ||
		(!equal(j,field(j,i,"starting_equipment"),"generic") && !equal(j,field(j,i,"starting_equipment"),"map")) ||
		!counts || j->t[counts].type != '[') return 0;
	m->starting_equipment = equal(j,field(j,i,"starting_equipment"),"generic");
	row=counts+1;
	for (side=0;side<2;side++) { if (row >= j->t[counts].next || !integers(j,row,m->vehicle_counts[side],PHOTO_VARIANT_VEHICLES)) return 0; row=j->t[row].next; }
	return row == j->t[counts].next && mp_valid(m);
}
static int shot_read(struct json *j, int i, struct photo_shot *s)
{
	int fov = field(j, i, "fov"), scene = field(j, i, "scene"), variant = field(j, scene, "variant"), ai = field(j, scene, "ai");
	int mp=field(j,scene,"mp"), moved=field(j,scene,"moved_vehicles"), source=field(j,i,"source"), item;
	memset(s,0,sizeof(*s));
	/* a missing source is a hand-set framing (every framing written before the field existed); a source this build
	   does not know reads as solver, so its framing still gets the leaf test */
	s->solver = source && !equal(j,source,"hand");
	if (mp) { s->has_mp=1; if (!mp_read(j,mp,&s->mp)) return 0; }
	if (moved)
	{
		if (j->t[moved].type != '[') return 0;
		for (item=moved+1;item<j->t[moved].next;item=j->t[item].next)
		{
			struct photo_moved_vehicle *v;
			if (s->moved_vehicle_count == PHOTO_MAX_MOVED_VEHICLES) return 0;
			v=&s->moved_vehicles[s->moved_vehicle_count++];
			if (!string_read(j,field(j,item,"tag"),v->tag,sizeof(v->tag)) ||
				!array(j,field(j,item,"position"),v->position,3) || !array(j,field(j,item,"forward"),v->forward,3) ||
				!array(j,field(j,item,"up"),v->up,3)) return 0;
		}
	}
	if (!array(j, field(j,i,"position"), s->position, 3) || !array(j,field(j,i,"forward"),s->forward,3) ||
		!array(j,field(j,i,"up"),s->up,3) || !array(j,field(j,i,"focus"),s->focus,2) || !array(j,field(j,i,"safe"),s->safe,4) ||
		!integer(j,field(j,i,"bsp"),&s->bsp) || !integer(j,field(j,i,"settle_ticks"),&s->settle_ticks) ||
		!fov || j->t[fov].type != 'n' || !variant || j->t[variant].type != '"' || j->t[variant].length > 65 ||
		(!equal(j,ai,"erase") && !equal(j,ai,"keep"))) return 0;
	s->fov = (float)strtod(j->t[fov].start,NULL); s->erase_ai = equal(j,ai,"erase");
	if (!string_read(j,variant,s->variant,sizeof(s->variant))) return 0;
	return !j->bad && photo_shot_valid(s);
}
/* The largest framing or landmark file read. */
#define JSON_FILE_MAX 262144
/* Reads and parses the JSON file (closed here; null for one that did not open) into j (which it allocates, with the
text it points into; free both with json_file_free). 1 for a whole, valid document; 0 for a missing, unreadable, oversized or malformed file. */
static int json_file_read(FILE *file, char **text, struct json **j)
{
	size_t length;
	int ok = 0;
	*text = malloc(JSON_FILE_MAX + 1); *j = calloc(1,sizeof(**j));
	if (!file || !*text || !*j) goto done;
	length = fread(*text,1,JSON_FILE_MAX,file); (*text)[length] = 0;
	if (ferror(file) || !feof(file) || strlen(*text) != length) goto done;
	(*j)->p = *text; value(*j); space(*j);
	ok = !(*j)->bad && !*(*j)->p;
 done:
	if (file) fclose(file);
	return ok;
}
static void json_file_free(char *text, struct json *j) { free(text); free(j); }
static int fragment_read(FILE *file, const char *key, struct photo_shot *shot, int *revision)
{
	char *text;
	struct json *j;
	int ok = 0, schema, map, shots, i, count = 0;
	struct photo_shot next;
	if (!json_file_read(file,&text,&j) || !key_valid(key)) goto done;
	if (!integer(j,field(j,1,"schema"),&schema) || (schema != 1 && schema != 2)) goto done;
	map = field(j,field(j,1,"maps"),key);
	if (!integer(j,field(j,map,"revision"),revision) || *revision < 1) goto done;
	shots = field(j,map,"shots");
	if (!shots || j->t[shots].type != '[') goto done;
	for (i=shots+1; i<j->t[shots].next; i=j->t[i].next)
	{
		if (++count > 8 || !shot_read(j,i,&next)) goto done;
		if (count == 1) *shot = next;
	}
	ok = count > 0;
 done:
	json_file_free(text,j); return ok;
}
int photo_fragment_read(const char *path, const char *key, struct photo_shot *shot, int *revision)
{
	return fragment_read(fopen(path,"r"),key,shot,revision);
}
static void vector_write(FILE *f, const float *v, int count)
{
	int i; fputc('[',f);
	for(i=0;i<count;i++) fprintf(f,"%s%.9g",i ? ", " : "",v[i]);
	fputc(']',f);
}
#ifdef HALO_ILP32
/* port/runtime/guest/runtime/guest_host.h */
int host_map_framings_feed_path(const char *key, char *path, unsigned int size);
#else
static int host_map_framings_feed_path(const char *key, char *path, unsigned int size)
{ (void)key; (void)path; (void)size; return 0; }
#define halo_host_fopen fopen
#endif
int photo_framing_feed_lookup(const char *key, struct photo_shot *shot, int *revision)
{
	char path[1024];
	if (strncmp(key,"blake2b:",8) || !host_map_framings_feed_path(key,path,sizeof path)) return 0;
	/* (the host's own path: not one the game's fopen may put the data folder before) */
	return fragment_read(halo_host_fopen(path,"r"),key,shot,revision);
}
static unsigned int hash_bytes(unsigned int h, const void *data, size_t size)
{
	const unsigned char *p = data;
	while (size--) { h ^= *p++; h *= 16777619u; }
	return h;
}
static size_t text_length(const char *t, size_t max)
{
	size_t n = 0;
	while (n < max && t[n]) n++;
	return n;
}
static unsigned int hash_floats(unsigned int h, const float *v, int count)
{
	int i;
	for (i = 0; i < count; i++)
	{
		float f = v[i] + 0.0f; /* -0 and 0 are one value */
		h = hash_bytes(h, &f, sizeof(f));
	}
	return h;
}
static unsigned int hash_ints(unsigned int h, const int *v, int count)
{
	int i;
	for (i = 0; i < count; i++)
	{
		unsigned char b[4] = { (unsigned char)v[i], (unsigned char)(v[i] >> 8), (unsigned char)(v[i] >> 16), (unsigned char)(v[i] >> 24) };
		h = hash_bytes(h, b, 4);
	}
	return h;
}
/* photo_shot_hash reads photo_mp_scene by position: a new field must be added there (and to these sizes) */
typedef char photo_mp_scene_size_checked[sizeof(struct photo_mp_scene) ==
	sizeof(int) * (7 + 2 + 2 * PHOTO_VARIANT_VEHICLES + 5) ? 1 : -1];
unsigned int photo_shot_hash(const struct photo_shot *s)
{
	unsigned int h = 2166136261u;
	int i, ints[3];
	h = hash_floats(h, s->position, 3); h = hash_floats(h, s->forward, 3); h = hash_floats(h, s->up, 3);
	h = hash_floats(h, &s->fov, 1); h = hash_floats(h, s->focus, 2); h = hash_floats(h, s->safe, 4);
	ints[0] = s->bsp; ints[1] = s->settle_ticks; ints[2] = s->erase_ai;
	h = hash_ints(h, ints, 3);
	h = hash_bytes(h, s->variant, text_length(s->variant, sizeof(s->variant)));
	h = hash_ints(h, &s->has_mp, 1);
	if (s->has_mp)
	{
		const struct photo_mp_scene *m = &s->mp;
		h = hash_ints(h, &m->teams, 7); /* teams .. infinite_grenades, contiguous ints */
		h = hash_ints(h, m->vehicle_sets, 2);
		h = hash_ints(h, &m->vehicle_counts[0][0], 2 * PHOTO_VARIANT_VEHICLES);
		h = hash_ints(h, &m->loadout, 5);
	}
	h = hash_ints(h, &s->moved_vehicle_count, 1);
	for (i = 0; i < s->moved_vehicle_count && i < PHOTO_MAX_MOVED_VEHICLES; i++)
	{
		const struct photo_moved_vehicle *v = &s->moved_vehicles[i];
		h = hash_bytes(h, v->tag, text_length(v->tag, sizeof(v->tag)));
		h = hash_floats(h, v->position, 3); h = hash_floats(h, v->forward, 3); h = hash_floats(h, v->up, 3);
	}
	return h ? h : 1u;
}
/* Unchecked placement; a damaged fragment falls through to the bundled framing exactly as photo_framing_lookup_checked
does, so for a damaged fragment the game variant and the loaded camera come from the same source. */
int photo_framing_lookup(const char *fragment_path, const char *bundle_path, const char *key,
	struct photo_shot *shot, int *revision)
{
	return photo_framing_lookup_checked(fragment_path,bundle_path,key,shot,revision,NULL,NULL);
}
int photo_framing_leaf_test(int source, const struct photo_shot *shot)
{
	return !((source == PHOTO_FRAMING_BUNDLED || source == PHOTO_FRAMING_FEED) && !shot->solver);
}
long photo_framing_view_leaf(const float position[3], const float forward[3],
	long (*leaf_at)(const float point[3], void *context), void *context)
{
	float length = sqrtf(forward[0]*forward[0] + forward[1]*forward[1] + forward[2]*forward[2]), point[3];
	int step, steps = (int)(PHOTO_VIEW_LEAF_REACH / PHOTO_VIEW_LEAF_STEP + 0.5f), i;
	long leaf = leaf_at(position, context);
	if (leaf >= 0) return leaf;
	if (!(length > 1e-6f) || !__builtin_isfinite(length)) return -1;
	for (step = 1; step <= steps; step++)
	{
		for (i = 0; i < 3; i++) point[i] = position[i] + forward[i] / length * PHOTO_VIEW_LEAF_STEP * (float)step;
		if ((leaf = leaf_at(point, context)) >= 0) return leaf;
	}
	return -1;
}
int photo_shot_same_pose(const struct photo_shot *a, const struct photo_shot *b)
{
	float distance = 0.f, dot = 0.f;
	int i;
	if (a->bsp != b->bsp || fabsf(a->fov - b->fov) >= 1e-4f) return 0;
	for (i = 0; i < 3; i++)
	{
		distance += (a->position[i] - b->position[i]) * (a->position[i] - b->position[i]);
		dot += a->forward[i] * b->forward[i];
	}
	return distance < 1e-6f && dot > 0.99999f &&
		fabsf(photo_roll_from_up(a->forward,a->up) - photo_roll_from_up(b->forward,b->up)) < 1e-4f;
}
int photo_framing_lookup_checked(const char *fragment_path, const char *bundle_path, const char *key,
	struct photo_shot *shot, int *revision, int (*inside)(const struct photo_shot *shot, int leaf_test, void *context),
	void *context)
{
	FILE *file;
	int source = PHOTO_FRAMING_NONE;
	*revision = 0;
	if (!key_valid(key)) return PHOTO_FRAMING_NONE;
	file = fragment_path ? fopen(fragment_path,"r") : NULL;
	if (file)
	{
		char message[1280];
		fclose(file);
		if (photo_fragment_read(fragment_path,key,shot,revision))
		{
			if (!inside || inside(shot,photo_framing_leaf_test(PHOTO_FRAMING_FRAGMENT,shot),context)) return PHOTO_FRAMING_FRAGMENT;
			snprintf(message,sizeof(message),"local framing %s puts the camera outside the map; using the next source",fragment_path);
		}
		else snprintf(message,sizeof(message),"local framing %s is damaged; using the next source",fragment_path);
		/* the author's file stays on disk untouched; the map keeps the framing it would have without it */
		photo_framing_report(message);
		*revision = 0;
	}
	if (!strncmp(key,"stock:",6))
	{ if (bundle_path && photo_fragment_read(bundle_path,key,shot,revision)) source = PHOTO_FRAMING_BUNDLED; }
	else if (photo_framing_feed_lookup(key,shot,revision)) source = PHOTO_FRAMING_FEED;
	if (source != PHOTO_FRAMING_NONE && inside && !inside(shot,photo_framing_leaf_test(source,shot),context))
	{
		photo_framing_report(source == PHOTO_FRAMING_BUNDLED ? "bundled framing puts the camera outside the map; using the automatic camera" :
			"feed framing puts the camera outside the map; using the automatic camera");
		source = PHOTO_FRAMING_NONE;
	}
	if (source == PHOTO_FRAMING_NONE) *revision = 0;
	return source;
}
/* A file written whole or not at all: atomic_open opens a temporary file beside path (temp holds its name),
atomic_commit closes it and, when ok and nothing failed while writing, renames it over path; otherwise it removes it.
atomic_commit returns 1 when path now holds the new text. */
static FILE *atomic_open(const char *path, char *temp, size_t size)
{
	if (snprintf(temp,size,"%s.tmp",path) >= (int)size) return NULL;
	return fopen(temp,"w");
}
static int atomic_commit(FILE *f, const char *temp, const char *path, int ok)
{
	if (ferror(f)) ok = 0;
	if (fclose(f)) ok = 0;
	if (ok && !rename(temp,path)) return 1;
	remove(temp); return 0;
}
/* The whole file at path, at most JSON_FILE_MAX bytes, in a malloc'd buffer (free it), or NULL. */
static char *file_slurp(const char *path, size_t *length)
{
	FILE *file = fopen(path,"rb");
	char *text = file ? malloc(JSON_FILE_MAX + 1) : NULL;
	if (text)
	{
		*length = fread(text,1,JSON_FILE_MAX + 1,file);
		if (ferror(file) || *length > JSON_FILE_MAX) { free(text); text = NULL; }
	}
	if (file) fclose(file);
	return text;
}
static int file_put(const char *path, const char *text, size_t length)
{
	char temp[1100];
	FILE *f = atomic_open(path,temp,sizeof(temp));
	if (!f) return 0;
	return atomic_commit(f,temp,path,fwrite(text,1,length,f) == length);
}
/* Writes text to "<base><middle><stamp>.json", or to "<base><middle><stamp>-<n>.json" when a backup of that name
is already on disk (two saves in one second), so a backup never overwrites another. */
static int put_aside(const char *base, const char *middle, const char *stamp, const char *text, size_t length)
{
	char aside[1100];
	int n;
	for (n = 1; n < 100; n++)
	{
		FILE *existing;
		int written = n == 1 ? snprintf(aside,sizeof(aside),"%s%s%s.json",base,middle,stamp) :
			snprintf(aside,sizeof(aside),"%s%s%s-%d.json",base,middle,stamp,n);
		if (written < 0 || written >= (int)sizeof(aside)) return 0;
		if (!(existing = fopen(aside,"r"))) return file_put(aside,text,length);
		fclose(existing);
	}
	return 0;
}
int photo_fragment_backup(const char *path, const char *key, const char *stamp)
{
	struct photo_shot active;
	char base[1024], hand[1060];
	char *text, *old;
	size_t length, old_length, n = strlen(path);
	int revision, ok;
	FILE *file = fopen(path,"r");
	if (!file) return 1;
	fclose(file);
	if (!stamp || !*stamp || strpbrk(stamp,"/\\:") || n < 5 || n >= sizeof(base) || strcmp(path + n - 5,".json") ||
		!photo_fragment_read(path,key,&active,&revision) || !(text = file_slurp(path,&length))) return 0;
	memcpy(base,path,n - 5); base[n - 5] = 0;
	if (active.solver)
		ok = put_aside(base,".",stamp,text,length);
	else
	{
		ok = snprintf(hand,sizeof(hand),"%s.hand.json",base) < (int)sizeof(hand);
		/* an older hand pose that differs is kept under the stamp, never overwritten */
		if (ok && (old = file_slurp(hand,&old_length)))
		{
			if (old_length != length || memcmp(old,text,length))
				ok = put_aside(base,".hand.",stamp,old,old_length);
			free(old);
		}
		ok = ok && file_put(hand,text,length);
	}
	free(text);
	return ok;
}
int photo_fragment_write(const char *path, const char *key, const struct photo_shot *s)
{
	return photo_fragment_write_from(path,key,s,0);
}
int photo_fragment_write_from(const char *path, const char *key, const struct photo_shot *s, int base_revision)
{
	struct photo_shot old;
	int revision = 0;
	char temp[1024];
	FILE *f;
	if (!key_valid(key) || !photo_shot_valid(s)) return 0;
	/* Do not silently reset a damaged file's revision. */
	f = fopen(path,"r");
	if (f) { fclose(f); if (!photo_fragment_read(path,key,&old,&revision)) return 0; }
	else if (base_revision > 0) revision = base_revision;
	if (revision == INT_MAX || !(f = atomic_open(path,temp,sizeof(temp)))) return 0;
	fprintf(f,"{\n  \"schema\": 2,\n  \"maps\": {\n    \"%s\": {\n      \"revision\": %d,\n      \"shots\": [{\n",key,revision+1);
	fputs("        \"position\": ",f); vector_write(f,s->position,3);
	fputs(",\n        \"forward\": ",f); vector_write(f,s->forward,3);
	fputs(",\n        \"up\": ",f); vector_write(f,s->up,3);
	fprintf(f,",\n        \"fov\": %.9g,\n        \"bsp\": %d,\n        \"focus\": ",s->fov,s->bsp); vector_write(f,s->focus,2);
	fputs(",\n        \"safe\": ",f); vector_write(f,s->safe,4);
	fprintf(f,",\n        \"settle_ticks\": %d,\n        \"source\": \"%s\",\n        \"scene\": {\"ai\": \"%s\", \"variant\": \"",s->settle_ticks,s->solver ? "solver" : "hand",s->erase_ai ? "erase" : "keep");
	/* Engine variant names are printable identifiers, never arbitrary JSON text. */
	{ const unsigned char *p = (const unsigned char *)s->variant;
	  for (; *p; p++) { if (*p < 32 || *p == '"' || *p == '\\') return atomic_commit(f,temp,path,0); fputc(*p,f); } }
	fputc('"',f);
	if (s->has_mp)
	{
		const struct photo_mp_scene *m=&s->mp;
		int side, k;
		fprintf(f,", \"mp\": {\"teams\": %s, \"weapon_set\": %d, \"vehicle_set\": %d, \"starting_equipment\": \"%s\", \"no_shields\": %s, \"always_invisible\": %s, \"infinite_grenades\": %s, \"vehicle_sets\": [%d, %d], \"vehicle_counts\": [",
			m->teams ? "true" : "false",m->weapon_set,m->vehicle_set,m->starting_equipment ? "generic" : "map",
			m->no_shields ? "true" : "false",m->always_invisible ? "true" : "false",m->infinite_grenades ? "true" : "false",m->vehicle_sets[0],m->vehicle_sets[1]);
		for (side=0;side<2;side++) { fputs(side ? ", [" : "[",f); for (k=0;k<PHOTO_VARIANT_VEHICLES;k++) fprintf(f,"%s%d",k ? ", " : "",m->vehicle_counts[side][k]); fputc(']',f); }
		fprintf(f,"], \"loadout\": %d, \"primary_weapon\": %d, \"secondary_weapon\": %d, \"no_map_weapons\": %s, \"vehicle_respawn_time\": %d}",m->loadout,m->primary_weapon,m->secondary_weapon,m->no_map_weapons ? "true" : "false",m->vehicle_respawn_time);
	}
	if (s->has_mp || s->moved_vehicle_count)
	{
		int i;
		fputs(", \"moved_vehicles\": [",f);
		for (i=0;i<s->moved_vehicle_count;i++)
		{
			const struct photo_moved_vehicle *v=&s->moved_vehicles[i];
			const char *p;
			fputs(i ? ", {\"tag\": \"" : "{\"tag\": \"",f);
			for (p=v->tag;*p;p++) { if (*p == '\\' || *p == '"') fputc('\\',f); fputc(*p,f); }
			fputs("\", \"position\": ",f); vector_write(f,v->position,3);
			fputs(", \"forward\": ",f); vector_write(f,v->forward,3);
			fputs(", \"up\": ",f); vector_write(f,v->up,3); fputc('}',f);
		}
		fputc(']',f);
	}
	fputs("}\n      }]\n    }\n  }\n}\n",f);
	return atomic_commit(f,temp,path,1);
}
int photo_landmark_append(const char *path, const char *key, const float point[3])
{
	/* the points already in the file, then the new one */
	static float points[PHOTO_MAX_LANDMARKS + 1][3];
	char temp[1024], map[256], *text = NULL;
	struct json *j = NULL;
	int count = 0, result, schema, index, landmarks, item, i;
	FILE *f;
	if (!key_valid(key) || !path) return PHOTO_LANDMARK_REFUSED;
	for (i = 0; i < 3; i++) if (!__builtin_isfinite(point[i])) return PHOTO_LANDMARK_REFUSED;
	f = fopen(path,"r");
	if (f)
	{
		fclose(f);
		result = PHOTO_LANDMARK_FOREIGN;
		if (!json_file_read(fopen(path,"r"),&text,&j) || !integer(j,field(j,1,"schema"),&schema) || schema != 1 ||
			!string_read(j,field(j,1,"map"),map,sizeof(map)) || strcmp(map,key) ||
			!(landmarks = field(j,1,"landmarks")) || j->t[landmarks].type != '[') goto done;
		for (item = landmarks + 1; item < j->t[landmarks].next; item = j->t[item].next)
		{
			if (count == PHOTO_MAX_LANDMARKS) goto done;
			/* indices count up from 1 in file order: the solver pairs them with the clicks by number */
			if (!integer(j,field(j,item,"index"),&index) || index != count + 1 ||
				!array(j,field(j,item,"point"),points[count],3)) goto done;
			for (i = 0; i < 3; i++) if (!__builtin_isfinite(points[count][i])) goto done;
			count++;
		}
		if (count == PHOTO_MAX_LANDMARKS) { result = PHOTO_LANDMARK_FULL; goto done; }
		json_file_free(text,j); text = NULL; j = NULL;
	}
	memcpy(points[count],point,sizeof(points[count]));
	result = PHOTO_LANDMARK_UNWRITABLE;
	if (!(f = atomic_open(path,temp,sizeof(temp)))) goto done;
	fprintf(f,"{\"schema\": 1, \"map\": \"%s\", \"landmarks\": [\n",key);
	for (i = 0; i <= count; i++)
		fprintf(f,"  {\"index\": %d, \"point\": [%.6f, %.6f, %.6f]}%s\n",i + 1,points[i][0],points[i][1],points[i][2],i < count ? "," : "");
	fputs("]}\n",f);
	if (atomic_commit(f,temp,path,1)) result = count + 1;
 done:
	json_file_free(text,j);
	return result;
}
int photo_volume_write(const char *path, const char *key, int bsp, const float bounds[6], int plane_count,
	const float *planes, int node_count, const int *nodes)
{
	char temp[1024];
	FILE *f;
	int i;
	if (!key_valid(key) || !path || bsp < 0 || plane_count < 0 || node_count < 1 || (plane_count && !planes) || !nodes)
		return 0;
	for (i = 0; i < 6; i++) if (!__builtin_isfinite(bounds[i])) return 0;
	for (i = 0; i < plane_count * 4; i++) if (!__builtin_isfinite(planes[i])) return 0;
	if (!(f = atomic_open(path,temp,sizeof(temp)))) return 0;
	fprintf(f,"{\"schema\": 1, \"map\": \"%s\", \"bsp\": %d,\n\"bounds\": [%.9g, %.9g, %.9g, %.9g, %.9g, %.9g],\n\"planes\": [",
		key,bsp,bounds[0],bounds[1],bounds[2],bounds[3],bounds[4],bounds[5]);
	for (i = 0; i < plane_count; i++)
		fprintf(f,"%s[%.9g, %.9g, %.9g, %.9g]",i ? ",\n" : "\n",planes[i*4],planes[i*4+1],planes[i*4+2],planes[i*4+3]);
	fputs("],\n\"nodes\": [",f);
	for (i = 0; i < node_count; i++)
		fprintf(f,"%s[%d, %d, %d]",i ? ",\n" : "\n",nodes[i*3],nodes[i*3+1],nodes[i*3+2]);
	fputs("]}\n",f);
	return atomic_commit(f,temp,path,1);
}
int photo_camera_read(const char *path, struct photo_shot *s)
{
	FILE *f = fopen(path,"r"); int n, ch;
	if (!f) return 0;
	n = fscanf(f,"%f %f %f %f %f %f %f %f %f %f", &s->position[0],&s->position[1],&s->position[2],
		&s->forward[0],&s->forward[1],&s->forward[2],&s->up[0],&s->up[1],&s->up[2],&s->fov);
	do { ch = fgetc(f); } while (ch != EOF && isspace(ch));
	fclose(f); return n == 10 && ch == EOF && photo_shot_valid(s);
}

static float photo_fly_axis(unsigned long keys, unsigned long positive, unsigned long negative)
{
	return ((keys & positive) ? 1.f : 0.f) - ((keys & negative) ? 1.f : 0.f);
}

void photo_fly_step(unsigned long keys, float seconds, int speed_step, float delta[3])
{
	float rate = seconds > 0.f ? PHOTO_FLY_SPEED * powf(2.f, (float)speed_step) * seconds : 0.f;
	delta[0] = photo_fly_axis(keys, PHOTO_FLY_FORWARD, PHOTO_FLY_BACKWARD) * rate;
	delta[1] = photo_fly_axis(keys, PHOTO_FLY_LEFT, PHOTO_FLY_RIGHT) * rate;
	delta[2] = photo_fly_axis(keys, PHOTO_FLY_UP, PHOTO_FLY_DOWN) * rate;
}
