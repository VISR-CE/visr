"""Making and deleting a saved game's folder, cut short at any step, never costs the player a name or a saved game.

The class of bug: a step list with no way back. A folder is made, named and filled, and deleted a file at a time; an app
that ends in between left a folder no list shows, whose name the game refused for good, or one that held a campaign's
saved game and no profile to reach it by. The real folder functions of port/linux/src/xbox_xapi.c run here on real
files, and the app ends at each of their changes to the disk."""
import os
from pathlib import Path
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from probekit import cc  # noqa: E402
from probekit import source as probe_source  # noqa: E402

FUNCTIONS = ("save_name_hash", "save_directory_for", "save_read_name", "save_file_is_blank",
             "save_files_are_same", "save_folder_is_spare", "halo_save_folder_holds_nothing", "save_write_name", "XCreateSaveGame", "save_delete_pass", "delete_tree",
             "XDeleteSaveGame")

PROBE = r"""
#include <assert.h>
#include <dirent.h>
#include <fcntl.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <strings.h>
#include <sys/stat.h>
#include <unistd.h>
#define WINAPI
#define TRUE 1
#define FALSE 0
#define MAX_PATH 260
#define GENERIC_READ 1
#define GENERIC_WRITE 2
#define CREATE_NEW 1
#define CREATE_ALWAYS 2
#define OPEN_EXISTING 3
#define ERROR_SUCCESS 0
#define ERROR_FILE_NOT_FOUND 2
#define ERROR_PATH_NOT_FOUND 3
#define ERROR_ACCESS_DENIED 5
#define ERROR_DISK_FULL 112
#define ERROR_INSUFFICIENT_BUFFER 122
#define ERROR_ALREADY_EXISTS 183
#define FILE_ATTRIBUTE_DIRECTORY 16
#define SAVE_DATA_DIRECTORY "UDATA"
#define SAVE_META_FILE "SaveMeta.xbx"
#define _stricmp strcasecmp
#define INVALID_HANDLE_VALUE ((HANDLE)(intptr_t)-1)
#define wcslen wide_length
typedef int BOOL; typedef unsigned int DWORD, UINT; typedef void *HANDLE; typedef char *LPSTR; typedef const char *LPCSTR;
typedef unsigned short WCHAR; typedef const WCHAR *LPCWSTR;
typedef struct { DWORD dwFileAttributes; char cFileName[260]; } WIN32_FIND_DATAA;
static DIR *finds[4]; static char find_paths[4][1024];
static int changes, end_at = -1, disk_full;
/* a change to the disk: the app ends just before the one numbered end_at */
static void change(void) { if (changes++ == end_at) _exit(9); }
static size_t wide_length(const WCHAR *text) { size_t n = 0; while (text[n]) n++; return n; }
static const char *host(const char *path)
{
	static char text[1024]; size_t n;
	snprintf(text, sizeof(text), "%s", path);
	for (n = 0; text[n]; n++) if (text[n] == '\\') text[n] = '/';
	return text;
}
static DWORD last_error;
static DWORD GetLastError(void) { return last_error; }
static DWORD GetFileAttributesA(const char *path) { struct stat st; return stat(host(path), &st) ? (DWORD)-1 : S_ISDIR(st.st_mode) ? 16 : 0; }
static BOOL CreateDirectoryA(const char *path, void *security) { (void)security; change(); return mkdir(host(path), 0755) == 0; }
static BOOL RemoveDirectoryA(const char *path) { change(); return rmdir(host(path)) == 0; }
static BOOL DeleteFileA(const char *path) { change(); return unlink(host(path)) == 0; }
static HANDLE CreateFileA(const char *path, DWORD access, int share, void *security, DWORD how, int flags, void *template_file)
{
	int file;
	(void)share; (void)security; (void)flags; (void)template_file;
	if (access == GENERIC_WRITE) change();
	file = open(host(path), access == GENERIC_WRITE ? O_WRONLY | O_CREAT | O_TRUNC : O_RDONLY, 0644);
	(void)how;
	return file < 0 ? INVALID_HANDLE_VALUE : (HANDLE)(intptr_t)(file + 100);
}
static BOOL ReadFile(HANDLE handle, void *data, DWORD size, DWORD *count, void *overlapped)
{
	ssize_t got = read((int)(intptr_t)handle - 100, data, size);
	(void)overlapped; *count = got < 0 ? 0 : (DWORD)got; return got >= 0;
}
static BOOL WriteFile(HANDLE handle, const void *data, DWORD size, DWORD *count, void *overlapped)
{
	(void)overlapped; change(); *count = 0;
	if (disk_full) return FALSE;
	*count = (DWORD)write((int)(intptr_t)handle - 100, data, size); return TRUE;
}
static BOOL CloseHandle(HANDLE handle)
{
	int index = (int)(intptr_t)handle - 1;
	if (index >= 4) return close((int)(intptr_t)handle - 100) == 0;
	closedir(finds[index]); finds[index] = NULL; return TRUE;
}
static BOOL FindNextFileA(HANDLE handle, WIN32_FIND_DATAA *data)
{
	int index = (int)(intptr_t)handle - 1; char path[1400]; struct dirent *entry;
	do entry = readdir(finds[index]); while (entry && (!strcmp(entry->d_name, ".") || !strcmp(entry->d_name, "..")));
	if (!entry) return FALSE;
	snprintf(path, sizeof(path), "%s%s", find_paths[index], entry->d_name);
	data->dwFileAttributes = GetFileAttributesA(path); snprintf(data->cFileName, sizeof(data->cFileName), "%s", entry->d_name);
	return TRUE;
}
static HANDLE FindFirstFileA(const char *pattern, WIN32_FIND_DATAA *data)
{
	int index = 0;
	while (finds[index]) assert(++index < 4);
	snprintf(find_paths[index], sizeof(find_paths[index]), "%.*s", (int)strlen(host(pattern)) - 1, host(pattern));
	finds[index] = opendir(find_paths[index]);
	last_error = 5;
	if (!finds[index]) return INVALID_HANDLE_VALUE;
	if (FindNextFileA((HANDLE)(intptr_t)(index + 1), data)) return (HANDLE)(intptr_t)(index + 1);
	closedir(finds[index]); finds[index] = NULL; last_error = ERROR_FILE_NOT_FOUND; return INVALID_HANDLE_VALUE;
}
/* fake: the one writer of the saves' files: a temporary file elsewhere, then its name in place, or nothing */
unsigned char saved_game_persist_replace_file(const char *path, const void *data, long size)
{
	int file; ssize_t written;
	change();
	if (disk_full) return 0;
	file = open("temporary", O_WRONLY | O_CREAT | O_TRUNC, 0644);
	written = write(file, data, (size_t)size); close(file);
	change();
	return written == size && rename("temporary", host(path)) == 0;
}
static BOOL delete_tree(const char *xbox_directory);
"""

