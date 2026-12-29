/* A channel with nothing playing and nothing it can play is idle: the game's
own queue, completion and pause functions against a stream that holds packets
until the test plays or flushes them. */
#include "harness.h"
#define FLOOR(n, floor) ((n)<(floor) ? (floor) : (n))
#define MAX(a, b) ((a)>(b) ? (a) : (b))
#define MIN(a, b) ((a)<(b) ? (a) : (b))
#define cache_base_address unknown1
struct tag_data { long size; void *address; };
enum { HALO_PORT_SOUND_CACHE_SIZE= 1<<18 };
#include "types.inc"
static struct dsound_globals dsound_globals;
static IDirectSoundStream stream;
static char cache[SOUND_CACHE_SIZE];
static char temporary[256];
static struct sound_permutation first, second;
static struct { void *sound; const char *data; long size; } packets[8];
static int packet_count, flushing, refuse, locks, errors;
static long played, played_second;
#define channel_get(i) (&dsound_globals.channels[i])
#define match_vassert(file, line, condition, message) CHECK(condition, message)
#define error(...) ((void)errors++)
#define interrupt_time_error(...) ((void)errors++)
#define dsound_error(...) ((void)errors++)
#define physical_memory_get_sound_cache_base_address() cache
#define sound_cache_sound_hardware_lock(sound) ((void)(sound), (void)locks++)
#define sound_cache_sound_hardware_unlock(sound) ((void)(sound), (void)locks--)
#define dsound_channel_stopped(index) TRUE
#define IDirectSound_CommitDeferredSettings(sound) 0
#define IDirectSoundStream_GetStatus(object, status) (*(status)= 1, 0)
#define IDirectSoundStream_Flush(object) ((void)(flushing= packet_count))
#define IDirectSoundStream_Process(object, packet, output) process(packet)
#define DirectSoundDoWork() complete(flushing, XMEDIAPACKET_STATUS_FLUSHED)
static HRESULT process(XMEDIAPACKET *packet) {
 if (refuse) return -1;
 CHECK(packet->dwMaxSize>0 && packet_count<8, "a packet has samples and room");
 packets[packet_count].sound= packet->pContext;
 packets[packet_count].data= packet->pvBuffer;
 packets[packet_count++].size= (long)packet->dwMaxSize;
 return 0;
}
static void complete(int count, unsigned long status);
/* The callback's Xbox pointer-sized context is cast to a short channel number. */
#pragma clang diagnostic ignored "-Wvoid-pointer-to-int-cast"
#include "under_test.inc"
static void complete(int count, unsigned long status) {
 while (count-->0) {
  void *sound= packets[0].sound;
  if (status==XMEDIAPACKET_STATUS_SUCCESS)
   *(sound==&second ? &played_second : &played)+= packets[0].size;
  memmove(packets, packets+1, sizeof(packets)-sizeof(packets[0])); packet_count--;
  dsound_channel_callback((void *)0, sound, status);
 }
 flushing= 0;
}
static void play_out(void) {
 for (int i= 0; packet_count && i<64; i++) complete(1, XMEDIAPACKET_STATUS_SUCCESS);
}
static void check_idle(const char *why) {
 struct sound_channel *channel= channel_get(0);
 CHECK(!packet_count && !locks, "nothing is left in the stream or locked in the cache");
 CHECK(channel->state==_sound_channel_idle, "%s", why);
 CHECK(channel->packet_count==0, "an idle channel counts no packets");
}
static void sound_set(struct sound_permutation *sound, long offset, long size) {
 sound->cache_base_address= (unsigned long)(cache+offset); sound->samples.size= size;
}
int main(int argc, char **argv) {
 CHECK(argc==2, "case name"); const char *case_name= argv[1];
 struct sound_channel *channel= channel_get(0);
 long packet= MAXIMUM_COMPRESSED_SOUND_PACKET_SIZE;
 dsound_globals.actual_channel_count= 1;
 channel->stream= &stream; channel->type_flags= FLAG(_sound_channel_compressed_bit);
 sound_set(&first, 0, 10*packet); sound_set(&second, 32*packet, 6*packet);
 CASE("plays") {
  dsound_channel_queue_sound(0, &first); play_out();
  CHECK(played==10*packet, "the whole sound played"); check_idle("a finished sound's channel is idle"); return 0;
 }
 CASE("follows") {
  dsound_channel_queue_sound(0, &first); dsound_channel_queue_sound(0, &second); play_out();
  CHECK(played==10*packet && played_second==6*packet, "both sounds played"); check_idle("idle after both"); return 0;
 }
 CASE("paused-at-the-end") {
  sound_set(&first, 0, 2*packet); dsound_channel_queue_sound(0, &first);
  CHECK(channel->playing_permutation==NULL && packet_count, "the last packet is in the stream");
  dsound_set_paused(TRUE); dsound_set_paused(FALSE);
  check_idle("a sound that a resume flushed leaves its channel idle");
  dsound_channel_queue_sound(0, &second); play_out();
  CHECK(played_second==6*packet, "the channel plays the next sound"); check_idle("idle after the next"); return 0;
 }
 CASE("finished-while-paused") {
  sound_set(&first, 0, 2*packet); dsound_channel_queue_sound(0, &first);
  dsound_set_paused(TRUE); play_out(); dsound_set_paused(FALSE);
  check_idle("a sound that finished during the pause leaves its channel idle"); return 0;
 }
 CASE("paused-in-the-middle") {
  dsound_channel_queue_sound(0, &first); complete(1, XMEDIAPACKET_STATUS_SUCCESS);
  dsound_set_paused(TRUE); dsound_set_paused(FALSE);
  CHECK(channel->state==_sound_channel_playing && packet_count==MAXIMUM_SOUND_PACKETS, "a sound in the middle goes on");
  CHECK(packets[0].data==cache+packet, "from where it was");
  play_out(); CHECK(played==10*packet, "to its end"); check_idle("and then is idle"); return 0;
 }
 CASE("one-block") {
  sound_set(&first, 0, SOUND_COMPRESSED_BLOCK_SIZE); dsound_channel_queue_sound(0, &first); play_out();
  CHECK(played==SOUND_COMPRESSED_BLOCK_SIZE, "the block played"); check_idle("a one-block sound ends"); return 0;
 }
 CASE("empty") { sound_set(&first, 0, 0); }
 CASE("refused") { refuse= 1; }
 CASE("not-loaded") { first.cache_base_address= 0; }
 CASE("outside") { sound_set(&first, SOUND_CACHE_SIZE-1, packet); }
 dsound_channel_queue_sound(0, &first);
 check_idle("a sound that cannot start leaves its channel idle");
 refuse= 0; dsound_channel_queue_sound(0, &second); play_out();
 CHECK(played_second==6*packet && !played, "the channel plays the next sound"); check_idle("idle after the next");
 return 0;
}
