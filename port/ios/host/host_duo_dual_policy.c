#include "host_duo_dual_policy.h"
#include "../../linux/include/halo_view_display.h"
#include <math.h>
#include <float.h>
#include <stdlib.h>
#include <string.h>

static struct host_duo_dual_decision decide_open(struct host_duo_dual_input input)
{
#define NO(text) (struct host_duo_dual_decision){.reason = text}
    if (input.mode == HOST_DUO_OFF) return NO("setting off");
    if (!input.has_cover) return NO("no outer display to show");
    if (!input.app_active) return NO("app in the background");
    if (input.local_players != 2) return NO("not two local players");
    if (input.other_output) return NO("another presentation output active");
    if (input.strained && input.mode != HOST_DUO_ON) return NO("Low Power Mode or heat");
    switch (input.permission) {
    case HOST_DUO_PERMISSION_GRANTED: break;
    case HOST_DUO_PERMISSION_UNASKED:
        if (input.answer == HOST_DUO_NOT_NOW) return NO("not now");
        return (struct host_duo_dual_decision){.ask_question = input.answer == HOST_DUO_UNANSWERED,
            .ask_permission = input.answer == HOST_DUO_YES, .reason = "camera permission not asked yet"};
    case HOST_DUO_PERMISSION_REFUSED:
        return (struct host_duo_dual_decision){.notice = input.posture == HOST_POSTURE_LAPTOP_L && input.cover_upright,
            .reason = "camera permission refused"};
    case HOST_DUO_PERMISSION_RESTRICTED: default: return NO("camera restricted on this device");
    }
    switch (input.posture) {
    case HOST_POSTURE_LAPTOP_L:
        /* The flat half lies on the table: its outer display faces down. */
        if (!input.cover_upright) return NO("laptop L, cover facing the table");
        return (struct host_duo_dual_decision){.want_camera_session = 1, .reason = "laptop L"};
    case HOST_POSTURE_BOOK_L: return NO("book L: whole inner screen");
    case HOST_POSTURE_CLOSED: return NO("closed");
    case HOST_POSTURE_FLAT: return NO("flat: whole inner screen");
    }
    return NO("posture unknown");
#undef NO
}

struct host_duo_dual_decision host_duo_dual_decide(struct host_duo_dual_input input)
{
    struct host_duo_dual_decision out = decide_open(input);
    if (input.closed && input.mode != HOST_DUO_OFF && input.app_active && input.local_players == 2 && !input.other_output) {
        out.closed = 1;
        out.want_camera_session = out.notice = 0;
        out.reason = "closed: player 1 on the cover";
    }
    return out;
}

struct host_duo_dual_input host_duo_dual_simulated(struct host_duo_dual_input input, const char *permission)
{
    input.has_cover = input.cover_upright = 1;
    input.posture = HOST_POSTURE_LAPTOP_L;
    input.strained = 0;
    input.permission = !strcmp(permission, "refused") ? HOST_DUO_PERMISSION_REFUSED :
        !strcmp(permission, "unasked") && input.answer != HOST_DUO_YES ? HOST_DUO_PERMISSION_UNASKED :
        HOST_DUO_PERMISSION_GRANTED;
    return input;
}

int host_duo_dual_simulated_now(const char *value, double shown)
{
    const char *until = strchr(value, '-');
    double from = atof(value), to = until ? atof(until + 1) : 0;

    if (!strcmp(value, "true")) return 1;
    return from > 0 && shown >= from && (!until || shown < to);
}

enum host_duo_mode host_duo_dual_mode(const char *value)
{
    if (!strcmp(value, "on") || !strcmp(value, "true")) return HOST_DUO_ON;
    return halo_two_screens_off(value) ? HOST_DUO_OFF : HOST_DUO_AUTO;
}

int host_duo_dual_strained(int was, int low_power, int thermal)
{
    return low_power || thermal >= 3 || (was && thermal > 1);
}

int host_duo_dual_device(enum host_duo_mode mode, int folds, int simulate)
{
    return mode != HOST_DUO_OFF && (folds || simulate);
}

