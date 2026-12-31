"""Explicit reproducibility epoch for Apple guest compilation only."""
import re
import subprocess
from pathlib import Path

FIELD = "guest_source_date_epoch"
ENVIRONMENT = "VISR_GUEST_SOURCE_DATE_EPOCH"


def parse_guest_epoch(value: object) -> str:
    if (not isinstance(value, str) or not re.fullmatch(r"[1-9][0-9]{0,11}", value)
            or int(value) > 253402300799):
        raise ValueError("Guest source epoch must be canonical decimal seconds in 1..253402300799")
    return value


def guest_epoch_prefix(value: str | None) -> str:
    return "" if value is None else f"env SOURCE_DATE_EPOCH={parse_guest_epoch(value)} "


def source_commit_epoch(root: Path = Path(".")) -> str | None:
    """When the checked-out commit was made; None outside a git checkout"""
    try:
        found = subprocess.run(["git", "-C", str(root), "log", "--max-count=1", "--format=%ct", "HEAD"],
                               capture_output=True, text=True)
    except OSError:
        return None
    value = found.stdout.strip()
    try:
        return parse_guest_epoch(value) if found.returncode == 0 else None
    except ValueError:
        return None


def reads_build_time(source: Path) -> bool:
    try:
        return re.search(rb"\b__(?:DATE|TIME)__\b", source.read_bytes()) is not None
    except OSError:
        return False  # generated later by the build


def unit_epoch_prefix(source: Path, pinned: str | None, commit_epoch: str | None) -> str:
    """The clock for one unit of a build with no pinned epoch: the commit's, so
    that two checkouts of one commit make the same guest. Only the units that
    print the time get it; in every command it would rebuild the whole guest
    after each commit."""
    if pinned is not None or commit_epoch is None or not reads_build_time(source):
        return ""
    return guest_epoch_prefix(commit_epoch)
