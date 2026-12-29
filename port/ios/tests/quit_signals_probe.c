/* Apache-2.0. The Mac apps' quit signals (port/ios/host/host_quit_signals.c): SIGTERM, SIGINT and SIGHUP reach the
   handler on its queue, and the process is not ended by them. */
#include "test_wait.h"
#include "host_quit_signals.h"
#include <assert.h>
#include <pthread.h>
#include <signal.h>
#include <stdio.h>
#include <sys/wait.h>
#include <unistd.h>

static dispatch_semaphore_t received;
static volatile int last;

static void handler(int number)
{
	last = number;
	dispatch_semaphore_signal(received);
}

/* sends SIGTERM the moment it no longer ends the process */
static void *signal_once_ignored(void *unused)
{
	struct sigaction action;

	(void)unused;
	do
		sigaction(SIGTERM, NULL, &action);
	while (action.sa_handler != SIG_IGN);
	kill(getpid(), SIGTERM);
	return NULL;
}

/* Every signal is either taken by the handler or ends the process; none is ignored without reaching the handler. Each
   round is a fresh process, because a process installs once. */
static void no_signal_lost_during_install(void)
{
	enum { ROUNDS = 200 };

	for (int round = 0; round < ROUNDS; round++)
	{
		pid_t child = fork();
		int status;

		assert(child >= 0);
		if (!child)
		{
			pthread_t sender;

			alarm(TEST_WAIT_WATCHDOG_SECONDS);
			received = dispatch_semaphore_create(0);
			assert(!pthread_create(&sender, NULL, signal_once_ignored, NULL));
			assert(host_quit_signals_install(dispatch_queue_create("quit-signals-probe", DISPATCH_QUEUE_SERIAL), handler));
			assert(!pthread_join(sender, NULL));
			_exit(dispatch_semaphore_wait(received, TEST_WAIT_SEMAPHORE_TIMEOUT) ? 1 : 0);
		}
		assert(waitpid(child, &status, 0) == child);
		assert(WIFEXITED(status) && !WEXITSTATUS(status));
	}
}

int main(void)
{
	static const int numbers[] = { SIGTERM, SIGINT, SIGHUP };
	dispatch_queue_t queue;

	no_signal_lost_during_install();   /* (first: it forks, and dispatch has not been used yet) */
	queue = dispatch_queue_create("quit-signals-probe", DISPATCH_QUEUE_SERIAL);

	received = dispatch_semaphore_create(0);
	assert(host_quit_signals_install(queue, handler));
	assert(host_quit_signals_install(queue, handler));   /* (a second install keeps the first) */
	/* (no pause here: install returns with every source registered, so a signal right after it is not lost) */
	for (unsigned i = 0; i < sizeof(numbers) / sizeof(numbers[0]); i++)
	{
		last = 0;
		kill(getpid(), numbers[i]);
		assert(!dispatch_semaphore_wait(received, TEST_WAIT_SEMAPHORE_TIMEOUT));
		assert(last == numbers[i]);
	}
	puts("quit_signals_probe: ok");
	return 0;
}
