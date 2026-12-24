/* When to stop waiting for an alert nobody can answer any more (host_alert, host_share.m). An alert is answered by
   its buttons, but its window can go first: the scene is closed (an iPad window, visionOS's parked one) or something
   else dismisses it. The caller, usually the game thread, would then wait for good. */
#pragma once
/* what host_alert returns then: not a button, and not -1, which asks the caller to show SDL's box instead */
#define HOST_ALERT_UNANSWERED (-2)

struct host_alert_watch { int seen; double missing_since; };   /* missing_since: 0 while nothing is wrong */

/* now: seconds; attached: its window still has a connected scene; active: that scene is in the foreground;
   presented: UIKit has the alert up. Returns 1 when it is gone. A button's action can come just after the alert has
   left the screen, so gone means half a second of it; an alert never seen gets 5 s to appear. In the background
   nothing is decided: UIKit may present or remove nothing until the return. */
static inline int host_alert_gone(struct host_alert_watch *watch,double now,int attached,int active,int presented) {
    if(attached && (presented || !active)) {
        watch->seen|=presented;
        watch->missing_since=0;
        return 0;
    }
    if(watch->missing_since<=0) {watch->missing_since=now;return 0;}
    return now-watch->missing_since>=(attached && !watch->seen?5.0:0.5);
}
