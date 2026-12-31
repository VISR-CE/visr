#!/usr/bin/env python3
"""An error's private values are marked in debug.txt and plain in the console and the message box.

The probe runs the real `error` of `source/cseries/errors.c`, with the file, the console and the clock replaced.
"""
import subprocess
from pathlib import Path

from probe_timeouts import PROBE_RUN_SECONDS
from probekit import cc, source

SOURCE = "source/cseries/errors.c"
ROOT = Path(__file__).resolve().parent.parent

PRELUDE = r'''
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "host_log_private.h"
#define TRUE 1
#define FALSE 0
#define NUMBEROF(array) ((short)(sizeof(array) / sizeof((array)[0])))
#define ERROR_MESSAGE_BUFFER_MAXIMUM_SIZE 2048
#define match_assert(file, line, condition) do { if (!(condition)) exit(3); } while (0)
#define csstrcat strcat
#define csstrlen strlen
#define csstrcpy strcpy
#define csstrncpy strncpy
#define csmemmove memmove
#define terminal_shows(kind) TRUE
#define system_milliseconds() 0
#define system_exit exit
typedef unsigned char boolean;
enum { _error_immediate, _error_delayed, _error_silent, _error_log, NUMBER_OF_ERROR_MESSAGE_PRIORITIES };
enum { _terminal_message_serious, _terminal_message_chatter };
static void *global_real_argb_white;
static struct { long last_error_time, error_count; } bss_0031df2c;
static struct
{
    boolean recursion_lock, delayed, overflow_suppression;
    short message_buffer_size;
    char message_buffer[ERROR_MESSAGE_BUFFER_MAXIMUM_SIZE];
} error_globals;
static void write_to_error_file(char *string, boolean stamp) { (void)stamp; printf("file %s", string); }
static void terminal_printf(void *color, const char *format, ...)
{
    va_list arguments;

    (void)color;
    printf("console ");
    va_start(arguments, format);
    vprintf(format, arguments);
    va_end(arguments);
}
'''

MAIN = r'''
int main(void)
{
    error(_error_silent, "no map " HOST_LOG_PRIVATE " in " HOST_LOG_PRIVATE " (%d)", "my [first] map", "/maps", 7);
    printf("box %s", error_globals.message_buffer);
    return 0;
}
'''


def test_the_screen_shows_the_value_without_its_marks(tmp_path):
    code = "\n".join([PRELUDE, *(source.function(SOURCE, name) for name in ("remove_private_marks", "error")), MAIN])
    probe, program = tmp_path / "probe.c", tmp_path / "probe"
    probe.write_text(code)
    cc.build([probe], output=program, includes=[ROOT / "port/runtime/include"])
    lines = subprocess.run([program], check=True, capture_output=True, text=True,
                           timeout=PROBE_RUN_SECONDS).stdout.splitlines()
    shown = "no map my [first] map in /maps (7)"
    assert [line for line in lines if line] == [
        "file no map [private my [first] map\x1f] in [private /maps\x1f] (7)", f"console {shown}", f"box {shown}"]
