/* SPDX-License-Identifier: Apache-2.0 */
/* The smooth stick turn at the presentation's time (presentation_turn.h) */
#include <math.h>
#include <string.h>

#include "presentation_turn.h"

void presentation_turn_reset(struct presentation_turn *state)
{
	memset(state, 0, sizeof(*state));
}

/* the constant: at once down to the shortest lead, slowly up to it */
static void constant_update(struct presentation_turn *state, double lead, double elapsed)
{
	double shortest;
	int index;

	if (state->buckets == 0)
	{
		state->buckets = 1;
		state->shortest[0] = state->constant = lead;
	}
	else if (state->bucket_ms >= PRESENTATION_TURN_BUCKET_MS)
	{
		state->bucket = (state->bucket + 1) % PRESENTATION_TURN_BUCKETS;
		state->bucket_ms = 0.0;
		if (state->buckets < PRESENTATION_TURN_BUCKETS)
			state->buckets++;
		state->shortest[state->bucket] = lead;
	}
	state->bucket_ms += elapsed;
	if (lead < state->shortest[state->bucket])
		state->shortest[state->bucket] = lead;
	shortest = state->shortest[0];
	for (index = 1; index < state->buckets; index++)
	{
		if (state->shortest[index] < shortest)
			shortest = state->shortest[index];
	}
	state->constant += fmin(shortest - state->constant, PRESENTATION_TURN_RISE * elapsed);
}

static float axis_step(struct presentation_turn_axis *axis, float rate, float span, double elapsed)
{
	float before = fabsf(axis->rate), now = fabsf(rate), turning = rate * span;

	axis->easing *= (float)exp(-elapsed / PRESENTATION_TURN_EASE_MS);
	if (rate * axis->rate < 0.0f || rate * axis->easing < 0.0f)
		axis->easing = 0.0f;
	else if (now < before)
		/* the share of the last extra the rate no longer makes is let go slowly */
		axis->easing += axis->turning * (1.0f - now / before);
	else if (now > before)
		/* a turn taken up again goes on from what was still easing back */
		axis->easing = copysignf(fmaxf(0.0f, fabsf(axis->easing) - (now - before) * span), axis->easing);
	if (fabsf(axis->easing) < 1e-6f)
		axis->easing = 0.0f;
	axis->rate = rate;
	axis->turning = turning;
	return turning + axis->easing;
}

void presentation_turn_step(struct presentation_turn *state, const struct presentation_turn_frame *frame,
	float extra[PRESENTATION_TURN_AXES])
{
	double lead = frame->presentation - frame->clock_read, unknown = frame->presentation - frame->known_until;
	double elapsed = frame->presentation - state->presentation;
	int index, broken = lead <= 0.0 || lead > PRESENTATION_TURN_LEAD_LIMIT_MS || unknown <= 0.0 || unknown > lead;

	/* (a view that was not the player's own meanwhile, a load: nothing to carry on) */
	if (broken || state->buckets == 0 || elapsed <= 0.0 || elapsed > PRESENTATION_TURN_GAP_MS)
	{
		memset(state->axes, 0, sizeof(state->axes));
		elapsed = 0.0;
	}
	if (broken)
	{
		for (index = 0; index < PRESENTATION_TURN_AXES; index++)
			extra[index] = 0.0f;
		return;
	}
	state->presentation = frame->presentation;
	constant_update(state, unknown, elapsed);
	state->span = fmax(0.0, fmin(PRESENTATION_TURN_MAXIMUM_MS, lead - state->constant));
	for (index = 0; index < PRESENTATION_TURN_AXES; index++)
		extra[index] = axis_step(&state->axes[index], frame->rate[index], (float)(state->span / 1000.0), elapsed);
}
