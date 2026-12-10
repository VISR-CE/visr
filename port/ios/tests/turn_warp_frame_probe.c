/* the re-aim's one decision for a frame (turn_warp.h's turn_warp_frame_reaimed): a frame is handed to the re-aim only
   when nothing covers the game, the view is not zoomed, the map is one of the game's own and the graphics mode is not
   Hardcore. Every other case is shown
   as drawn, with a reason for the log */
#include "turn_warp.h"
#include "stock_maps.h"
#include <string.h>
#include <assert.h>
#include <stdio.h>
#include <math.h>

int main(void) {
    int made, first, zoomed, menu, paused, custom, hardcore, reaimed = 0;

    for (made = 0; made < 2; made++)
        for (first = 0; first < 2; first++)
            for (zoomed = 0; zoomed < 2; zoomed++)
                for (menu = 0; menu < 2; menu++)
                    for (paused = 0; paused < 2; paused++)
                        for (custom = 0; custom < 2; custom++)
                        for (hardcore = 0; hardcore < 2; hardcore++) {
                            int is = turn_warp_frame_reaimed(made, first, zoomed, menu, paused, custom, hardcore);
                            const char *reason = turn_warp_frame_reason(first, zoomed, menu, paused, custom, hardcore);

                            /* a menu or the pause over the game, a zoom, another player's view, a custom map, the
                               Hardcore graphics mode (it has no SMOOTH VIEW): never */
                            assert(!(is && (menu || paused || zoomed || !first || !made || custom || hardcore)));
                            /* a frame whose camera was made is re-aimed exactly when there is no reason not to */
                            assert(!made || is == (reason == NULL));
                            reaimed += is;
                        }
    /* and exactly the one case is: the first player's own aimed camera, nothing over it, on one of the game's own maps */
    assert(reaimed == 1 && turn_warp_frame_reaimed(1, 1, 0, 0, 0, 0, 0));
    /* a custom map is the reason given whatever else holds: it is the one that lasts the whole map */
    assert(turn_warp_frame_reason(1, 1, 1, 1, 1, 0) == turn_warp_frame_reason(1, 0, 0, 0, 1, 0));
    /* and Hardcore before it: the mode lasts across maps */
    assert(turn_warp_frame_reason(1, 1, 1, 1, 1, 1) == turn_warp_frame_reason(1, 0, 0, 0, 0, 1));
    assert(turn_warp_frame_reason(1, 0, 0, 0, 0, 1) != NULL);
    /* which maps: by content, with the table every list of the game's maps reads (stock_maps.h), never by name */
    {
        int count, index, with_content = 0;
        const struct stock_map *maps = stock_maps(&count);
        uint8_t content[32], community[32];

        memset(community, 0x5a, sizeof(community));
        for (index = 0; index < count; index++) {
            const char *hex = maps[index].custom_edition_content;
            int position;

            if (!hex)
                continue;
            for (position = 0; position < 32; position++) {
                unsigned value;

                assert(sscanf(hex + position * 2, "%2x", &value) == 1);
                content[position] = (uint8_t)value;
            }
            /* Custom Edition's copy of a stock map: the game's own, so re-aimed */
            assert(stock_map_with_content(content) == &maps[index]);
            assert(!turn_warp_map_unvetted(1, stock_map_with_content(content) != NULL));
            assert(turn_warp_frame_reaimed(1, 1, 0, 0, 0, turn_warp_map_unvetted(1, stock_map_with_content(content) != NULL), 0));
            /* the same file with one byte of content changed, under the same name: not the game's own */
            content[7] ^= 1;
            assert(!stock_map_with_content(content));
            assert(turn_warp_map_unvetted(1, stock_map_with_content(content) != NULL));
            with_content++;
        }
        assert(with_content >= 10);
        /* a community map: shown as drawn */
        assert(!stock_map_with_content(community));
        assert(!turn_warp_frame_reaimed(1, 1, 0, 0, 0, turn_warp_map_unvetted(1, stock_map_with_content(community) != NULL), 0));
        /* the disc's maps are never a custom cache, whatever their content says */
        assert(!turn_warp_map_unvetted(0, 0) && !turn_warp_map_unvetted(0, 1));
    }
    /* the presenter: a frame handed to the re-aim is always composed, whatever else holds (the mouse looking, a frame
       too old, a turn too far): only its turn is withheld */
    {
        int handed, stale, mouse, far;

        for (handed = 0; handed < 2; handed++)
            for (stale = 0; stale < 2; stale++)
                for (mouse = 0; mouse < 2; mouse++)
                    for (far = 0; far < 3; far++) {
                        int turned = -1;
                        int composed = turn_warp_present_composed(handed, stale, mouse, far == 1 ? 1.5 : 0.1,
                            far == 2 ? -1.5 : 0.05, &turned);

                        assert(composed == handed);
                        assert(turned == (handed && !stale && !mouse && !far));
                    }
    }
    /* zoom: a scoped view is shown as drawn (the loop above); the margin is narrower in degrees the more the view is
       magnified, but the game turns slower by as much, so a full turn never has fewer ticks of margin scoped than not */
    {
        static const double magnifications[] = { 1.0, 2.0, 8.0 };
        unsigned index;

        for (index = 0; index < sizeof(magnifications) / sizeof(magnifications[0]); index++) {
            double degrees = turn_warp_margin_degrees(70.0, magnifications[index]);
            double ticks = turn_warp_margin_ticks(70.0, magnifications[index], 120.0);

            assert(degrees > 0.0 && ticks >= turn_warp_margin_ticks(70.0, 1.0, 120.0) - 1e-9);
            if (index)
                assert(degrees < turn_warp_margin_degrees(70.0, magnifications[index - 1]));
            printf("zoom %.0fx: margin %.2f degrees, %.2f ticks of a full turn\n", magnifications[index], degrees, ticks);
        }
        assert(turn_warp_margin_degrees(70.0, 8.0) < 2.4 && turn_warp_margin_degrees(70.0, 1.0) > 6.0);
    }
    printf("turn warp frame probe ok\n");
    return 0;
}
