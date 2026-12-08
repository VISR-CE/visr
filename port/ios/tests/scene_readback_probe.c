/* a scene target read back as BGRA8 (scene_readback.h): a float scene's values above white read as white, negative
   and non-finite values as 0, and values inside 0 to 1 round to nearest, so the game's screenshots stay SDR with HDR
   light sources on */
#include "scene_readback.h"
#include <assert.h>
#include <math.h>
#include <stdio.h>

int main(void) {
    _Float16 pixels[3][4] = {
        { (_Float16)2.5f, (_Float16)0.5f, (_Float16)-0.25f, (_Float16)1.0f },
        { (_Float16)INFINITY, (_Float16)NAN, (_Float16)0.0f, (_Float16)3.0f },
        { (_Float16)1.0f, (_Float16)(1.0f / 255.0f), (_Float16)0.999f, (_Float16)0.0f },
    };
    unsigned char out[3 * 4];

    scene_readback_to_bgra8(1, pixels, out, 3);
    /* BGRA: blue first */
    assert(out[2] == 255 && out[1] == 128 && out[0] == 0 && out[3] == 255);
    assert(out[6] == 255 && out[5] == 0 && out[4] == 0 && out[7] == 255);
    assert(out[10] == 255 && out[9] == 1 && out[8] == 255 && out[11] == 0);
    assert(scene_readback_channel(NAN) == 0 && scene_readback_channel(-INFINITY) == 0 &&
        scene_readback_channel(4.0f) == 255);
    printf("scene readback probe ok\n");
    return 0;
}
