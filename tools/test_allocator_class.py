"""The game's free must never meet memory that did not come from the game's allocator, nor NULL.

Bug class: `cseries.h` maps `malloc`, `free` and `realloc` to the game's allocator, which checks a signature
on free. Memory from the C library's `calloc` or `strdup`, or a NULL pointer, halted there ("Signature is
incorrect"). The class is closed three ways, each checked here:
  1. cseries.h maps calloc, strdup, _strdup and strndup to the game's versions;
  2. no file that sees those mappings uses an allocator the header cannot map (asprintf, getline, ...);
  3. the game's free takes NULL, and the mapped functions allocate through the game's malloc (a real-heap probe).

Known limit: the lint reads names, per file. It cannot follow a pointer allocated in a file on the C library's
allocator (most of port/linux/src, port/runtime, and map_share*.c) and freed in a file on the game's, or the
reverse; only the signature check at run time catches that. Every such free in the mapped port files was read
and pairs with an allocation in its own file (Dec 1).
"""
import re
import pytest
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
from probekit import cc  # noqa: E402
from probekit import source as probe_source  # noqa: E402

MAPPED = ("malloc", "free", "realloc", "calloc", "strdup", "_strdup", "strndup")
# Allocating libc calls whose result a file would free with the game's free, or hand to a caller that does.
BANNED = re.compile(r"\b(asprintf|vasprintf|getline|getdelim|wcsdup|reallocf|posix_memalign|aligned_alloc|valloc|"
                    r"memalign|pvalloc|reallocarray|malloc_zone_\w+|open_memstream|fmemopen|scandir|backtrace_symbols|"
                    r"tempnam|get_current_dir_name|canonicalize_file_name|"
                    r"SDL_strdup|SDL_malloc|SDL_calloc|SDL_realloc|SDL_GetBasePath|SDL_GetPrefPath|"
                    r"SDL_GetClipboardText|SDL_LoadFile|SDL_LoadWAV\w*|SDL_iconv_string|SDL_GetCurrentDirectory|"
                    r"SDL_GetDisplays|SDL_GetGamepads|SDL_GetJoysticks|SDL_GetKeyboards|SDL_GetMice|"
                    r"stbi_load\w*|stbi_write_\w*_to_mem|png_malloc)\s*\(")
# These allocate only for a NULL buffer argument; a call is read whole, across its lines.
NULL_BUFFER = re.compile(r"\brealpath\s*\([^;]*?,\s*(\(\s*[\w\s]+\*\s*\)\s*)?(NULL|0)\s*\)|\b(getcwd|getwd)\s*\(\s*(NULL|0)\s*[,)]", re.S)
# The library's free handed over as a callback or stored, where the game's `free` macro would not apply.
BARE_FREE = re.compile(r"[(,=]\s*&?\s*(free|SDL_free)\s*[),;]")
INCLUDE = re.compile(r'^\s*#\s*include\s+"([^"]+)"', re.M)
SOURCE_SUFFIXES = (".c", ".m", ".mm", ".cpp")
DEBUG_MEMORY = "source/cseries/debug_memory.c"
SKIP = ("third_party", "/.git/", "port/ios/tests/menu_patch/")


def repository_files():
    files = {}
    for path in list((ROOT / "port").rglob("*")) + list((ROOT / "source").rglob("*")):
        text = str(path)
        if path.suffix in SOURCE_SUFFIXES + (".h",) and not any(part in text for part in SKIP):
            files.setdefault(path.name, []).append(path)
    return files


def mapped_files():
    """(the source files whose includes reach source/cseries/cseries.h, those and the headers they include, the
    set of every file that reaches cseries.h); by file name, which over-approximates."""
    files = repository_files()
    memo = {}

    def reaches(path):
        if path in memo:
            return memo[path]
        memo[path] = False
        names = [Path(name).name for name in INCLUDE.findall(path.read_text(errors="ignore"))]
        memo[path] = "cseries.h" in names or any(reaches(other) for name in names for other in files.get(name, []))
        return memo[path]

    seeing = {path for paths in files.values() for path in paths if path.suffix in SOURCE_SUFFIXES and reaches(path)}
    scanned, pending = set(seeing), list(seeing)
    while pending:  # the headers those files include are compiled with the mappings too
        for name in INCLUDE.findall(pending.pop().read_text(errors="ignore")):
            for other in files.get(Path(name).name, []):
                if other not in scanned:
                    scanned.add(other)
                    pending.append(other)
    return sorted(seeing), sorted(scanned), {path for path, reached in memo.items() if reached}