MAIN = r"""
int main(int argc, char **argv)
{
	static const WCHAR name[] = { 'P', 'a', 't', 0 };
	char directory[MAX_PATH] = ""; WCHAR read_name[128];
	DWORD result = 0;
	assert(argc == 4 && !chdir(argv[1]));
	end_at = atoi(argv[3]);
	disk_full = !strcmp(argv[2], "full");
	if (!strcmp(argv[2], "delete")) result = XDeleteSaveGame("u\\", name);
	else result = XCreateSaveGame("u\\", name, CREATE_NEW, 0, directory, sizeof(directory));
	save_directory_for("u\\", name, directory, sizeof(directory));
	if (!save_read_name(directory, read_name, 128)) read_name[0] = 0;
	printf("%u %d %d %s", result, changes, !memcmp(read_name, name, sizeof(name)), host(directory));
	return 0;
}
"""


@pytest.fixture(scope="module")
def probe(tmp_path_factory):
    folder = tmp_path_factory.mktemp("save-folder")
    text = (ROOT / "port/linux/src/xbox_xapi.c").read_text()
    source = folder / "probe.c"
    functions = [probe_source.function_in(text, name) for name in FUNCTIONS if probe_source.defined_in(text, name)]
    source.write_text(PROBE + "enum { SAVE_DELETE_PASSES = 3 };\n" + "\n".join(functions) + MAIN)
    assert cc.available(), "clang is required for the save folder test"
    return cc.build([source], output=folder / "probe", std="gnu11",
                    relaxed=["unused-function", "unused-variable", "unused-parameter", "sign-compare"])


def run(probe, root, what, end_at=-1):
    """(result, changes, named) of one call, or None when the app ended in it"""
    result = subprocess.run([str(probe), str(root), what, str(end_at)], capture_output=True, text=True)
    if result.returncode == 9:
        return None
    assert result.returncode == 0, result.stderr
    return tuple(int(word) for word in result.stdout.split()[:3])


def folder_of(root):
    folders = list((root / "u/UDATA").iterdir())
    assert len(folders) <= 1
    return folders[0] if folders else None


PROFILE_FILES = {"blam.sav": b"the profile", "savegame.bin": b"the campaign", "savegame.bin.old": b"an older one",
                 ".hidden": b"x"}


def test_a_name_is_free_again_wherever_its_folders_making_was_cut_short(probe, tmp_path):
    (tmp_path / "whole").mkdir()
    done = run(probe, tmp_path / "whole", "create")
    assert done[0] == 0 and done[2] == 1
    for end_at in range(done[1]):
        root = tmp_path / str(end_at)
        root.mkdir()
        assert run(probe, root, "create", end_at) is None
        assert run(probe, root, "create")[::2] == (0, 1), f"the name stays taken after an end at change {end_at}"


def test_a_name_in_use_is_refused(probe, tmp_path):
    assert run(probe, tmp_path, "create")[0] == 0
    (folder_of(tmp_path) / "savegame.bin").write_bytes(bytes(40000) + b"\1")
    assert run(probe, tmp_path, "create")[0] == 183
    assert (folder_of(tmp_path) / "savegame.bin").read_bytes() == bytes(40000) + b"\1"


@pytest.mark.skipif(os.name == "nt" or os.geteuid() == 0, reason="nothing is unreadable to this user")
def test_a_folder_that_cannot_be_listed_is_taken_to_hold_something(probe, tmp_path):
    assert run(probe, tmp_path, "create")[0] == 0
    folder = folder_of(tmp_path)
    folder.chmod(0o300)
    try:
        assert run(probe, tmp_path, "create")[0] == 183
    finally:
        folder.chmod(0o755)


def test_a_folder_whose_name_cannot_be_written_is_not_left_behind(probe, tmp_path):
    assert run(probe, tmp_path, "full")[0] == 112
    assert folder_of(tmp_path) is None


def test_a_delete_cut_short_leaves_a_listed_profile_or_nothing(probe, tmp_path):
    def full(name):
        root = tmp_path / name
        root.mkdir()
        run(probe, root, "create")
        for file, data in PROFILE_FILES.items():
            (folder_of(root) / file).write_bytes(data)
        return root

    root = full("whole")
    done = run(probe, root, "delete")
    assert done[0] == 0 and folder_of(root) is None and done[1] == len(PROFILE_FILES) + 2
    for end_at in range(done[1]):
        root = full(str(end_at))
        assert run(probe, root, "delete", end_at) is None
        left = {path.name for path in folder_of(root).iterdir()}
        assert {"blam.sav", "SaveMeta.xbx"} <= left or left <= {"SaveMeta.xbx"}, left
