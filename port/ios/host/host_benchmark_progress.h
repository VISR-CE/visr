/* Native progress formatting shared by the UI and the asset-free probe. */
#ifndef HALO_HOST_BENCHMARK_PROGRESS_H
#define HALO_HOST_BENCHMARK_PROGRESS_H
#include <stdio.h>
#include <stddef.h>
#include <string.h>
#include "../../linux/include/halo_player_text.h"

enum host_benchmark_phase { HOST_BENCHMARK_LOADING, HOST_BENCHMARK_LEAD_IN, HOST_BENCHMARK_MEASURING };
struct host_benchmark_progress {
    char title[192], mode[128];
    int number, total;
    double fraction, elapsed, measured_fraction;
    int offscreen, reality_check, presented, phase;
};
static inline int host_benchmark_progress_visible(const struct host_benchmark_progress *p) {
    return p->offscreen && !p->presented;
}
/* "cost:<case>" names the settings-cost suite; any other suite shows as it is named */
static inline void host_benchmark_progress_kind(const struct host_benchmark_progress *p, char *text, size_t size) {
    if (!strncmp(p->mode, "cost:", 5)) snprintf(text, size, "%s", player_text(_text_benchmark_settings_cost));
    else snprintf(text, size, "%s", p->mode[0] ? p->mode : player_text(_text_benchmark_kind));
}
/* the level's name: the title's first line (its second line is the case id) */
static inline void host_benchmark_progress_level(const struct host_benchmark_progress *p, char *text, size_t size) {
    size_t length = strcspn(p->title, "\n");
    if (length >= size) length = size - 1;
    memcpy(text, p->title, length);
    text[length] = 0;
}
/* with_case: the case id (the title's second line) follows the suite kind; with_percent: the measured window's
   percentage, for a screen without a bar */
static inline void host_benchmark_progress_text(const struct host_benchmark_progress *p, char *text, size_t size,
    int with_case, int with_percent) {
    const char *phase = p->presented ? player_text(_text_benchmark_presented_check) : p->phase == HOST_BENCHMARK_MEASURING ? player_text(_text_benchmark_measuring) :
        p->phase == HOST_BENCHMARK_LEAD_IN ? player_text(_text_benchmark_lead_in) : player_text(_text_benchmark_loading);
    unsigned long seconds = p->elapsed > 0 ? (unsigned long)p->elapsed : 0;
    char measured[96] = "", kind[160], id[160] = "", elapsed[96], percent[16], clock_text[32];
    if (with_percent && p->measured_fraction >= 0 && p->phase == HOST_BENCHMARK_MEASURING) {
        double fraction = p->measured_fraction > 1 ? 1 : p->measured_fraction;
        snprintf(percent, sizeof(percent), "%.0f", fraction * 100);
        measured[0] = '\n';
        player_text_fill(measured + 1, sizeof(measured) - 1, _text_benchmark_measured_window, PLAYER_TEXT_STRING("percent", percent));
    }
    host_benchmark_progress_kind(p, kind, sizeof(kind));
    if (with_case) {
        const char *newline = strchr(p->title, '\n');
        if (newline && newline[1]) snprintf(id, sizeof(id), " · %s", newline + 1);
    }
    char part[96];
    if (p->number > 0)
        player_text_fill(part, sizeof(part), _text_benchmark_case, PLAYER_TEXT_NUMBER("case", p->number), PLAYER_TEXT_NUMBER("total", p->total));
    else snprintf(part, sizeof(part), "%s", player_text(_text_benchmark_preparing));
    snprintf(clock_text, sizeof(clock_text), "%lu:%02lu", seconds / 60, seconds % 60);
    player_text_fill(elapsed, sizeof(elapsed), _text_benchmark_elapsed, PLAYER_TEXT_STRING("phase", phase), PLAYER_TEXT_STRING("time", clock_text));
    snprintf(text, size, "%s%s\n%s\n%s%s", kind, id, part, elapsed, measured);
}
/* the Mac's text-only screen */
static inline void host_benchmark_progress_detail(const struct host_benchmark_progress *p, char *text, size_t size) {
    host_benchmark_progress_text(p, text, size, 0, 1);
}
#endif
