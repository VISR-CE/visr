/* Apache-2.0. The Mac apps quit on SIGTERM, SIGINT and SIGHUP (a logout, `kill`, a test harness) the way they do on
   Command-Q. SDL turns SIGINT and SIGTERM into a quit event, but only when something polls its events, which the import
   screens and the AppKit app's modal windows do not: there such a signal was never acted on, and a harness's `kill`
   left the app running. The default action is turned off and a dispatch source per signal delivers it to a handler on
   a queue instead. SDL leaves a signal alone whose handler is not the default, whichever is set first. */
#include "host_quit_signals.h"
#include <signal.h>

int host_quit_signals_install(dispatch_queue_t queue, host_quit_signal_handler handler)
{
	static const int numbers[] = { SIGTERM, SIGINT, SIGHUP };
	static dispatch_source_t sources[sizeof(numbers) / sizeof(numbers[0])];
	dispatch_queue_t watch;
	int watched = 0;

	/* (a queue of its own: the sources are registered while this function waits, whatever the caller's queue does) */
	watch = dispatch_queue_create("quit-signals", DISPATCH_QUEUE_SERIAL);
	for (unsigned i = 0; i < sizeof(numbers) / sizeof(numbers[0]); i++)
	{
		int number = numbers[i];
		dispatch_source_t source;
		dispatch_semaphore_t registered;

		if (sources[i])
		{
			watched++;
			continue;
		}
		source = dispatch_source_create(DISPATCH_SOURCE_TYPE_SIGNAL, (uintptr_t)number, 0, watch);
		if (!source)
			continue;
		registered = dispatch_semaphore_create(0);
		/* Ignored as a signal, so the source sees it and the process is not ended before the handler runs; but only
		   once the kernel has the source. Ignored earlier, a signal in between would reach nobody and be lost: until
		   then it ends the process, which has nothing to save yet. */
		dispatch_source_set_registration_handler(source, ^{
			signal(number, SIG_IGN);
			dispatch_semaphore_signal(registered);
		});
		dispatch_source_set_event_handler(source, ^{ dispatch_async(queue, ^{ handler(number); }); });
		dispatch_resume(source);
		dispatch_semaphore_wait(registered, dispatch_time(DISPATCH_TIME_NOW, NSEC_PER_SEC));
		sources[i] = source;
		watched++;
	}
	return watched == (int)(sizeof(numbers) / sizeof(numbers[0]));
}
