"""Catch the presenter getting one player's view, or views from before a player left: the game thread stores both players'
views for the two displays (host_duo_dual_viewports) and the presenter takes a whole copy of them each present, with a
count that is two or none."""
from pathlib import Path
import subprocess

from harness import function
from probekit import cc

ROOT = Path(__file__).resolve().parents[1]


def test_views_are_taken_whole_or_not_at_all(tmp_path):
    host = (ROOT / "port/ios/host/host_duo_dual.m").read_text()
    program = r'''
#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
static pthread_mutex_t views_lock = PTHREAD_MUTEX_INITIALIZER;
static unsigned view_count;
static float views[8];
''' + function(host, "host_duo_dual_viewports") + function(host, "host_duo_dual_viewports_take") + r'''
static void *write_views(void *unused)
{
    for (int round = 0; round < 200000; round++) {
        float set[8];
        for (int i = 0; i < 8; i++) set[i] = (float)round;
        host_duo_dual_viewports(2, set);
    }
    return unused;
}
#define CHECK(x) do { if (!(x)) { fprintf(stderr, "line %d: %s\n", __LINE__, #x); return 1; } } while (0)
int main(void)
{
    const float two[8] = {1, 2, 3, 4, 5, 6, 7, 8};
    float got[8];
    CHECK(host_duo_dual_viewports_take(got) == 0);          /* before the first frame */
    host_duo_dual_viewports(2, two);
    CHECK(host_duo_dual_viewports_take(got) == 2 && !memcmp(got, two, sizeof got));
    CHECK(host_duo_dual_viewports_take(got) == 2);          /* a present with no new frame shows the same views */
    host_duo_dual_viewports(1, two);
    CHECK(host_duo_dual_viewports_take(got) == 0);          /* one player */
    host_duo_dual_viewports(2, NULL);
    CHECK(host_duo_dual_viewports_take(got) == 0);
    pthread_t writer;
    pthread_create(&writer, NULL, write_views, NULL);
    for (int round = 0; round < 200000; round++)
        if (host_duo_dual_viewports_take(got))
            for (int i = 1; i < 8; i++) CHECK(got[i] == got[0] || !memcmp(got, two, sizeof got));
    pthread_join(writer, NULL);
    return 0;
}
'''
    source, binary = tmp_path / "probe.c", tmp_path / "probe"
    source.write_text(program)
    cc.build([source], output=binary)
    subprocess.run([str(binary)], check=True)
