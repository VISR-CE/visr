/* the globals of network_distributed.c, network_aim_assist.c and player_queues_new.c that the code under test
   (distributed_wire_probe.c) uses, declared as those files declare them, with only the members used; included by the
   generated distributed_wire_under_test.inc after the wire's structures */

static struct { unsigned long received; } distributed_statistics;
static struct { unsigned long rejected; } distributed_sync_log;
static struct distributed_client_clock
{
	long latest_tick;
	long window_tick;
} distributed_client_clocks[HALO_PORT_MAXIMUM_NETWORK_MACHINES];
static boolean distributed_handling_stream_message;
static boolean distributed_handling_batch;
static long distributed_host_time = NONE;
static long distributed_stamp_latest = NONE;
static unsigned int distributed_checkpoint_epoch;
static boolean distributed_checkpoint_synchronized;
static boolean distributed_identity_sent;
static boolean client_blocks_mouse;
static word distributed_player_pings[MAXIMUM_TRACKED_PLAYERS];
static long distributed_received_times[MAXIMUM_SENDERS][NUMBER_OF_DISTRIBUTED_MESSAGES];
static struct distributed_client_identity distributed_client_identities[HALO_PORT_MAXIMUM_NETWORK_MACHINES];
static struct
{
	boolean valid;
	long time;
	struct distributed_unit_state state;
	long taken_time;
	long taken_host_time;
} distributed_predictions[MAXIMUM_TRACKED_PLAYERS];

/* (defined after the code under test) */
static word network_objects_entry_size(byte type);
static void distributed_handle_structure_bsp(struct distributed_structure_bsp const *entry);

static struct
{
	boolean valid;
	long update_number;
	struct player_action action;
	unsigned long pending_control_flags;
} update_client_relayed_actions[MAXIMUM_NUMBER_OF_PLAYERS];


static struct
{
	boolean valid;
	real average;
	real deviation;
} distributed_round_trips[HALO_PORT_MAXIMUM_NETWORK_MACHINES];
static struct
{
	boolean valid;
	long tick;
	long received_time;
} update_server_distributed_inputs[MAXIMUM_NUMBER_OF_PLAYERS];
static unsigned long update_server_pending_control_flags[MAXIMUM_NUMBER_OF_PLAYERS];

/* (a player's queue on the host: every player the stand-ins have has one) */
struct update_server_queue_datum { struct player_action current_action; };
static struct { boolean initialized; void *queues; } update_server_globals;
static struct update_server_queue_datum fake_queues[MAXIMUM_NUMBER_OF_PLAYERS];
static void *datum_try_and_get(void *data, long index)
{
	(void)data;
	return &fake_queues[DATUM_INDEX_TO_ABSOLUTE_INDEX(index) % MAXIMUM_NUMBER_OF_PLAYERS];
}
static void distributed_note_input_actions(short player_index, struct player_action const *action)
{
	(void)player_index; (void)action;
}
