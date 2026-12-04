/* settings the host reads itself from config.toml (host_config.c) */
#pragma once
#include <stddef.h>

/* section.key as a number, or fallback when it isn't in the file */
double host_config_real(const char *name, double fallback);
/* the device profile's value for a setting config.toml lacks (host_device.m installs it): asked before a
   fallback is used. config.toml itself already holds the profile's values once the game has run
   (port/linux/src/port_config.c writes a setting nobody chose at its device value) */
void host_config_set_profile(int (*value)(const char *name, char *text, size_t size));
/* 1 once the device profile is installed: a setting a profile may give is settled from then on */
int host_config_profile_installed(void);
/* the graphics mode in force (display.graphics: enum graphics_mode in port/linux/src/port_graphics_modes.h). A
   setting the mode replaces reads as the mode's value from every host_config_ reader, as it does in the game */
int host_config_graphics_mode(void);
/* how the host tells a head-tracked stereo frame, where Hardcore acts as Classic (host_stereo.m installs it) */
void host_config_set_head_stereo(int (*head)(void));
/* section.key as a string, unquoted, or fallback */
void host_config_string(const char *name, const char *fallback, char *out, size_t size);
/* section.key as true or false, or fallback: only a TOML boolean counts (and a launch's text, as the game reads one);
   a number or string there is the game's wrong type, so the device profile's value, then the fallback, answers */
int host_config_boolean(const char *name, int fallback);
/* section.key as a whole number, or fallback: only a TOML integer counts (a real is the wrong type, as in the game) */
long host_config_integer(const char *name, long fallback);
/* section.key set to true or false in config.toml, every other line kept (the section added when missing);
   1 on success */
/* the guest's config.toml lock (port_config_text.h's config_file_lock, which the host's own writes take too) */
int host_config_file_lock(const char *path);
void host_config_file_unlock(int descriptor);
int host_config_write_boolean(const char *name, int value);
