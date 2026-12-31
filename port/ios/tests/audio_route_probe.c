#include "host_audio_route.h"
#include "host_audio_stall.h"
#include <assert.h>
#include <stdio.h>

#define S 1000000000ull

int main(void) {
    struct host_audio_route state={0};
    /* the first reading only records */
    assert(!host_audio_route_update(&state,"speaker",48000,2,0,0));
    /* to and from an output that carries a display: reopen */
    assert(host_audio_route_update(&state,"hdmi:monitor",48000,2,1,0));
    /* Stream reopening may itself send a route notification. */
    assert(!host_audio_route_update(&state,"hdmi:monitor",48000,2,1,0));
    assert(host_audio_route_update(&state,"speaker",48000,2,0,0));
    /* headphones or Bluetooth at the same format: iOS moves the running queue */
    assert(!host_audio_route_update(&state,"headphones",48000,2,0,0));
    assert(!host_audio_route_update(&state,"bluetooth:airpods",48000,2,0,0));
    /* a rate or channel change always reopens */
    assert(host_audio_route_update(&state,"bluetooth:airpods",44100,2,0,0));
    assert(host_audio_route_update(&state,"bluetooth:airpods",44100,1,0,0));
    assert(host_audio_route_update(&state,"speaker",44100,1,0,1));
    assert(!host_audio_route_update(&state,"",0,0,0,0));
    assert(!host_audio_route_update(&state,"speaker",44100,1,0,0));
    /* a recovery seen while the route could not be read carries over to the next reading */
    assert(!host_audio_route_update(&state,"",0,0,0,1));
    assert(host_audio_route_update(&state,"speaker",44100,1,0,0));
    assert(!host_audio_route_update(&state,"speaker",44100,1,0,0));
    puts("PASS: external-output route switches, format changes, interruption recovery, headphones and Bluetooth left running");

    struct host_audio_stall stall={0};
    /* a system interruption never reopens, however long the device has been silent */
    for(uint64_t t=0;t<120*S;t+=S/4)assert(!host_audio_stall_due(&stall,t,1,1));
    /* reopens at once, then after 3, 6 and 12 s, then every 30 s */
    uint64_t t=200*S,last=0,expected[]={0,3,6,12,30,30,30};
    int seen=0;
    for(uint64_t now=t;now<t+200*S && seen<7;now+=S/4)
        if(host_audio_stall_due(&stall,now,0,1)) {
            if(seen)assert(now-last==expected[seen]*S);
            last=now;seen++;
        }
    assert(seen==7);
    /* callbacks back: the waits start over */
    assert(!host_audio_stall_due(&stall,last+S,0,0));
    assert(host_audio_stall_due(&stall,last+2*S,0,1));
    assert(!host_audio_stall_due(&stall,last+3*S,0,1));
    /* an interruption in the middle starts them over too */
    assert(!host_audio_stall_due(&stall,last+4*S,1,1));
    assert(host_audio_stall_due(&stall,last+5*S,0,1));
    puts("PASS: stall reopens wait 0, 3, 6, 12, then 30 s; none during an interruption; waits restart after recovery");

    int interrupted=0,recover=0;
    /* a call begins: held, no reopen; it ends: released, reopen */
    host_audio_interruption(1,0,&interrupted,&recover);
    assert(interrupted && !recover);
    host_audio_interruption(0,0,&interrupted,&recover);
    assert(!interrupted && recover);
    /* AirPods or a cable dropped: no hold, reopen on the speaker */
    interrupted=recover=0;
    host_audio_interruption(1,1,&interrupted,&recover);
    assert(!interrupted && recover);
    /* a disconnect during a call keeps the call's hold and does not reopen under it */
    interrupted=1;recover=0;
    host_audio_interruption(1,1,&interrupted,&recover);
    assert(interrupted && !recover);
    puts("PASS: interruptions hold the stall check until their end; route disconnects reopen without holding it");

    /* An interruption that began and whose end never comes (the class: a flag only a notice clears needs a second
       way out). The game polls 4 times a second, as host_external.m does. The first look comes 5 s after the app
       is active, then 5, 10, 20 and every 30 s after each refusal. */
    struct host_audio_hold hold={0};
    uint64_t now=1000*S,asked[8];
    int asks=0;
    interrupted=recover=0;
    assert(!host_audio_hold_ask(&hold,now,0,1,0));
    host_audio_interruption(1,0,&interrupted,&recover);
    assert(interrupted);
    uint64_t began=now;
    for(;asks<6;now+=S/4)
        if(host_audio_hold_ask(&hold,now,1,1,0))asked[asks++]=now;
    assert(asked[0]-began==5*S && asked[1]-asked[0]==5*S && asked[2]-asked[1]==10*S && asked[3]-asked[2]==20*S);
    assert(asked[4]-asked[3]==30*S && asked[5]-asked[4]==30*S);
    /* let go: the stall check reopens a device that is still stopped */
    struct host_audio_stall after={0};
    assert(!host_audio_stall_due(&after,now,1,1) && host_audio_stall_due(&after,now,0,1));

    /* in and out of Control Center, or a moment in the game during a call: never 5 s in one go, so no look */
    hold=(struct host_audio_hold){0};
    for(uint64_t t=0;t<600*S;t+=S/4)assert(!host_audio_hold_ask(&hold,now+t,2,(t/S)%6<4,0));
    now+=600*S;
    /* suspended for an hour with no poll seeing it: the 5 s start on the return */
    now+=3600*S;began=now;
    while(!host_audio_hold_ask(&hold,now,2,1,0))now+=S/4;
    assert(now-began==5*S);

    /* a call, or the player's own music, asks for quiet: no look for 5 active minutes, then one all the same,
       though Control Center came and went every minute */
    hold=(struct host_audio_hold){0};
    began=now;
    uint64_t active=0;
    for(;!host_audio_hold_ask(&hold,now,3,(now-began)/S%60<55,1);now+=S/4) {
        if((now-began)/S%60<55)active+=S/4;
        assert(now-began<400*S);
    }
    assert(active>=300*S && active<310*S);
    /* it stops asking for quiet: a look at once */
    hold=(struct host_audio_hold){0};
    for(uint64_t t=0;t<60*S;t+=S/4,now+=S/4)assert(!host_audio_hold_ask(&hold,now,4,1,1));
    assert(host_audio_hold_ask(&hold,now,4,1,0));
    /* the next call starts over */
    assert(!host_audio_hold_ask(&hold,now+=S/4,5,1,0));
    assert(!host_audio_hold_ask(&hold,now+=S/4,5,1,0));
    puts("PASS: an interruption with no end is looked at after 5 active seconds, or 5 minutes under another app's sound");

    /* A device that would not open. step: a poll every quarter second; the arguments are as the rule names them. */
    struct host_audio_open opening={0};
    int returns=0;
#define POLL(interrupted,active,others,changed) \
    host_audio_open_due(&opening,now+=S/4,1,interrupted,active,others,changed,returns)
    /* nothing refused: never */
    for(int i=0;i<1000;i++)assert(!host_audio_open_due(&opening,now+=S/4,0,0,1,0,1,returns));
    /* no reason: once a minute, not sooner */
    for(int tries=0;tries<3;tries++) {
        uint64_t since=now;
        while(!POLL(0,1,0,0))assert(now-since<61*S);
        assert(now-since>=60*S);
    }
    /* a route change and a return to the foreground are each one try, at once */
    assert(POLL(0,1,0,1));assert(!POLL(0,1,0,0));
    returns++;assert(POLL(0,1,0,0));assert(!POLL(0,1,0,0));
    assert(!POLL(0,0,0,0));assert(POLL(0,1,0,0));assert(!POLL(0,1,0,0));
    /* a route change behind the app switcher waits for the game */
    for(int i=0;i<400;i++)assert(!POLL(0,0,0,i==0));
    assert(POLL(0,1,0,0));assert(!POLL(0,1,0,0));
    puts("PASS: a refused open is tried again for a route change or a return, else once a minute");
    /* a call the player takes with the game in front, however long: no try; its end is one */
    for(int i=0;i<4*600;i++)assert(!POLL(1,1,i%2,i==40));
    assert(POLL(0,1,0,0));assert(!POLL(0,1,0,0));
    /* the call ends and the other app's music comes back: it keeps the output ... */
    for(int i=0;i<4*600;i++)assert(!POLL(1,1,1,0));
    for(int i=0;i<4*200;i++)assert(!POLL(0,1,1,i==40));
    /* ... until the player comes back to the game */
    assert(!POLL(0,0,1,0));assert(POLL(0,1,1,0));assert(!POLL(0,1,1,0));
    /* a return early in a call is not one after it; a return just before the end's notice is */
    assert(!POLL(1,0,1,0));
    for(int i=0;i<4*20;i++)assert(!POLL(1,1,1,0));
    for(int i=0;i<4*20;i++)assert(!POLL(0,1,1,0));
    assert(!POLL(1,0,1,0));assert(!POLL(1,1,1,0));assert(POLL(0,1,1,0));
    /* ... or until the game's own sound is due: 5 active minutes after the call, time away not counted */
    assert(!POLL(1,1,1,0));
    uint64_t ended=now;
    while(!POLL(0,1,1,0))assert(now-ended<=301*S);
    assert(now-ended>=300*S);
    puts("PASS: a refused open waits for a call's end, and for the player or 5 minutes under another app's sound");
    /* a call that ends without notice: the hold waited out the other app's sound, so one try follows at once */
    for(int i=0;i<4*30;i++)assert(!POLL(1,1,1,0));
    host_audio_open_hold_over(&opening);
    assert(POLL(0,1,1,0));assert(!POLL(0,1,1,0));
    puts("PASS: a hold let go without the system's notice is one try, with no second wait");
#undef POLL
}
