#ifndef HOST_REPORT_TEXT_H
#define HOST_REPORT_TEXT_H
#include <string.h>
/* The text a report that leaves the device may carry. A name the system hands over (an AirPlay receiver, a television)
   is one a person chose, so a report says what kind of display it was and never what it is called. Every display name in
   a report is one of these; text from anywhere else becomes "other" (tools/test_report_text.py). */
#define HOST_REPORT_DISPLAY_KINDS(X) X("built-in") X("HDMI") X("AirPlay") X("other")

static inline const char *host_report_display_kind(const char *text) {
#define HOST_REPORT_DISPLAY_KIND(kind) if (text && !strcmp(text, kind)) return kind;
    HOST_REPORT_DISPLAY_KINDS(HOST_REPORT_DISPLAY_KIND)
#undef HOST_REPORT_DISPLAY_KIND
    return "other";
}
#endif