def files_seeing_the_mappings():
    return mapped_files()[0]


def test_header_maps_the_allocators():
    header = probe_source.read("source/cseries/cseries.h")
    for name in MAPPED:
        assert re.search(rf"^#\s*define\s+{name}\s*\(", header, re.M), f"cseries.h does not map {name} to the game's allocator"


def test_a_file_on_the_c_library_allocator_leaves_the_game_allocator_whole():
    """A file that #undefs some of the mapped names but not all pairs a game allocation with a C library free; the
    undefs come from libc_allocator.h, included after cseries.h (before it they undo nothing), in a source file."""
    _, scanned, reaching = mapped_files()
    files = repository_files()
    bad = []
    for path in scanned:
        if path.name in ("cseries.h", "libc_allocator.h"):
            continue
        name = str(path.relative_to(ROOT))
        text = probe_source.mask(path.read_text(errors="ignore"), strings=False)
        undone = {macro for macro in MAPPED if re.search(rf"^\s*#\s*undef\s+{macro}\b", text, re.M)}
        shared = re.search(r'^\s*#\s*include\s+"([^"]*/)?libc_allocator\.h"', text, re.M)
        if path.suffix == ".h" and (undone or shared):
            bad.append(f"{name}: a header removes the mappings for every file that includes it")
        elif shared:
            earlier = [m for m in INCLUDE.finditer(text) if m.start() < shared.start() and (
                Path(m.group(1)).name == "cseries.h" or any(other in reaching for other in files.get(Path(m.group(1)).name, [])))]
            if not earlier:
                bad.append(f"{name}: includes libc_allocator.h before anything that includes cseries.h")
        elif undone and undone != set(MAPPED):
            bad.append(f"{name}: undefines {sorted(undone)}; include libc_allocator.h")
    assert not bad, "\n".join(bad)


LIBTIFF = "source/bitmaps/libtiff"


LIBTIFF_USERS = sorted(path.name for path in (ROOT / LIBTIFF).glob("*.c")
                       if re.search(r"\bdebug_(malloc|realloc|free)\b", path.read_text(errors="ignore")))


def game_heap_prototypes():
    """What a libtiff file that includes the game's cseries.h gets from it: the header's own prototypes."""
    game = probe_source.read("source/cseries/cseries.h")
    return "".join(re.search(rf"^[\w ]+\**{name}\([^;{{]*\);\n", game, re.M)[0]
                   for name in ("debug_malloc", "debug_realloc", "debug_free"))


def libtiff_errors(name, folder, header=None):
    """What the compiler says about one libtiff file placed after the game's real allocator ("" when it builds).
    `header` stands in for tiffioP.h."""
    if header is not None:
        (folder / "tiffioP.h").write_text(header)
    # (a quoted include looks next to the including file first, so the file is compiled from the folder too)
    (folder / name).write_text((ROOT / LIBTIFF / name).read_text(errors="ignore"))
    (folder / "cseries.h").write_text(game_heap_prototypes())
    path = folder / "libtiff_unit.c"
    # (bcopy: a macro in macOS's <string.h>, which the library's own declaration of it would expand)
    path.write_text(PRELUDE + heap_source() + "\n#undef csmemcpy\n#undef csmemset\n#undef TRUE\n#undef FALSE\n"
                    # (O_BINARY: a Windows open() flag that the host's <fcntl.h> does not have)
                    + f'#undef bcopy\n#define O_BINARY 0\n#include "{name}"\n')
    try:
        cc.build([path], product="syntax", std="gnu89", includes=[folder, ROOT / LIBTIFF], quiet=True)
    except cc.BuildError as error:
        return str(error)
    return ""


