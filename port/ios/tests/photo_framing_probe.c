/* Synthetic numbers only: no maps or engine state are needed. */
#include "photo_framing.h"
#include <assert.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

/* the game shows these on screen; the probe prints them so tests can check them */
void photo_framing_report(const char *message)
{
    fprintf(stderr, "report: %s\n", message);
}

static float refuse_below;

/* a stand-in for the game's placement check: the bounds part always applies; with leaf_test set, a shot below
   refuse_below is also outside the map, and a bounds floor far below keeps a check without the leaf part */
static float bounds_below = -1e30f;
static int above_floor(const struct photo_shot *shot, int leaf_test, void *context)
{
    (void)context;
    if (shot->position[2] < bounds_below) return 0;
    return !leaf_test || shot->position[2] >= refuse_below;
}

/* a stand-in leaf lookup for --view-leaf: everything at x >= view_wall is leaf 7, everything else is in no leaf */
static float view_wall;
static long wall_leaf(const float point[3], void *context)
{
    (void)context;
    return point[0] >= view_wall ? 7 : -1;
}

int main(int argc, char **argv)
{
    struct photo_shot shot = {.position={1,2,3}, .forward={1,0,0}, .up={0,0,1}, .fov=1.12f,
        .settle_ticks=30, .erase_ai=1, .focus={0.5f,0.5f}, .safe={0.19f,0,0.81f,1}, .variant="slayer"};
    struct photo_shot loaded;
    unsigned char hash[32] = {0};
    char key[128];
    int revision;
    float up[3], forward[] = {0.6f,0,0.8f}, pole[] = {0,0,1};
    if (argc == 4 && !strcmp(argv[1], "--read"))
        return photo_fragment_read(argv[2], argv[3], &loaded, &revision) ? 0 : 1;
    if (argc == 5 && !strcmp(argv[1], "--lookup"))
    {
        int source = photo_framing_lookup(argv[2][0] ? argv[2] : NULL, argv[3][0] ? argv[3] : NULL, argv[4], &loaded, &revision);
        printf("%d %d\n", source, source ? revision : 0);
        return 0;
    }
    if (argc == 4 && !strcmp(argv[1], "--leaf-test"))
    {
        int source = photo_framing_lookup(NULL, argv[2][0] ? argv[2] : NULL, argv[3], &loaded, &revision);
        printf("%d %d\n", source, source ? photo_framing_leaf_test(source, &loaded) : -1);
        return 0;
    }
    if (argc == 9 && !strcmp(argv[1], "--view-leaf"))
    {
        float position[3], view[3];
        for (int i = 0; i < 3; i++) { position[i] = (float)atof(argv[2+i]); view[i] = (float)atof(argv[5+i]); }
        view_wall = (float)atof(argv[8]);
        printf("%ld\n", photo_framing_view_leaf(position, view, wall_leaf, NULL));
        return 0;
    }
    if ((argc == 6 || argc == 7) && !strcmp(argv[1], "--lookup-refuse-below"))
    {
        int source;
        refuse_below = (float)atof(argv[5]);
        if (argc == 7) bounds_below = (float)atof(argv[6]);
        source = photo_framing_lookup_checked(argv[2][0] ? argv[2] : NULL, argv[3][0] ? argv[3] : NULL, argv[4],
            &loaded, &revision, above_floor, NULL);
        printf("%d %d %.3f\n", source, source ? revision : 0, source ? loaded.position[2] : 0.0f);
        return 0;
    }
    if (argc == 5 && !strcmp(argv[1], "--backup"))
        return photo_fragment_backup(argv[2], argv[3], argv[4]) ? 0 : 1;
    if (argc == 5 && !strcmp(argv[1], "--write-from"))
        return photo_fragment_write_from(argv[2], argv[3], &shot, atoi(argv[4])) ? 0 : 1;
    assert(argc == 2);
    {
        /* the fingerprint a cached picture is compared by: stable, never 0, and every edited part changes it */
        struct photo_shot edit = shot;
        unsigned int base = photo_shot_hash(&shot);
        assert(base && base == photo_shot_hash(&edit));
        edit.position[0] = 1.001f; assert(photo_shot_hash(&edit) != base);
        edit = shot; edit.fov = 1.2f; assert(photo_shot_hash(&edit) != base);
        edit = shot; edit.forward[1] = 0.01f; assert(photo_shot_hash(&edit) != base);
        edit = shot; edit.bsp = 1; assert(photo_shot_hash(&edit) != base);
        edit = shot; edit.settle_ticks = 31; assert(photo_shot_hash(&edit) != base);
        edit = shot; edit.safe[0] = 0.2f; assert(photo_shot_hash(&edit) != base);
        edit = shot; strcpy(edit.variant, "ctf"); assert(photo_shot_hash(&edit) != base);
        edit = shot; edit.has_mp = 1; edit.mp.teams = 1; assert(photo_shot_hash(&edit) != base);
        edit = shot; edit.moved_vehicle_count = 1; strcpy(edit.moved_vehicles[0].tag, "vehicles\\warthog"); assert(photo_shot_hash(&edit) != base);
        edit = shot; edit.position[0] = 0.f; shot.position[0] = -0.f; assert(photo_shot_hash(&edit) == photo_shot_hash(&shot));
        shot.position[0] = 1;
    }
    {
        /* same pose: position, view, fov and settling; a solver flag alone does not make a pose different */
        struct photo_shot edit = shot;
        assert(photo_shot_same_pose(&shot, &edit));
        edit.solver = 1; assert(photo_shot_same_pose(&shot, &edit));
        edit = shot; edit.position[2] = 3.01f; assert(!photo_shot_same_pose(&shot, &edit));
        edit = shot; edit.fov = 1.2f; assert(!photo_shot_same_pose(&shot, &edit));
        edit = shot; edit.up[1] = 0.1f; assert(!photo_shot_same_pose(&shot, &edit));
        edit = shot; edit.forward[0] = 0.9f; edit.forward[1] = 0.1f; assert(!photo_shot_same_pose(&shot, &edit));
        /* the leaf test is skipped only for hand poses shipped with the app or the feed */
        edit = shot; edit.solver = 0;
        assert(!photo_framing_leaf_test(PHOTO_FRAMING_BUNDLED, &edit));
        assert(!photo_framing_leaf_test(PHOTO_FRAMING_FEED, &edit));
        assert(photo_framing_leaf_test(PHOTO_FRAMING_FRAGMENT, &edit));
        edit.solver = 1;
        assert(photo_framing_leaf_test(PHOTO_FRAMING_BUNDLED, &edit));
        assert(photo_framing_leaf_test(PHOTO_FRAMING_FEED, &edit));
    }
    {
        float d[3];
        photo_fly_step(PHOTO_FLY_FORWARD | PHOTO_FLY_LEFT | PHOTO_FLY_UP, 0.5f, 0, d);
        assert(fabsf(d[0] - 0.75f) < 1e-6f && fabsf(d[1] - 0.75f) < 1e-6f && fabsf(d[2] - 0.75f) < 1e-6f);
        photo_fly_step(PHOTO_FLY_BACKWARD | PHOTO_FLY_RIGHT | PHOTO_FLY_DOWN, 1.f, 2, d);
        assert(fabsf(d[0] + 6.f) < 1e-6f && fabsf(d[1] + 6.f) < 1e-6f && fabsf(d[2] + 6.f) < 1e-6f);
        photo_fly_step(PHOTO_FLY_FORWARD | PHOTO_FLY_BACKWARD, 1.f, 0, d);
        assert(d[0] == 0.f && d[1] == 0.f && d[2] == 0.f);
        photo_fly_step(PHOTO_FLY_FORWARD, 0.f, 4, d);
        assert(d[0] == 0.f);
        photo_fly_step(1UL << 6, 1.f, 0, d);
        assert(d[0] == 0.f && d[1] == 0.f && d[2] == 0.f);
    }
    assert(photo_stock_scenario("levels\\a10\\a10"));
    assert(!photo_stock_scenario("example"));
    assert(photo_map_key("levels\\Example\\Example",0,NULL,key,sizeof(key)));
    assert(!strcmp(key,"stock:example"));
    assert(!photo_map_key("../bad.map",0,NULL,key,sizeof(key)));
    assert(!photo_map_key("custom_maps\\Example",1,NULL,key,sizeof(key)));
    hash[31] = 255;
    assert(photo_map_key("custom_maps\\Example",1,hash,key,sizeof(key)));
    assert(strlen(key)==72 && !strcmp(key+70,"ff"));
    assert(!photo_map_key("x",1,hash,key,72));
    assert(fabsf(photo_fov_step(PHOTO_ENTRY_FOV,0)-PHOTO_ENTRY_FOV)<1e-6f);
    assert(fabsf(photo_fov_step(PHOTO_ENTRY_FOV,1)*180.f/3.14159265f-84.f)<1e-4f);
    assert(fabsf(photo_fov_step(PHOTO_ENTRY_FOV,-1)*180.f/3.14159265f-82.f)<1e-4f);
    {   /* From a saved 79.9 degrees, stepping up reaches 83 exactly. */
        float fov = 1.3945f; int i;
        for (i=0;i<3;i++) fov = photo_fov_step(fov,1);
        assert(fabsf(fov-PHOTO_ENTRY_FOV)<1e-6f);
    }
    assert(fabsf(photo_fov_step(2.6f,1)*180.f/3.14159265f-148.f)<1e-4f);
    assert(fabsf(photo_fov_step(0.2f,-1)*180.f/3.14159265f-12.f)<1e-4f);
    photo_level_up(forward,up);
    assert(fabsf(up[0]+0.8f)<1e-6f && fabsf(up[2]-0.6f)<1e-6f);
    assert(fabsf(up[0]*forward[0]+up[2]*forward[2])<1e-6f);
    photo_level_up(pole,up);
    assert(up[0]==1 && up[2]==0);
    {
        static const float rolls[] = {0.f, 0.4f, -1.2f, 2.9f, -3.1f};
        float level[3], east[] = {1,0,0}, slanted[] = {0.48f,0.6f,0.64f};
        const float *forwards[] = {east, forward, slanted};
        for (int f = 0; f < 3; f++)
            for (int r = 0; r < 5; r++)
            {
                photo_roll_up(forwards[f],rolls[r],up);
                assert(fabsf(up[0]*forwards[f][0]+up[1]*forwards[f][1]+up[2]*forwards[f][2])<1e-5f);
                assert(fabsf(up[0]*up[0]+up[1]*up[1]+up[2]*up[2]-1)<1e-5f);
                assert(fabsf(photo_roll_from_up(forwards[f],up)-rolls[r])<1e-5f);
            }
        photo_roll_up(forward,0,up);
        photo_level_up(forward,level);
        assert(fabsf(up[0]-level[0])<1e-6f && fabsf(up[1]-level[1])<1e-6f && fabsf(up[2]-level[2])<1e-6f);
        /* Positive roll tilts the top of the view right (toward -y when facing +x). */
        photo_roll_up(east,0.5f,up);
        assert(fabsf(up[1]+sinf(0.5f))<1e-6f && fabsf(up[2]-cosf(0.5f))<1e-6f);
        assert(fabsf(photo_roll_step(0,1,1.f,0)-PHOTO_ROLL_SPEED)<1e-6f);
        assert(fabsf(photo_roll_step(0,-1,1.f,1)+2*PHOTO_ROLL_SPEED)<1e-6f);
        assert(photo_roll_step(0.25f,0,1.f,3)==0.25f);
        assert(fabsf(photo_roll_step(3.f,1,1.f,0)-(3.f+PHOTO_ROLL_SPEED-6.2831853f))<1e-5f);
        /* A saved framing keeps its roll to within float precision. */
        {
            struct photo_shot rolled = shot, back;
            int rolled_revision;
            char rolled_path[1024];
            snprintf(rolled_path, sizeof(rolled_path), "%s.rolled", argv[1]);
            memcpy(rolled.forward,slanted,sizeof(slanted));
            photo_roll_up(rolled.forward,-0.7f,rolled.up);
            assert(photo_fragment_write(rolled_path,"stock:example",&rolled));
            assert(photo_fragment_read(rolled_path,"stock:example",&back,&rolled_revision));
            assert(fabsf(photo_roll_from_up(back.forward,back.up)+0.7f)<1e-5f);
            remove(rolled_path);
        }
    }
    shot.has_mp = 1;
    shot.mp.teams = 1;
    shot.mp.vehicle_sets[0] = 254; shot.mp.vehicle_sets[1] = 255;
    shot.mp.vehicle_counts[1][5] = PHOTO_MAX_VEHICLE_COUNT;
    shot.mp.starting_equipment = 1; shot.mp.no_shields = 1;
    shot.mp.infinite_grenades = 1; shot.mp.always_invisible = 1;
    shot.mp.weapon_set = 13; shot.mp.vehicle_set = 255;
    shot.mp.loadout = 1; shot.mp.primary_weapon = 9; shot.mp.secondary_weapon = 2;
    shot.mp.no_map_weapons = 1; shot.mp.vehicle_respawn_time = 60;
    shot.moved_vehicle_count = 1;
    strcpy(shot.moved_vehicles[0].tag,"vehicles\\warthog\\warthog");
    memcpy(shot.moved_vehicles[0].position,shot.position,sizeof(shot.position));
    memcpy(shot.moved_vehicles[0].forward,shot.forward,sizeof(shot.forward));
    memcpy(shot.moved_vehicles[0].up,shot.up,sizeof(shot.up));
    assert(photo_fragment_write(argv[1],"stock:example",&shot));
    assert(photo_fragment_read(argv[1],"stock:example",&loaded,&revision) && revision==1);
    assert(loaded.position[1]==2 && loaded.erase_ai && !strcmp(loaded.variant,"slayer"));
    assert(loaded.has_mp && !memcmp(&loaded.mp,&shot.mp,sizeof(shot.mp)));
    assert(loaded.moved_vehicle_count==1 && !memcmp(loaded.moved_vehicles,shot.moved_vehicles,sizeof(shot.moved_vehicles)));
    shot.mp.vehicle_counts[0][0] = 5; assert(!photo_shot_valid(&shot)); shot.mp.vehicle_counts[0][0] = 0;
    shot.moved_vehicles[0].up[0] = 1; assert(!photo_shot_valid(&shot)); shot.moved_vehicles[0].up[0] = 0;

    assert(photo_fragment_write(argv[1],"stock:example",&loaded));
    assert(photo_fragment_read(argv[1],"stock:example",&loaded,&revision) && revision==2);
    assert(!photo_fragment_read(argv[1],"stock:other",&loaded,&revision));
    shot.fov = NAN;
    assert(!photo_fragment_write(argv[1],"stock:example",&shot));
    assert(photo_fragment_read(argv[1],"stock:example",&loaded,&revision) && revision==2);
    {
        char camera_path[1024];
        FILE *camera;
        snprintf(camera_path, sizeof(camera_path), "%s.camera", argv[1]);
        camera = fopen(camera_path, "w");
        assert(camera);
        fputs("1 2 3\n1 0 0\n0 0 1\n1.12\n", camera);
        fclose(camera);
        assert(photo_camera_read(camera_path, &loaded));
        assert(fabsf(loaded.fov-1.12f)<1e-6f);
        camera = fopen(camera_path, "a");
        fputs("garbage", camera); fclose(camera);
        assert(!photo_camera_read(camera_path, &loaded));
    }
    {   /* G's landmark file: indices count up, appends keep earlier points, anything else is left alone */
        static const char expected[] = "{\"schema\": 1, \"map\": \"stock:example\", \"landmarks\": [\n"
            "  {\"index\": 1, \"point\": [1.500000, -2.250000, 3.000000]},\n"
            "  {\"index\": 2, \"point\": [4.000000, 5.000000, -6.500000]}\n]}\n";
        static const char *const foreign[] = {
            "{\"schema\": 2, \"maps\": {}}\n",
            /* truncated: the tail of a write that never finished */
            "{\"schema\": 1, \"map\": \"stock:example\", \"landmarks\": [\n  {\"index\": 1, \"point\": [1.5, -2.25, 3]},\n  {\"ind",
            "{\"schema\": 1, \"map\": \"stock:other\", \"landmarks\": []}\n",
            "{\"schema\": 1, \"map\": \"stock:example\", \"landmarks\": {}}\n",
            "{\"schema\": 1, \"map\": \"stock:example\", \"landmarks\": [{\"index\": 2, \"point\": [0, 0, 0]}]}\n",
            "{\"schema\": 1, \"map\": \"stock:example\", \"landmarks\": [{\"index\": 1, \"point\": [0, 0]}]}\n",
            "{\"schema\": 1, \"map\": \"stock:example\"}\n",
        };
        char landmark_path[1024], text[65536];
        const float first[] = {1.5f, -2.25f, 3.f}, second[] = {4.f, 5.f, -6.5f}, bad[] = {0.f, NAN, 0.f};
        FILE *file;
        size_t length;
        int k;
        snprintf(landmark_path, sizeof(landmark_path), "%s.landmarks", argv[1]);
        remove(landmark_path);
        assert(photo_landmark_append(landmark_path, "stock:example", first) == 1);
        assert(photo_landmark_append(landmark_path, "stock:example", second) == 2);
        assert(photo_landmark_append(landmark_path, "stock:example", bad) == PHOTO_LANDMARK_REFUSED);
        assert(photo_landmark_append(landmark_path, "../bad", first) == PHOTO_LANDMARK_REFUSED);
        assert(photo_landmark_append(landmark_path, "stock:other", first) == PHOTO_LANDMARK_FOREIGN);
        file = fopen(landmark_path, "r"); assert(file);
        length = fread(text, 1, sizeof(text) - 1, file); fclose(file); text[length] = 0;
        assert(!strcmp(text, expected));
        for (k = 0; k < (int)(sizeof(foreign) / sizeof(foreign[0])); k++)
        {
            file = fopen(landmark_path, "w"); assert(file); fputs(foreign[k], file); fclose(file);
            assert(photo_landmark_append(landmark_path, "stock:example", first) == PHOTO_LANDMARK_FOREIGN);
            file = fopen(landmark_path, "r"); assert(file);
            length = fread(text, 1, sizeof(text) - 1, file); fclose(file); text[length] = 0;
            assert(!strcmp(text, foreign[k]));
        }
        /* a file with no landmarks yet takes the first */
        file = fopen(landmark_path, "w"); assert(file);
        fputs("{\"schema\": 1, \"map\": \"stock:example\", \"landmarks\": []}\n", file); fclose(file);
        assert(photo_landmark_append(landmark_path, "stock:example", first) == 1);
        /* a full file is refused as full, not as foreign */
        file = fopen(landmark_path, "w"); assert(file);
        fputs("{\"schema\": 1, \"map\": \"stock:example\", \"landmarks\": [", file);
        for (k = 1; k <= PHOTO_MAX_LANDMARKS; k++) fprintf(file, "%s{\"index\": %d, \"point\": [0, 0, 0]}", k > 1 ? ", " : "", k);
        fputs("]}\n", file); fclose(file);
        assert(photo_landmark_append(landmark_path, "stock:example", first) == PHOTO_LANDMARK_FULL);
        remove(landmark_path);
    }
    {   /* G's map volume: bounds, planes and nodes as solve_camera.py reads them; bad input writes nothing */
        static const char expected[] = "{\"schema\": 1, \"map\": \"stock:example\", \"bsp\": 2,\n"
            "\"bounds\": [-1, 1, -2.5, 2.5, 0, 10],\n\"planes\": [\n[1, 0, 0, 0.25],\n[0, 0, 1, -3]],\n"
            "\"nodes\": [\n[0, 1, -2147483648],\n[1, -1, -2147483647]]}\n";
        const float bounds[] = {-1.f, 1.f, -2.5f, 2.5f, 0.f, 10.f}, planes[] = {1.f, 0.f, 0.f, 0.25f, 0.f, 0.f, 1.f, -3.f};
        const float bad_planes[] = {1.f, 0.f, 0.f, NAN, 0.f, 0.f, 1.f, -3.f};
        const int nodes[] = {0, 1, (int)0x80000000, 1, -1, (int)0x80000001};
        char volume_path[1024], text[4096];
        FILE *file;
        size_t length;
        snprintf(volume_path, sizeof(volume_path), "%s.volume", argv[1]);
        remove(volume_path);
        assert(photo_volume_write(volume_path, "stock:example", 2, bounds, 2, planes, 2, nodes));
        file = fopen(volume_path, "r"); assert(file);
        length = fread(text, 1, sizeof(text) - 1, file); fclose(file); text[length] = 0;
        assert(!strcmp(text, expected));
        remove(volume_path);
        assert(!photo_volume_write(volume_path, "../bad", 2, bounds, 2, planes, 2, nodes));
        assert(!photo_volume_write(volume_path, "stock:example", 2, bounds, 2, bad_planes, 2, nodes));
        assert(!photo_volume_write(volume_path, "stock:example", 2, bounds, 2, planes, 0, nodes));
        file = fopen(volume_path, "r"); assert(!file);
    }
    puts("photo framing probe passed");
    return 0;
}