int host_duo_notice_step(struct host_duo_notice *notice, int wanted, int kept, int simulate, int shown)
{
    notice->told |= shown;
    notice->due = wanted && !notice->told && (simulate || !kept);
    return shown && !simulate;
}

int host_duo_dual_cover_upright(int interface_orientation, int cover_native_top)
{
    if (interface_orientation == 2) return !cover_native_top;
    if (interface_orientation == 1) return cover_native_top;
    return 0;
}

static int positive_rect(struct host_duo_rect rect)
{
    return isfinite(rect.x) && isfinite(rect.y) && isfinite(rect.width) &&
        isfinite(rect.height) && rect.width > 0 && rect.height > 0 &&
        isfinite(rect.x + rect.width) && isfinite(rect.y + rect.height);
}

int host_duo_dual_viewports_valid(unsigned count, const float rects[8])
{
    /* Origins and sizes are normalized independently in halo_render_scene_begin.
       Adjacent integer edges can differ by a float rounding step after addition. */
    const double tolerance = 2 * FLT_EPSILON;
    if (count != 2 || !rects) return 0;
    for (unsigned i = 0; i < 8; i += 4) {
        struct host_duo_rect rect = {rects[i], rects[i + 1], rects[i + 2], rects[i + 3]};
        if (!positive_rect(rect) || rect.x < 0 || rect.y < 0 ||
            rect.x + rect.width > 1 + tolerance || rect.y + rect.height > 1 + tolerance) return 0;
    }
    return (double)rects[1] + rects[3] <= (double)rects[5] + tolerance;
}

void host_duo_dual_trim(const float crop[4], double width, double height, struct host_duo_rect destination, float out[4])
{
    const double rounding = 0.99;   /* (a view is some 240 lines, whole: under half a percent each way) */
    for (int i = 0; i < 4; i++) out[i] = crop[i];
    double have = crop[2] * width / (crop[3] * height), want = destination.width / destination.height;
    int side = have > want ? 0 : 1;
    double kept = side ? have / want : want / have;
    if (!isfinite(kept) || kept <= rounding || kept >= 1) return;
    out[side] = (float)(crop[side] + crop[side + 2] * (1 - kept) * 0.5);
    out[side + 2] = (float)(crop[side + 2] * kept);
}

int host_duo_dual_innermost(float (*holes)[4], int count)
{
    int keep[16] = {0}, kept = 0;
    if (count > 16) count = 16;
    for (int i = 0; i < count; i++) {
        keep[i] = 1;
        for (int j = 0; j < count && keep[i]; j++)
            if (j != i && holes[i][0] <= holes[j][0] && holes[i][1] <= holes[j][1] && holes[i][2] >= holes[j][2] &&
                holes[i][3] >= holes[j][3] && memcmp(holes[i], holes[j], sizeof(holes[i])))
                keep[i] = 0;   /* (the same rectangle twice keeps both, and both stay) */
    }
    for (int i = 0; i < count; i++)
        if (keep[i]) {
            if (kept != i) memcpy(holes[kept], holes[i], sizeof(holes[i]));
            kept++;
        }
    for (int i = kept; i < count; i++) memset(holes[i], 0, sizeof(holes[i]));
    return kept;
}

struct host_duo_rect host_duo_dual_safe(struct host_duo_rect display, const float insets[4])
{
    double left = display.width * insets[0], right = display.width * insets[1];
    double top = display.height * insets[2], bottom = display.height * insets[3];
    struct host_duo_rect safe = {display.x + left, display.y + top,
        display.width - left - right, display.height - top - bottom};
    for (int i = 0; i < 4; i++)
        if (!isfinite(insets[i]) || insets[i] < 0) return display;
    return positive_rect(safe) ? safe : display;
}

struct host_duo_rect host_duo_dual_fit(struct host_duo_rect destination,
                                    double source_width, double source_height)
{
    const struct host_duo_rect empty = {0};
    if (!positive_rect(destination) || !isfinite(source_width) ||
        !isfinite(source_height) || source_width <= 0 || source_height <= 0) return empty;
    double scale = fmin(destination.width / source_width, destination.height / source_height);
    struct host_duo_rect result = {destination.x, destination.y,
        source_width * scale, source_height * scale};
    if (!positive_rect(result)) return empty;
    result.x += (destination.width - result.width) * 0.5;
    result.y += (destination.height - result.height) * 0.5;
    return result;
}