@pytest.mark.parametrize("name", LIBTIFF_USERS)
def test_libtiff_declarations_agree_with_the_games_debug_malloc(name, tmp_path):
    """libtiff's own header does not include cseries.h: tiffioP.h declares the game's `debug_malloc`, `debug_realloc` and
    `debug_free` for it, so those keep their 32-bit signatures (the 64-bit sizes go through debug_malloc_sized and
    debug_realloc_sized). This compiles each file that calls them after the game's real definitions, so a
    difference on either side is a "conflicting types" error. tif_getimage.c includes cseries.h itself, so its
    unit has that header's prototypes as well."""
    errors = libtiff_errors(name, tmp_path)
    assert not errors, errors


@pytest.mark.parametrize("function, before, after", [
    ("debug_malloc", "debug_malloc(unsigned int size,", "debug_malloc(unsigned long size,"),
    ("debug_malloc", "(unsigned int size, unsigned char clear, const", "(unsigned char clear, unsigned int size, const"),
    ("debug_malloc", "unsigned char clear", "int clear"),
    ("debug_realloc", "(void *pointer, unsigned int size, const", "(unsigned int size, void *pointer, const"),
])
def test_a_libtiff_declaration_that_differs_from_the_game_does_not_build(function, before, after, tmp_path):
    header = (ROOT / LIBTIFF / "tiffioP.h").read_text(errors="ignore")
    errors = libtiff_errors("tif_dirwrite.c", tmp_path, probe_source.mutated(header, before, after))
    assert f"conflicting types for '{function}'" in errors.replace("\u2018", "'").replace("\u2019", "'"), errors[-2000:]


def test_the_probes_byte_and_boolean_are_the_games():
    """`int` for `boolean` here once hid that libtiff declared `clear` as an int, which the game never took."""
    game = (ROOT / "source/cseries/cseries.h").read_text(errors="ignore")
    for name in ("byte", "boolean"):
        typedef = re.compile(rf"^\s*(typedef [\w ]+ {name};)", re.M)
        assert typedef.findall(PRELUDE) == typedef.findall(game), name


def test_no_unmappable_allocator_in_a_file_that_frees_with_the_games_free():
    hits = []
    seeing, scanned, _ = mapped_files()
    seeing = set(seeing)
    for path in scanned:
        if path.name == "libc_allocator.h":
            continue
        text = probe_source.mask(path.read_text(errors="ignore"), strings=False)
        for pattern in (BANNED, NULL_BUFFER, BARE_FREE):
            for match in pattern.finditer(text):
                if pattern is BARE_FREE and path not in seeing:
                    continue
                number = text.count("\n", 0, match.start()) + 1
                hits.append(f"{path.relative_to(ROOT)}:{number}: {' '.join(match.group(0).split())}")
    assert not hits, "memory the game's free cannot take:\n" + "\n".join(hits)


def test_the_lint_patterns_see_what_they_ban():
    for text in ("reallocarray(p, 2, 4)", "asprintf(&x, f)", "open_memstream(&b, &n)", "SDL_GetBasePath()", "scandir(a, &l, 0, 0)"):
        assert BANNED.search(text), text
    for text in ("realpath(path,\n   NULL)", "realpath(path, 0)", "realpath(path, (char *)NULL)", "getcwd(NULL, 0)", "getcwd(0, size)"):
        assert NULL_BUFFER.search(text), text
    for text in ("realpath(path, buffer)", "getcwd(buffer, size)"):
        assert not NULL_BUFFER.search(text), text
    for text in ("qsort_free(a, free);", "x = free;", "f(a, free)"):
        assert BARE_FREE.search(text), text
    assert not BARE_FREE.search("free(pointer);")


