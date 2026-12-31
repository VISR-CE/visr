"""Read a log the game wrote.

The game marks each private value it logs (a path, a map's name, a player's name:
port/runtime/include/host_log_private.h), so a log a player sends can leave them out. The tools here read
the logs of our own runs and want the value alone.
"""

import re

MARKED = re.compile(r"\[private (.*?)\x1f\]")


def unmarked(text):
    """text with each marked value bare; an older build's log has no marks and is unchanged"""
    return MARKED.sub(r"\1", text)
