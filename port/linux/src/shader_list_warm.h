/*
SHADER_LIST_WARM.H

Compiling a list's shaders and pipelines before they are drawn (d3d8_device.c, "shader lists: compiling at map
load"): a map's, when it loads, and the shared lists', once, before a launch's first frame.
*/
#ifndef SHADER_LIST_WARM_H
#define SHADER_LIST_WARM_H

/* a map's lists, after the map is loaded and before its first frame */
void halo_shader_list_warm(char const *map_name);
/* the shared lists alone, once, and only if no list was warmed yet: asked for at each frame's begin, before the
frame is open, and by the first draw */
void halo_shader_list_warm_launch(void);

#endif