PRELUDE = r"""
#include <assert.h>
#include <stddef.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <setjmp.h>
#include <pthread.h>
#define TRUE 1
#define FALSE 0
#define __cdecl
#define csmemcpy memcpy
#define csmemset memset
typedef unsigned char byte;
typedef byte boolean;
typedef unsigned short word;
static unsigned short local_random(void) { static unsigned short seed = 1; return seed = (unsigned short)(seed * 25173 + 13849); }
static char temporary[256];
static jmp_buf halted;
static int halts;
static int assert_returns; /* a release build logs a failed assert and carries on */
#define match_assert(file, line, condition) do { if (!(condition)) { halts++; if (!assert_returns) longjmp(halted, 1); } } while (0)
static pthread_t main_thread;
/* (a halt on another thread is counted and returns: longjmp may not leave a thread) */
#define match_vassert(file, line, condition, text) do { if (!(condition)) { halts++; \
    if (!assert_returns && pthread_equal(main_thread, pthread_self())) longjmp(halted, 1); } } while (0)
/* a failed warning is noted and the function carries on, in every build */
#define match_vwarn(file, line, condition, text) do { if (!(condition)) halts++; } while (0)
#define csprintf(buffer, ...) (buffer)
/* the C library under the game's allocator, and a checksum that notices a changed header */
static void *system_malloc(unsigned long size) { return malloc(size); }
static void *system_realloc(void *pointer, unsigned long size) { return realloc(pointer, size); }
static void system_free(void *pointer) { free(pointer); }
static void crc_new(unsigned long *crc) { *crc = 0xFFFFFFFFul; }
static void crc_checksum_buffer(unsigned long *crc, const void *buffer, unsigned long size) {
    for (unsigned long i = 0; i < size; i++) *crc = (*crc * 31) ^ ((const byte *)buffer)[i];
}
"""

TESTS = r"""
static int outcome(void *pointer, void (*step)(void *)) {
    int before = halts;
    if (setjmp(halted) == 0) step(pointer);
    return halts - before;
}
static void free_it(void *pointer) { debug_free(pointer, "t.c", 9); }
static int outcome_malloc(unsigned long long size) {
    int before = halts;
    if (setjmp(halted) == 0) debug_malloc_sized(size, TRUE, "t.c", 10);
    return halts - before;
}
static void *other_thread_result;
static void *other_thread(void *unused) { (void)unused; other_thread_result = debug_malloc(8, TRUE, "t.c", 20); return NULL; }
int main(void) {
    main_thread = pthread_self();
    /* every allocator the header maps, round-tripped through the real heap */
    byte *zero = debug_calloc(16, 4, "t.c", 2);
    char *copy = debug_strdup("halo", "t.c", 4);
    char *cut = debug_strndup("warthog", 4, "t.c", 5);
    byte *plain = debug_malloc(32, FALSE, "t.c", 6);
    assert(zero && copy && cut && plain);
    for (int i = 0; i < 64; i++) assert(zero[i] == 0);
    assert(strcmp(copy, "halo") == 0 && strcmp(cut, "wart") == 0);
    assert(strcmp(debug_strndup("ab", 10, "t.c", 7), "ab") == 0);
    assert(debug_calloc(0x20000000u, 0x20000000u, "t.c", 3) == NULL);
    assert(debug_calloc(0xFFFFFFFFu, 0xFFFFFFFFu, "t.c", 3) == NULL);
    /* a 64-bit count or size is checked whole, not cut to 32 bits first */
    assert(debug_calloc(0x100000001ull, 1, "t.c", 3) == NULL);
    assert(debug_calloc(2, 0x100000001ull, "t.c", 3) == NULL);
    assert(outcome_malloc(0x100000010ull) == 1);
    /* a release build's assert returns: an oversize malloc or realloc gives NULL and leaves the block alone */
    assert_returns = 1;
    int before_oversize = halts;
    assert(debug_malloc_sized(0xFFFFFFF0ull, FALSE, "t.c", 11) == NULL);
    assert(debug_malloc_sized(0x10000000ull, FALSE, "t.c", 11) == NULL);
    char *keep = debug_strdup("kept", "t.c", 12);
    assert(debug_realloc_sized(keep, 0x10000000ull, "t.c", 13) == NULL && strcmp(keep, "kept") == 0);
    assert(halts == before_oversize + 3);
    assert_returns = 0;
    assert(outcome(keep, free_it) == 0);
    void *empty = debug_calloc(0, 8, "t.c", 8);
    assert(empty);
    assert(outcome(zero, free_it) == 0 && outcome(copy, free_it) == 0 && outcome(cut, free_it) == 0);
    assert(outcome(plain, free_it) == 0 && outcome(empty, free_it) == 0);
    /* NULL is nothing to free */
    assert(outcome(NULL, free_it) == 0);
    /* memory the heap did not give halts on free: the class this file guards against */
    void *foreign = calloc(16, 1);
    assert(outcome(foreign, free_it) == 1);
    free(foreign);
#ifdef DEBUG_MEMORY_SINGLE_THREAD
    /* the first thread to use the heap owns it; another thread entering it halts */
    pthread_t thread;
    int before = halts;
    pthread_create(&thread, NULL, other_thread, NULL);
    pthread_join(thread, NULL);
    assert(halts == before + 1);
    assert(other_thread_result != NULL); /* (the halt of a release build returns, and the block is made) */
#else
    pthread_t thread;
    int before = halts;
    pthread_create(&thread, NULL, other_thread, NULL);
    pthread_join(thread, NULL);
    assert(halts == before);  /* (without the check the heap does not look at threads) */
    assert(other_thread_result != NULL);
#endif
    assert(outcome(other_thread_result, free_it) == 0);
    puts("PASS: the game's allocators round-trip through the real debug heap; NULL frees; foreign memory halts");
    return 0;
}
"""