enum host_duo_capture_action host_duo_capture_step(struct host_duo_capture *capture, int wanted, int exists,
                                                   int running, double now)
{
    if (!wanted) {
        *capture = (struct host_duo_capture){0};
        return exists ? HOST_DUO_CAPTURE_GIVE_UP : HOST_DUO_CAPTURE_NOTHING;
    }
    if ((exists && running) || capture->interrupted || capture->attempts >= HOST_DUO_CAPTURE_ATTEMPTS ||
        now < capture->retry_after) return HOST_DUO_CAPTURE_NOTHING;
    ++capture->attempts;
    capture->retry_after = now + 2;
    return HOST_DUO_CAPTURE_START;
}

void host_duo_capture_interruption(struct host_duo_capture *capture, int ended)
{
    *capture = (struct host_duo_capture){.interrupted = !ended};   /* (not a failure: no attempt is spent) */
}

void host_duo_capture_failed(struct host_duo_capture *capture, double now)
{
    capture->interrupted = 0;
    capture->retry_after = now + 2;
}

static int compare_floats(const void *a, const void *b)
{
    float x = *(const float *)a, y = *(const float *)b;
    return (x > y) - (x < y);
}

void host_duo_pacing_pair(struct host_duo_pacing *pacing, uint64_t frame, int cover, double presented_time)
{
    if (presented_time <= 0) return;
    unsigned slot = (unsigned)(frame % (sizeof(pacing->pair) / sizeof(pacing->pair[0])));
    if (pacing->pair[slot].frame != frame) {
        pacing->pair[slot].frame = frame;
        pacing->pair[slot].shown[0] = pacing->pair[slot].shown[1] = 0;
    }
    pacing->pair[slot].shown[cover != 0] = presented_time;
    double inner = pacing->pair[slot].shown[0], outer = pacing->pair[slot].shown[1];
    if (inner > 0 && outer > 0 && pacing->lags < HOST_DUO_PACING_FRAMES) pacing->lag[pacing->lags++] = (float)(outer - inner);
}

void host_duo_pacing_shown(struct host_duo_pacing *pacing, double presented_time)
{
    if (!isfinite(presented_time) || presented_time <= 0) { ++pacing->unshown; return; }
    if (pacing->last > 0 && presented_time > pacing->last && pacing->intervals < HOST_DUO_PACING_FRAMES)
        pacing->interval[pacing->intervals++] = (float)(presented_time - pacing->last);
    if (presented_time > pacing->last) pacing->last = presented_time;
}

int host_duo_pacing_frame(struct host_duo_pacing *pacing, int had_drawable, struct host_duo_pacing_report *out)
{
    ++pacing->frames;
    if (!had_drawable) ++pacing->missing;
    if (pacing->frames < HOST_DUO_PACING_FRAMES) return 0;
    struct host_duo_pacing_report report = {
        .frames = pacing->frames, .shown = pacing->frames - pacing->missing -
            (pacing->unshown < pacing->frames - pacing->missing ? pacing->unshown : pacing->frames - pacing->missing),
        .missing = pacing->missing, .unshown = pacing->unshown};
    if (pacing->intervals) {
        qsort(pacing->interval, pacing->intervals, sizeof(pacing->interval[0]), compare_floats);
        report.median = pacing->interval[pacing->intervals / 2];
        report.longest = pacing->interval[pacing->intervals - 1];
        for (unsigned i = 0; i < pacing->intervals; i++) report.late += pacing->interval[i] > 1.5 * report.median;
    }
    if (pacing->lags) {
        qsort(pacing->lag, pacing->lags, sizeof(pacing->lag[0]), compare_floats);
        report.lags = pacing->lags;
        report.lag = pacing->lag[pacing->lags / 2];
        report.lag_longest = pacing->lag[pacing->lags - 1];
    }
    double last = pacing->last;
    memset(pacing, 0, sizeof(*pacing));
    pacing->last = last;   /* (the next window's first interval starts from this one's last frame) */
    if (out) *out = report;
    return 1;
}
