/* When to reopen a sound device that has stopped asking for sound (host_external_poll): a stream that should be
   playing with no callback for 1.5 s (host_sdl_audio_stalled), never during a system interruption (a call, Siri,
   an alarm: the system has stopped the queue on purpose and resumes it when the interruption ends, or
   host_audio_hold_ask finds that it has). The first
   reopen comes at once, the next after 3, 6 and 12 s, then every 30 s while the device stays stopped; the waits
   start over once callbacks come again or an interruption ends. Times in nanoseconds. */
#pragma once
#include <stdint.h>
struct host_audio_stall { uint64_t reopened; int reopens; };
static inline uint64_t host_audio_stall_wait(int reopens) {
    static const uint64_t waits[]={0,3,6,12};
    return (reopens<4?waits[reopens]:30)*1000000000ull;
}
/* interrupted: a system interruption is under way; stalled: host_sdl_audio_stalled's answer (not asked while
   interrupted). Returns 1 when the device should be reopened now. */
static inline int host_audio_stall_due(struct host_audio_stall *state,uint64_t now,int interrupted,int stalled) {
    if(interrupted || !stalled) {state->reopens=0;return 0;}
    if(state->reopens && now-state->reopened<host_audio_stall_wait(state->reopens))return 0;
    state->reopened=now;state->reopens++;
    return 1;
}

/* An AVAudioSession interruption notice: began (else ended) and whether it began because the route went away
   (AVAudioSessionInterruptionReasonRouteDisconnected, iOS 17: AirPods out of range, a cable pulled). A real
   interruption holds the stall check until it ends; its end, or a route disconnect, asks for a reopen on the
   route the system has now (the speaker), since a disconnect sends no end. A disconnect during a call changes
   nothing: the call's end reopens on whatever route is left then. */
static inline void host_audio_interruption(int began,int route_disconnected,int *interrupted,int *recover) {
    if(!began) {*interrupted=0;*recover=1;}
    else if(!route_disconnected)*interrupted=1;
    else if(!*interrupted)*recover=1;
}

/* The second way out of an interruption's hold: iOS does not always say that one has ended (the app was suspended
   through the end), and a flag only a notice clears would keep the game silent until it is started again. While the
   hold lasts this says when to look: the caller then lets go if the sound is running again, or if the system lets
   it make the audio session active, and holds on if the system refuses.

   Becoming active is not an end by itself: it also happens during a call (Control Center, the app switcher, back
   from the Phone app). So the app must have been active for 5 s without a break, time for a late end to arrive. If
   another app's sound asks for quiet (secondaryAudioShouldBeSilencedHint) that may be the call, but it may as well
   be the player's own music, which the game plays along with: that holds off the first look until the app has been
   active for 5 minutes of the hold in all, and no longer. Refusals are asked again after 5, 10, 20, then every 30 s.

   token: which interruption holds (0: none); a new one starts everything over. A gap of over a second between
   calls is time the app was not running, so it breaks the 5 s and counts for nothing. */
struct host_audio_hold { int token,asks; uint64_t seen,active_since,active_total,asked; };
static inline int host_audio_hold_ask(struct host_audio_hold *state,uint64_t now,int token,int active,int others) {
    static const uint64_t second=1000000000ull, waits[]={5,10,20,30};
    if(token!=state->token) {
        struct host_audio_hold fresh={.token=token,.seen=now,.active_since=now};
        *state=fresh;
    }
    if(!token)return 0;
    uint64_t step=now-state->seen;
    state->seen=now;
    if(!active || step>second) {state->active_since=now;return 0;}
    state->active_total+=step;
    if(now-state->active_since<5*second || (others && state->active_total<300*second))return 0;
    if(state->asks && now-state->asked<waits[state->asks<4?state->asks-1:3]*second)return 0;
    state->asked=now;state->asks++;
    return 1;
}