def heap_source():
    """The game's real debug heap as one unit: its types, globals and the allocator functions, without the dumps."""
    path = "source/cseries/debug_memory.c"
    text = probe_source.read(path)
    # (the constants are read from the file; its 32-bit layout checks are left out)
    constants = ", ".join(f"{name} = {value}" for name, value in re.findall(
        r"^\s*(debug_memory_\w+_signature|debug_memory_signature|MAXIMUM_POINTER_SIZE|MAXIMUM_FILES_WITH_POINTERS)"
        r"\s*=\s*(0x[0-9A-Fa-f]+|\d+|[A-Z_]+)", text, re.M))
    limit = probe_source.macro("source/cseries/cseries.h", "DEBUG_MEMORY_MAXIMUM_ALLOCATION_BYTES")
    structures = f"{limit}\nenum {{ {constants} }};\n" + probe_source.structure(path, "debug_memory_globals") + ";\n"
    header = probe_source.structure(path, "debug_memory_header") + ";\n"
    prototypes = text[text.index("/* ---------- prototypes */"):text.index("/* ---------- public code */")]
    prototypes = prototypes.replace("static int compare_file_pointer_totals(\n\tconst void *a,\n\tconst void *b);\n", "")
    thread_check = text[text.index("/* port: the debug heap keeps one list"):text.index("/* ---------- prototypes */")]
    functions = "\n".join(probe_source.function(path, name) for name in (
        "debug_check_memory_globals", "debug_malloc", "debug_free", "debug_realloc", "debug_malloc_sized", "debug_realloc_sized", "debug_calloc", "debug_strndup",
        "debug_strdup", "debug_memory_header_checksum", "debug_check_pointer_header", "debug_check_pointer_overrun",
        "debug_memory_fill_with_random", "debug_memory_add_pointer", "debug_memory_remove_pointer"))
    return structures + header + thread_check + prototypes + functions


@pytest.mark.parametrize("defines", [(), ("DEBUG_MEMORY_SINGLE_THREAD",)])
def test_game_allocator_round_trips_through_the_real_heap(defines):
    with tempfile.TemporaryDirectory(prefix="alloc-class-") as tmp:
        path = Path(tmp) / "test.c"
        binary = Path(tmp) / "test"
        path.write_text(PRELUDE + heap_source() + TESTS)
        cc.build([path], output=binary, std="gnu11", sanitize=True, defines=defines,
                 relaxed=["unused-function", "unused-variable", "format"],
                 options=["-fno-sanitize=alignment", "-pthread"])  # (the heap writes a 4-byte tail the 32-bit game aligns)
        run = subprocess.run([str(binary)], capture_output=True, text=True)
        assert run.returncode == 0, run.stdout + run.stderr
