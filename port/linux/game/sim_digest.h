/*
SIM_DIGEST.H

Fields the simulation's digest leaves out (debug.sim_digest, sim_digest.c). A
row is the only way to accept a difference between two runs, so each says what
kind of field it is and why nothing the players see can follow from it. The
offsets come from the real structs; a struct only its own source file knows
has its rows there.
*/

#ifndef __SIM_DIGEST_H
#define __SIM_DIGEST_H

enum
{
	/* state that nothing outside one query reads */
	_sim_digest_scratch,
	/* an address of code or data, which moves from one build to another */
	_sim_digest_address,
	/* follows real time, known and tracked */
	_sim_digest_timing,

	NUMBER_OF_SIM_DIGEST_KINDS,
};

struct sim_digest_exclusion
{
	/* the game state's allocation, as it was named when it was made */
	const char *allocation;
	/* for an object of the objects' memory pool, the types that have the field (FLAG(type)); else 0 */
	unsigned long object_types;
	long offset;
	long size;
	short kind;
	const char *reason;
};

/* a field of a struct: its offset and its size */
#define SIM_DIGEST_FIELD(type, field) offsetof(type, field), sizeof(((type *)0)->field)

/* rows kept beside a struct that only its source file knows, each list ended by a row with no allocation */
extern const struct sim_digest_exclusion hs_thread_sim_digest_exclusions[];

void sim_digest_tick(
	void);

#endif /* __SIM_DIGEST_H */
