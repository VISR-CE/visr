"""The host's camera and team rules: off by default, sent in the game settings, read from the host."""
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))

from probekit import cc  # noqa: E402
from probekit.source import function  # noqa: E402
from settings_schema import config_settings  # noqa: E402

RULES = ('network.follow_camera', 'network.team_changes')


def test_host_rules_default_off_and_reach_the_server():
    settings = config_settings()
    for name in RULES:
        assert settings[name]['default'] is False
    start = function('port/linux/game/menu_functions.c', 'server_start')
    call = start[start.index('network_game_server_port_set_host_options('):]
    call = call[:call.index(';')]
    assert [call.index(f'config_boolean("{name}")') for name in RULES] == \
        sorted(call.index(f'config_boolean("{name}")') for name in RULES)
    # (both kinds of hosting, before the gametype is applied)
    assert start.index('set_host_options(') < start.index('if (hosting_cooperative())')


def test_host_rule_flags_and_camera_delay():
    header = (ROOT / 'source/networking/network_game_manager.h').read_text()
    start = header.index('enum\n{', header.index("/* port: network_game's cooperative_flags */"))
    flags = header[start:header.index('};', start) + 2]
    body = '\n'.join(function('source/networking/network_game_manager.c', name) for name in
                     ('network_game_allow_follow_camera', 'network_game_allow_team_changes'))
    body += function('source/networking/network_server_manager.c', 'network_game_server_port_set_host_options')
    body += function('source/camera/dead_camera.c', 'dead_camera_new')
    probe = r'''
#include <assert.h>
#include <float.h>
#include <stddef.h>
#include <string.h>
typedef int boolean;
typedef float real;
#define TRUE 1
#define FALSE 0
#define NONE -1
#define TEST_FLAG(v,b) (((v) >> (b)) & 1)
#define SET_FLAG(v,b,on) ((v) = ((v) & ~(1 << (b))) | (!!(on) << (b)))
#define DEGREES_TO_RADIANS(v) (v)
#define match_assert(...) ((void)0)
#define _network_game_server_state_pregame 1
struct network_game { unsigned char cooperative_flags; };
struct network_game_server { struct network_game game; int state; } server;
static struct network_game *active;
static int sends, engine;
static struct network_game *network_game_get_game(void) { return active; }
static struct network_game_server *global_network_game_server_get(void) { return &server; }
static int network_game_server_send_game_data_pregame(struct network_game_server *s) { sends++; return 1; }
static void network_event(char const *s) { (void)s; }
struct observer_result { int position; } observer;
struct dead_camera { int position; float field_of_view, distance; struct {float yaw,pitch;} facing;
 float timer,switch_timer; long player_index,unit_index,current_player_index; };
static struct {float dead_timer,multiplayer_switch_timer,singleplayer_switch_timer;} dead_camera_constants={3,15,3};
static float _pi=3.14f;
static struct observer_result *observer_get_camera(short i) { return &observer; }
static float real_local_random_range(float a,float b) { return a; }
static int game_engine_running(void) { return engine; }
static long local_player_get_player_index(short i) { return 0; }
static struct {long dead_unit_index;} player={7};
#define player_get(i) (&player)
/* FUNCTIONS */
int main(void) {
 struct dead_camera camera;
 struct network_game remote;
 active=NULL; assert(!network_game_allow_follow_camera()); assert(!network_game_allow_team_changes());
 active=&server.game; server.state=1;
 for(int follow=0;follow<2;follow++) for(int teams=0;teams<2;teams++) {
  server.game.cooperative_flags=3; sends=0;
  network_game_server_port_set_host_options(follow,teams);
  assert(sends==1); assert((server.game.cooperative_flags & 3)==3);
  remote=server.game; active=&remote;
  assert(network_game_allow_follow_camera()==follow); assert(network_game_allow_team_changes()==teams);
  engine=1; dead_camera_new(&camera,0,NONE); assert(camera.switch_timer==(follow?15.f:FLT_MAX));
  dead_camera_new(&camera,0,10); assert(camera.switch_timer==FLT_MAX);
  engine=0; dead_camera_new(&camera,0,NONE); assert(camera.switch_timer==3.f);
 }
 active=&server.game; server.state=2; sends=0; network_game_server_port_set_host_options(0,0); assert(!sends);
 return 0;
}
'''.replace('/* FUNCTIONS */', flags + '\n' + body)
    with tempfile.TemporaryDirectory() as folder:
        source = Path(folder) / 'probe.c'
        binary = Path(folder) / 'probe'
        source.write_text(probe)
        cc.build([source], output=binary, std='c11')
        subprocess.run([str(binary)], check=True)


def test_team_gate_keeps_lobby_and_server_admission():
    swap = function('source/interface/ui_widget_event_handler_functions.c', 'multiplayer_game_swap_teams')
    probe = r"""
#include <assert.h>
#include <stddef.h>
typedef int boolean;
#define TRUE 1
#define NONE -1
#define NUMBEROF(a) (sizeof(a)/sizeof((a)[0]))
#define match_assert(...) ((void)0)
struct widget_instance { int unused; };
struct event_record { short controller_index; };
struct network_player { short machine_index, controller_index, team_index; };
struct network_game { struct {struct {int teams;} universal_variant;} variant;
 struct network_player players[1]; } game;
static int running, allow, requests;
static int game_engine_running(void) { return running; }
static int network_game_allow_team_changes(void) { return allow; }
static struct network_game *network_game_get_game(void) { return &game; }
static short network_game_client_get_local_machine_index(void) { return 0; }
static int network_player_is_valid(struct network_player *p) { return 1; }
static void *global_network_game_client_get(void) { return NULL; }
static int network_game_client_update_local_player_data(void *c, struct network_player *p) {
 assert(p->team_index==1); requests++; return 1;
}
static void error(int severity,char const *text) { assert(0); }
/* SWAP */
int main(void) {
 struct event_record event={0}; boolean deleted=0;
 game.variant.universal_variant.teams=1;
 for(running=0;running<2;running++) for(allow=0;allow<2;allow++) {
  requests=0;
  assert(multiplayer_game_swap_teams(NULL,&event,&deleted));
  assert(requests==(!running || allow));
 }
 game.variant.universal_variant.teams=0; running=0; requests=0;
 multiplayer_game_swap_teams(NULL,&event,&deleted); assert(!requests);
 return 0;
}
""".replace('/* SWAP */', swap)
    with tempfile.TemporaryDirectory() as folder:
        source, binary = Path(folder) / 'swap.c', Path(folder) / 'swap'
        source.write_text(probe)
        cc.build([source], output=binary, std='c11')
        subprocess.run([str(binary)], check=True)
    admission = function('source/networking/network_server_message_handler.c',
                         'network_game_server_handle_message_client_player_settings_request')
    assert 'if (network_game_server_lobby_is_open(server))' in admission
