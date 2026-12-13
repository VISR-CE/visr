/* What Direct Link's screen does next (menu_functions.c's code_screen_*), decided from what the player and the
network have told it. Pure, so port/ios/tests/direct_link_probe.c runs it without the game. */
#ifndef HALO_DIRECT_LINK_H
#define HALO_DIRECT_LINK_H

/* p2p.h's P2P_JOIN_* stages this reads, as numbers so the header needs no p2p headers */
enum
{
	HALO_DIRECT_LINK_STAGE_NONE = 0,
	HALO_DIRECT_LINK_STAGE_FIRST_FAILURE = 5 /* P2P_JOIN_NO_SERVER: from here on, what went wrong */
};

enum halo_direct_link_step
{
	HALO_DIRECT_LINK_ASK,        /* no code sent yet: the field and its help */
	HALO_DIRECT_LINK_WAIT,       /* connecting: the status line says how it goes */
	HALO_DIRECT_LINK_FAILED,     /* the join gave up, or went wrong: the status line says what, and a new code retries */
	HALO_DIRECT_LINK_BLOCKED,    /* the host's game is here but cannot be joined (another version): the status says why */
	HALO_DIRECT_LINK_JOIN,       /* the host's game is here and joinable: join it at once */
	HALO_DIRECT_LINK_UNDER_WAY   /* the host's game is here and already under way: its lobby opens first */
};

/* sent: a code or link was accepted on this screen (or an invite was taken); stage, over: p2p_join_status's;
have_game: the host's game is among the client's games; compatible and in_progress describe that game */
static inline enum halo_direct_link_step halo_direct_link_step(int sent, int stage, int over, int have_game,
	int compatible, int in_progress)
{
	if (!sent)
		return HALO_DIRECT_LINK_ASK;
	if (have_game)
	{
		if (!compatible)
			return HALO_DIRECT_LINK_BLOCKED;
		return in_progress ? HALO_DIRECT_LINK_UNDER_WAY : HALO_DIRECT_LINK_JOIN;
	}
	if (stage >= HALO_DIRECT_LINK_STAGE_FIRST_FAILURE || over)
		return HALO_DIRECT_LINK_FAILED;
	return HALO_DIRECT_LINK_WAIT;
}

#endif
