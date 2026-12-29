"""Exercise touch keyboard eligibility and form completion without a window."""
import re
from pathlib import Path
import subprocess
import pytest
from probekit import cc
from probekit import source as probe_source

ROOT = Path(__file__).resolve().parents[1]

MAIN_THREAD = ROOT / "port/ios/host/host_main_thread.h"


def poll_hop(text):
    """The header's own choice of the event poll's main-thread hop, for a probe that defines TARGET_OS_VISION."""
    return re.search(r"^#if TARGET_OS_VISION\n#define host_main_poll_hop .*?^#endif\n", text, re.M | re.S)[0]


POLL_HOP = poll_hop(probe_source.read(MAIN_THREAD))


def run_probe(tmp_path, source):
    program = tmp_path / "keyboard.c"
    binary = tmp_path / "keyboard"
    program.write_text(source)
    cc.build([program], output=binary, std="c11", defines=["_DEFAULT_SOURCE"],
             includes=[ROOT / "port/ios/host", ROOT / "port/runtime/include"], port_stubs=True)
    subprocess.run([str(binary)], check=True)


def test_auto_keyboard_requires_direct_touch_and_no_hardware_keyboard(tmp_path):
    run_probe(tmp_path, r'''
#include <assert.h>
#include <stdint.h>
#include "host_menu_pointer.h"
int main(void) {
    struct host_menu_pointer state = {0};
    for (int source = 0; source <= 2; source++) {
        state.touch = source;
        for (int keyboard = 0; keyboard <= 1; keyboard++)
            assert(host_menu_pointer_auto_keyboard(&state, keyboard) == (source == 1 && !keyboard));
    }
    return 0;
}
''')


def test_finish_retains_text_and_focuses_action_or_next_field(tmp_path):
    source = "port/linux/game/menu_functions.c"
    run_probe(tmp_path, r'''
#include <assert.h>
#include <string.h>
#include <stddef.h>
typedef int boolean;
#define TRUE 1
#define FALSE 0
struct widget_instance {
    const char *name;
    int type, visible;
    struct widget_instance *parent, *child, *next, *focused_child;
    struct { struct { short selected_index; } list; } parameters;
};
static struct widget_instance screen, list, field, next, action, bar;
static struct { struct widget_instance *row; } text_field;
static int kept;
static struct widget_instance *screen_of(struct widget_instance *row) { (void)row; return &screen; }
static struct widget_instance *named(struct widget_instance *root, const char *name, int nth) {
    (void)root; (void)nth;
    if (!strcmp(action.name, name)) return &action;
    if (!strcmp(next.name, name)) return &next;
    return NULL;
}
static void text_field_end(boolean keep) { kept = keep; text_field.row = NULL; }
''' + probe_source.function(source, "focus_child") + probe_source.function(source, "focus_chain") +
        probe_source.function(source, "text_field_finish") + r'''
int main(void) {
    screen.child = &list; list.parent = &screen; list.type = 3;
    list.child = &field; field.parent = &list; field.next = &next;
    next.parent = &list; next.next = &action; next.visible = 1;
    action.parent = &list; action.name = "button_ok";
    field.name = "op_code"; next.name = "unused";
    text_field.row = &field; text_field_finish(FALSE);
    assert(kept && !text_field.row && list.focused_child == &action);
    assert(list.parameters.list.selected_index == 2 && screen.focused_child == &list);
    action.name = "op_start_game"; field.name = "op_server_name"; next.name = "op_password";
    text_field.row = &field; text_field_finish(TRUE);
    assert(list.focused_child == &next && list.parameters.list.selected_index == 1);
    next.visible = 0;
    text_field.row = &field; text_field_finish(TRUE);
    assert(list.focused_child == &action);
    action.name = "direct_ip_button_join"; field.name = "op_server_address"; next.name = "op_server_port";
    next.visible = 1; text_field.row = &field; text_field_finish(TRUE);
    assert(list.focused_child == &next);
    text_field.row = &next; text_field_finish(TRUE);
    assert(list.focused_child == &action);
    /* The PC menu's action is nested inside its button bar. */
    action.parent = &bar; bar.parent = &list; bar.child = &action;
    next.next = &bar; bar.type = 3; bar.next = NULL;
    text_field.row = &field; text_field_finish(FALSE);
    assert(list.focused_child == &bar && bar.focused_child == &action);
    assert(list.parameters.list.selected_index == 2 && bar.parameters.list.selected_index == 0);
    return 0;
}
''')


def test_name_prompt_commits_through_existing_validation_and_cancels(tmp_path):
    source = "source/interface/virtual_keyboard.c"
    run_probe(tmp_path, r'''
#include <assert.h>
#include <stddef.h>
#include <string.h>
#define MAXIMUM_VIRTUAL_KEYBOARD_BUFFER_SIZE 64
#define FALSE 0
static int virtual_keyboard_system;
static struct { int active, buffer_size, row, column; wchar_t *text_buffer; } virtual_keyboard_globals;
static int response, selected, canceled, processed, closed;
void platform_text_typing(int typing) { (void)typing; }
int platform_text_field_result(char *text, int size) { (void)size; strcpy(text, "Typed"); return response; }
void platform_text_field(int on, const char *title, const char *text, int masked) {
    (void)title; (void)text; (void)masked; assert(!on); closed++;
}
static void virtual_keyboard_cancel(void) { canceled++; virtual_keyboard_globals.active = 0; }
static void virtual_keyboard_select(void) {
    assert(!virtual_keyboard_globals.row && !virtual_keyboard_globals.column);
    selected++; virtual_keyboard_globals.active = 0;
}
static void virtual_keyboard_process_internal(void) { processed++; }
''' + probe_source.function(source, "virtual_keyboard_process") + r'''
int main(void) {
    wchar_t buffer[4] = {0};
    virtual_keyboard_globals.text_buffer = buffer;
    virtual_keyboard_globals.buffer_size = sizeof(buffer);
    for (response = 0; response <= 4; response++) {
        if (response == 1) continue; /* tvOS uses its existing path. */
        selected = canceled = processed = closed = 0;
        virtual_keyboard_system = virtual_keyboard_globals.active = 1;
        virtual_keyboard_globals.row = virtual_keyboard_globals.column = 3;
        virtual_keyboard_process();
        assert(!processed);
        assert(canceled == (response == 2));
        assert(selected == (response == 3 || response == 4));
        if (selected) {
            assert(buffer[0] == L'T' && buffer[2] == L'p' && !buffer[3]);
            assert(closed == 1 && !virtual_keyboard_system);
        }
    }
    virtual_keyboard_system = 0; virtual_keyboard_globals.active = 1;
    virtual_keyboard_process(); assert(processed == 1);
    return 0;
}
''')


def test_system_keyboard_follows_the_menus_input_and_keeps_tv(tmp_path):
    """An Apple TV always types on its own keyboard; elsewhere the menus' current input decides, never whether a
    keyboard is attached (a player on a controller at a Mac or an iPad with a keyboard still gets the grid)."""
    source = "port/runtime/guest/runtime/guest_sdl.c"
    body = probe_source.function(source, "platform_text_system")
    assert "host_menu_keyboard" not in body and "host_menu_touch" not in body
    run_probe(tmp_path, r'''
#include <assert.h>
#include <stddef.h>
#include <string.h>
static int menu_system, tv;
static const char *fake_env(const char *name) { (void)name; return tv ? "1" : NULL; }
#define getenv fake_env
int halo_menu_text_system(void) { return menu_system; }
''' + body + r'''
int main(void) {
    for (tv = 0; tv <= 1; tv++)
        for (menu_system = 0; menu_system <= 1; menu_system++)
            assert(platform_text_system() == (tv || menu_system));
    return 0;
}
''')


TEXT_ENTRY_PREDICATES = ("platform_text_system", "platform_text_touch")


def test_no_text_entry_predicate_reads_the_attached_devices():
    """Every guest predicate that picks a text entry (the system's keyboard or the letter grid) reads the menus' shown
    input, never whether a keyboard is attached or the pointer was last a finger (host_menu_keyboard,
    host_menu_touch): those disagree with the legend the player sees."""
    source = "port/runtime/guest/runtime/guest_sdl.c"
    found = {name for name, *_ in probe_source.definitions(probe_source.read(source), source)
             if name.startswith("platform_text_")}
    assert found >= set(TEXT_ENTRY_PREDICATES), found
    for name in sorted(found):
        body = probe_source.function(source, name)
        assert "host_menu_keyboard" not in body and "host_menu_touch" not in body, name


def test_name_grid_hands_off_to_a_finger_only(tmp_path):
    """The profile and game type name grid opens the system's keyboard only when the menus' input is a finger; a
    keyboard types into the grid, a controller or a mouse keeps it."""
    body = probe_source.function("port/runtime/guest/runtime/guest_sdl.c", "platform_text_touch")
    run_probe(tmp_path, r'''
#include <assert.h>
static int menu_touch;
int halo_menu_text_touch(void) { return menu_touch; }
''' + body + r'''
int main(void) {
    for (menu_touch = 0; menu_touch <= 1; menu_touch++)
        assert(platform_text_touch() == menu_touch);
    return 0;
}
''')


def test_host_retries_presentation_and_restarts_between_fields(tmp_path):
    update = probe_source.function("port/ios/host/host_sdl.c", "text_input_update")
    run_probe(tmp_path, r'''
#include <assert.h>
#include <stddef.h>
#define TARGET_OS_TV 0
#define TARGET_OS_VISION 0
''' + POLL_HOP + r'''
#define HALO_NATIVE_MAC 0
#define HOST_LOG_INFO 0
/* host.h needs SDL; port_stubs.c defines host_logf (a no-op) from its declaration there */
void host_logf(int priority, const char *format, ...) __attribute__((format(printf, 2, 3)));
typedef int SDL_Window;
static int text_input_wanted, text_input_on, text_input_masked, text_input_touch, text_input_touch_wanted;
static unsigned int text_input_revision, text_input_applied;
static char text_input_title[64], text_input_text[512];
static int starts, stops, prompts, dismissals, ready;
static SDL_Window window;
/* fake: returns the probe's window; the default aborts */
static SDL_Window *host_sdl_window(void) { return &window; }
static void SDL_StartTextInput(SDL_Window *w) { (void)w; starts++; }
static void SDL_StopTextInput(SDL_Window *w) { (void)w; stops++; }
static void text_input_start_main(void *w) { SDL_StartTextInput((SDL_Window *)w); }
static void text_input_stop_main(void *w) { SDL_StopTextInput((SDL_Window *)w); }
/* fake: runs the main-thread hop inline, so the counts are set when it returns */
static void host_main_sync_f(void *context, void (*fn)(void *)) { fn(context); }
static int host_menu_text_prompt(int on, const char *title, const char *text, int masked) {
    (void)title; (void)text; (void)masked;
    if (on) prompts++; else dismissals++;
    return !on || ready;
}
''' + update + r'''
int main(void) {
    text_input_touch_wanted = 1; text_input_wanted = 1; text_input_revision++;
    text_input_update(); assert(prompts == 1 && !text_input_on);
    ready = 1; text_input_update(); assert(prompts == 2 && text_input_on);
    text_input_update(); assert(prompts == 2);
    /* End and begin can both happen before the next host poll. */
    text_input_revision++; text_input_update();
    assert(dismissals == 1 && prompts == 3 && text_input_on);
    text_input_wanted = 0; text_input_update();
    assert(dismissals == 2 && !text_input_on && !starts && !stops);
    text_input_touch_wanted = 0; text_input_wanted = 1; text_input_revision++;
    text_input_update(); assert(starts == 1 && text_input_on);
    text_input_wanted = 0; text_input_update(); assert(stops == 1);
    return 0;
}
''')


def test_host_starts_and_stops_text_input_only_on_the_main_thread(tmp_path):
    """Bug class: UIKit called from the game thread. A keyboard field whose text input restarts (a new revision)
    while the system keyboard is still coming up for it (the profile name field) stopped text input on the game
    thread; UIKit's keyboard queue asserted and the app aborted. The probe's SDL calls fail unless they run inside
    the main-thread hop."""
    update = probe_source.function("port/ios/host/host_sdl.c", "text_input_update")
    run_probe(tmp_path, r'''
#include <assert.h>
#include <stddef.h>
#define TARGET_OS_TV 0
#define TARGET_OS_VISION 0
''' + POLL_HOP + r'''
#define HALO_NATIVE_MAC 0
#define HOST_LOG_INFO 0
void host_logf(int priority, const char *format, ...) __attribute__((format(printf, 2, 3)));
typedef int SDL_Window;
static int text_input_wanted, text_input_on, text_input_masked, text_input_touch, text_input_touch_wanted;
static unsigned int text_input_revision, text_input_applied;
static char text_input_title[64], text_input_text[512];
static int on_main, starts, stops;
static SDL_Window window;
/* fake: returns the probe's window */
static SDL_Window *host_sdl_window(void) { return &window; }
/* fakes: SDL's text input refuses any thread but the main one, as UIKit does */
static void SDL_StartTextInput(SDL_Window *w) { (void)w; assert(on_main); starts++; }
static void SDL_StopTextInput(SDL_Window *w) { (void)w; assert(on_main); stops++; }
static void text_input_start_main(void *w) { SDL_StartTextInput((SDL_Window *)w); }
static void text_input_stop_main(void *w) { SDL_StopTextInput((SDL_Window *)w); }
/* fake: the main-thread hop, marking the calls made inside it */
static void host_main_sync_f(void *context, void (*fn)(void *)) { on_main = 1; fn(context); on_main = 0; }
static int host_menu_text_prompt(int on, const char *title, const char *text, int masked) {
    (void)on; (void)title; (void)text; (void)masked; return 1;
}
''' + update + r'''
int main(void) {
    /* a keyboard field comes up, then its text input restarts before the next field: stop, then start again */
    text_input_wanted = 1; text_input_revision++;
    text_input_update(); assert(starts == 1 && text_input_on);
    text_input_revision++; text_input_update();
    assert(stops == 1 && starts == 2 && text_input_on);
    text_input_wanted = 0; text_input_update(); assert(stops == 2 && !text_input_on);
    return 0;
}
''')


HOST_TEXT_ENTRY = ("host_sdl_text_input", "text_input_update", "host_sdl_text_result")


def test_no_text_entry_step_reads_the_attached_devices():
    """Bug class: a text entry chosen from the attached devices instead of the menus' shown input. The guest picks the
    entry (platform_text_* predicates) and hands its answer down; neither the guest's handoff (platform_text_field)
    nor the host's text-entry path may work it out again from host_menu_keyboard or host_menu_touch, which disagree
    with the input the player sees (a finger on an iPad with a keyboard attached)."""
    steps = [("port/linux/src/xinput_sdl.c", "platform_text_field")]
    steps += [("port/ios/host/host_sdl.c", name) for name in HOST_TEXT_ENTRY]
    for path, name in steps:
        body = probe_source.function(path, name)
        assert "host_menu_keyboard" not in body and "host_menu_touch" not in body, name


def test_name_grid_handoff_gets_a_result_for_a_finger_with_or_without_a_keyboard(tmp_path):
    """The name grid hands off to the system's keyboard when the menus' input is a finger and then waits for
    host_sdl_text_result. With a keyboard attached the host used to decide touch from the devices (no finger there by
    its rule), started SDL's text input instead of its prompt and returned 0 forever: no grid, no prompt. The probe's
    device reads say what an iPad with and without a keyboard would."""
    source = "port/ios/host/host_sdl.c"
    bodies = "".join(probe_source.function(source, name) for name in HOST_TEXT_ENTRY)
    run_probe(tmp_path, r'''
#include <assert.h>
#include <stddef.h>
#include <stdint.h>
#include <string.h>
#define TARGET_OS_TV 0
#define TARGET_OS_VISION 0
''' + POLL_HOP + r'''
#define HALO_NATIVE_MAC 0
#define HOST_LOG_INFO 0
void host_logf(int priority, const char *format, ...) __attribute__((format(printf, 2, 3)));
typedef int SDL_Window;
static size_t fake_strlcpy(char *dst, const char *src, size_t size) {
    size_t n = strlen(src); if (size) { size_t c = n < size - 1 ? n : size - 1; memcpy(dst, src, c); dst[c] = 0; }
    return n;
}
#define SDL_strlcpy fake_strlcpy
static int text_input_wanted, text_input_on, text_input_masked, text_input_touch, text_input_touch_wanted;
static unsigned int text_input_revision, text_input_applied;
static char text_input_title[64], text_input_text[512];
static int keyboard, starts, prompts;
static SDL_Window window;
/* fake: returns the probe's window */
static SDL_Window *host_sdl_window(void) { return &window; }
static void SDL_StartTextInput(SDL_Window *w) { (void)w; starts++; }
static void SDL_StopTextInput(SDL_Window *w) { (void)w; }
static void text_input_start_main(void *w) { SDL_StartTextInput((SDL_Window *)w); }
static void text_input_stop_main(void *w) { SDL_StopTextInput((SDL_Window *)w); }
/* fake: runs the main-thread hop inline */
static void host_main_sync_f(void *context, void (*fn)(void *)) { fn(context); }
/* fakes: the attached devices, as host_menu_pointer.h reads them (a keyboard attached hides the finger) */
__attribute__((unused)) static int host_menu_keyboard(void) { return keyboard; }
__attribute__((unused)) static int host_menu_touch(void) { return !keyboard; }
static int host_menu_text_prompt(int on, const char *title, const char *text, int masked) {
    (void)title; (void)text; (void)masked; if (on) prompts++; return 1;
}
static int host_menu_text_result(char *buffer, uint32_t size) { fake_strlcpy(buffer, "chief", size); return 1; }
''' + bodies + r'''
int main(void) {
    char name[32];
    for (keyboard = 0; keyboard <= 1; keyboard++) {
        int had_starts = starts, had_prompts = prompts;
        /* the menus' input is a finger: the guest says touch, so the prompt, and its text comes back */
        host_sdl_text_input(1, "NAME", "", 0, 1);
        text_input_update();
        assert(prompts == had_prompts + 1 && starts == had_starts && text_input_on);
        assert(host_sdl_text_result(name, sizeof(name)) == 1 && !strcmp(name, "chief"));
        host_sdl_text_input(0, NULL, NULL, 0, 0); text_input_update();
        /* the menus' input is a keyboard: the guest says not touch, so SDL text input and no prompt */
        host_sdl_text_input(1, "NAME", "", 0, 0);
        text_input_update();
        assert(prompts == had_prompts + 1 && starts == had_starts + 1 && text_input_on);
        assert(host_sdl_text_result(name, sizeof(name)) == 0);
        host_sdl_text_input(0, NULL, NULL, 0, 0); text_input_update();
    }
    return 0;
}
''')

TEXT_INPUT_CALL = re.compile(r'\bSDL_(?:\w*TextInput\w*|ClearComposition)\s*\(')
TEXT_INPUT_WRAPPERS = ('text_input_start_main', 'text_input_stop_main')
TEXT_INPUT_HOP = re.compile(r'\bhost_main_(?:sync|poll_hop)_f\s*\(')
HOST_SOURCES = ('*.c', '*.m', '*.mm', '*.h', '*.swift')


def text_input_calls_outside_wrappers(text):
    """What in a C, Objective-C or Swift text reaches SDL's text input off the main-thread hop: a function other than
    the wrappers that calls any SDL text input function (start, stop, area, active, composition), and any use of a
    wrapper that is not an argument of host_main_sync_f or of the event poll's host_main_poll_hop_f (a direct call
    runs on the calling thread, and host_main_async_f does not wait on any platform)."""
    found = []
    for name, _, brace, end in probe_source.definitions(text):
        if name not in TEXT_INPUT_WRAPPERS and TEXT_INPUT_CALL.search(text[brace:end]):
            found.append(name)
    masked = probe_source.mask(text)
    for wrapper in TEXT_INPUT_WRAPPERS:
        for use in re.finditer(r'\b%s\b' % wrapper, masked):
            if re.match(r'\s*\(\s*void\s*\*', masked[use.end():]):
                continue    # its definition
            hops = list(TEXT_INPUT_HOP.finditer(masked, 0, use.start()))
            if not hops or re.search(r'[;{]', masked[hops[-1].start():use.start()]):
                found.append(wrapper + ' called directly')
    return found


def test_no_host_code_starts_or_stops_text_input_outside_the_main_thread_wrappers():
    """Every SDL text input call in the Apple hosts goes through the wrappers, and the wrappers run only as
    the function of host_main_sync_f or host_main_poll_hop_f, on the main thread."""
    root = Path(__file__).resolve().parents[1]
    offenders = []
    for folder in ('port/ios/host', 'port/macos'):
        for pattern in HOST_SOURCES:
            for path in sorted((root / folder).rglob(pattern)):
                text = path.read_text(errors='replace')
                if 'TextInput' in text or 'ClearComposition' in text or 'text_input_' in text:
                    offenders += [f'{path.relative_to(root)}:{name}'
                                  for name in text_input_calls_outside_wrappers(text)]
    assert offenders == []


@pytest.mark.parametrize('body, found', [
    ('if (on) SDL_StopTextInput(window);', ['update']),
    ('SDL_StartTextInputWithProperties(window, props);', ['update']),
    ('SDL_SetTextInputArea(window, &rect, 0);', ['update']),
    ('return SDL_TextInputActive(window);', ['update']),
    ('SDL_ClearComposition(window);', ['update']),
    ('text_input_stop_main(window);', ['text_input_stop_main called directly']),
    ('host_main_sync_f(window, on ? text_input_start_main : text_input_stop_main);', []),
    ('host_main_poll_hop_f(window, on ? text_input_start_main : text_input_stop_main);', []),
    ('host_main_async_f(window, text_input_stop_main);', ['text_input_stop_main called directly']),
])
def test_negative_control_the_text_input_scan(body, found):
    text = ('static void text_input_start_main(void *w) { SDL_StartTextInput(w); }\n'
            'static void text_input_stop_main(void *w) { SDL_StopTextInput(w); }\n'
            'static int update(void) { %s return 0; }\n' % body)
    assert text_input_calls_outside_wrappers(text) == found


def poll_hop_names(tmp_path, text, vision):
    """The functions the header's poll hops name, as the compiler reads it for visionOS or for another platform."""
    source, program = tmp_path / "hop.c", tmp_path / "hop"
    source.write_text(f"#include <stdio.h>\n#undef TARGET_OS_VISION\n#define TARGET_OS_VISION {vision}\n{poll_hop(text)}"
                      "#define NAME(x) #x\n#define SPELL(x) NAME(x)\n"
                      'int main(void) { puts(SPELL(host_main_poll_hop) " " SPELL(host_main_poll_hop_f)); return 0; }\n')
    cc.build([source], output=program)
    return subprocess.run([str(program)], capture_output=True, text=True, check=True).stdout.split()


def test_the_poll_waits_for_its_text_input_hop_everywhere_but_visionos(tmp_path):
    """On iPhone, iPad, Apple TV and the Mac the poll goes on only after SDL's text input has changed; only the
    Vision Pro, whose poll runs inside the Compositor's open frame, queues it."""
    text = probe_source.read(MAIN_THREAD)
    waits = ["host_main_sync", "host_main_sync_f"]
    assert poll_hop_names(tmp_path, text, 0) == waits
    assert poll_hop_names(tmp_path, text, 1) == ["host_main_async", "host_main_async_f"]
    queued = probe_source.mutated(text, "poll_hop_f host_main_sync_f", "poll_hop_f host_main_async_f")
    assert poll_hop_names(tmp_path, queued, 0) != waits


def test_touch_return_submits_once_after_field_closes(tmp_path):
    source = "port/linux/src/xinput_sdl.c"
    run_probe(tmp_path, r'''
#include <assert.h>
#include <stddef.h>
#define HALO_IOS 1
#define FALSE 0
#define TRUE 1
typedef int BOOL;
typedef unsigned char BYTE;
static int text_typing_field, text_typing_submit, text_typing_enter_armed;
static int host_calls;
static int platform_text_touch(void) { return 0; }
static void halo_host_text_input(int on, const char *title, const char *text, int masked, int touch) {
    (void)on; (void)title; (void)text; (void)masked; (void)touch; host_calls++;
}
static void text_typing_update(void) {}
static BYTE analog(BOOL down) { return down ? 255 : 0; }
enum { SDL_SCANCODE_RETURN, SDL_SCANCODE_KP_ENTER, SDL_SCANCODE_UP, SDL_SCANCODE_DOWN,
       SDL_SCANCODE_LEFT, SDL_SCANCODE_RIGHT, SDL_SCANCODE_ESCAPE };
enum { XINPUT_GAMEPAD_START=1, XINPUT_GAMEPAD_DPAD_UP=2, XINPUT_GAMEPAD_DPAD_DOWN=4,
       XINPUT_GAMEPAD_DPAD_LEFT=8, XINPUT_GAMEPAD_DPAD_RIGHT=16, XINPUT_GAMEPAD_B=0 };
struct platform_input_state { unsigned char keys[7]; };
typedef struct { unsigned int wButtons; unsigned char bAnalogButtons[1]; } XINPUT_GAMEPAD;
''' + probe_source.function(source, "platform_text_field") +
        probe_source.function(source, "platform_text_field_submit") +
        probe_source.function(source, "typing_gamepad") + r'''
int main(void) {
    struct platform_input_state input = {0};
    XINPUT_GAMEPAD pad = {0};
    platform_text_field(1, "Name", "", 0);
    platform_text_field(0, NULL, NULL, 0);
    platform_text_field_submit();
    assert(!text_typing_field && text_typing_submit);
    typing_gamepad(&input, &pad);
    assert(pad.wButtons == XINPUT_GAMEPAD_START && !text_typing_submit);
    pad.wButtons = 0; typing_gamepad(&input, &pad); assert(!pad.wButtons);
    assert(host_calls == 2);
    return 0;
}
''')


MENU = "port/linux/game/menu_functions.c"
KEYBOARD = "source/interface/virtual_keyboard.c"
HEADER = "source/interface/virtual_keyboard.h"


def _text_field_probe(menu_text):
    """text_field_start and the letter grid's callbacks over the real platform_text_system, with the
    grid, the system's keyboard and the field's finish recorded."""
    state = probe_source.region(MENU, "text_field_state")
    grid = probe_source.region(MENU, "text_field_grid_state")
    names = ["text_field_grid_saved", "text_field_grid_canceled", "text_field_start", "text_field_begin",
             "text_field_begin_masked", "text_field_end", "text_field_insert",
             "text_field_editing", "ui_widget_port_text_editing", "ui_widget_port_widget_deleted"]
    return r'''
#include <assert.h>
#include <stddef.h>
#include <stdio.h>
#include <string.h>
#include <wchar.h>
typedef unsigned char boolean;
typedef unsigned short word;
#define TRUE 1
#define FALSE 0
#define MIN(a, b) ((a) < (b) ? (a) : (b))
#define NUMBEROF(a) (sizeof(a) / sizeof((a)[0]))
#define TEXT_FIELD_LENGTH 256
''' + probe_source.macro_in(probe_source.read(HEADER), "VIRTUAL_KEYBOARD_FIELD_LENGTH", HEADER) + r'''
struct widget_instance { const char *name; };
struct key_stroke { int key; };
static int touch, keyboard, tv;
static const char *fake_env(const char *name) { (void)name; return tv ? "1" : NULL; }
#define getenv fake_env
/* fake: the menus' current input is touch or a keyboard (the real choice is tested in test_menu_input_switch.py) */
int halo_menu_text_system(void) { return touch || keyboard; }
''' + probe_source.function("port/runtime/guest/runtime/guest_sdl.c", "platform_text_system") + r'''
static struct { struct widget_instance *row; } chip_bindings[2];
static struct { struct widget_instance *grid_list; } map_list;
static int system_opened, system_shown, grid_launches, grid_active, grid_gone, finished;
static wchar_t *grid_buffer; static word grid_size; static wchar_t const *grid_caption;
static void (*grid_saved)(wchar_t const *); static void (*grid_canceled)(void);
static char done_text[TEXT_FIELD_LENGTH]; static int done_calls;
static const wchar_t caption[] = L"PASSWORD";
static void focus_chain(struct widget_instance *row) { (void)row; }
static unsigned long system_milliseconds(void) { return 0; }
static boolean input_get_key(struct key_stroke *key) { (void)key; return FALSE; }
static void platform_text_field(int on, const char *title, const char *text, int masked)
{ (void)title; (void)text; (void)masked; system_shown = on; if (on) system_opened++; }
static const char *text_field_title(struct widget_instance const *row) { (void)row; return "PASSWORD"; }
static wchar_t const *text_field_caption(struct widget_instance const *row) { (void)row; return caption; }
static boolean virtual_keyboard_active(void) { return grid_active; }
static void virtual_keyboard_close(void) { void (*c)(void) = grid_canceled; grid_active = 0; grid_canceled = NULL; if (c) c(); }
static boolean virtual_keyboard_launch_field(wchar_t *buffer, word size, wchar_t const *title,
    void (*saved)(wchar_t const *), void (*canceled)(void))
{ if (grid_active || grid_gone) return FALSE; grid_launches++; grid_active = 1; grid_buffer = buffer; grid_size = size;
  grid_caption = title; grid_saved = saved; grid_canceled = canceled; return TRUE; }
static void done(char const *text) { done_calls++; snprintf(done_text, sizeof(done_text), "%s", text); }
''' + state + "\n" + grid + r'''
static void text_field_finish(boolean advance);
static void text_field_end(boolean keep);
static void text_field_insert(char const *text);
''' + "\n".join(probe_source.function_in(menu_text, name, MENU) for name in names) + r'''
static void text_field_finish(boolean advance) { (void)advance; finished++; text_field_end(TRUE); }
static void reset(void) { system_opened = grid_launches = grid_active = grid_gone = finished = done_calls = 0; done_text[0] = 0;
  grid_saved = NULL; grid_canceled = NULL; }
int main(void) {
    struct widget_instance row = {"field"};
    (void)text_field_caption_text;
    /* the menus' input a controller or a mouse, not on an Apple TV */
    for (int input = 0; input < 2; input++) {
        for (int masked = 0; masked <= 1; masked++) {
            reset(); touch = keyboard = tv = 0;
            if (masked) text_field_begin_masked(&row, "abc", 8, done); else text_field_begin(&row, "abc", 8, done);
            assert(grid_launches == 1 && system_opened == 0);
            assert(grid_caption == caption);
            assert(grid_size == 9 * sizeof(wchar_t));
            assert(grid_buffer[0] == L'a' && grid_buffer[2] == L'c' && grid_buffer[3] == 0);
            grid_active = 0; grid_saved(L"helloé");
            assert(finished == 1 && done_calls == 1 && !strcmp(done_text, "hello?"));
            assert(!text_field.row);
            /* backing out keeps the field's text as it was and does not finish */
            reset();
            text_field_begin(&row, "abc", 8, done);
            virtual_keyboard_close();
            assert(!text_field.row && done_calls == 0 && !strcmp(text_field.text, "abc"));
            /* a field longer than the grid's buffer is held to it */
            reset();
            text_field_begin(&row, "", 200, done);
            assert(grid_size == 32 * sizeof(wchar_t));
            text_field_end(FALSE);
            assert(!grid_active);
            /* no grid to edit with (one already up, or the keyboard disposed and its
            tag gone): the field closes as it was instead of waiting on nothing */
            for (int why = 0; why < 2; why++) {
                reset(); grid_active = why == 0; grid_gone = why == 1;
                text_field_begin(&row, "abc", 8, done);
                assert(grid_launches == 0 && !text_field.row && !text_field_grid);
                assert(done_calls == 0 && !strcmp(text_field.text, "abc"));
            }
            /* the grid disposed under an open field cancels it */
            reset();
            text_field_begin(&row, "abc", 8, done);
            { void (*canceled)(void) = grid_canceled; grid_active = 0; grid_saved = NULL; grid_canceled = NULL;
              grid_gone = 1; canceled(); }
            assert(!text_field.row && !text_field_grid && done_calls == 0 && !strcmp(text_field.text, "abc"));
            /* a value longer than the grid: DONE on the unedited copy keeps it whole,
            an edit replaces it */
            {
                static const char whole[] = "0123456789012345678901234567890123456789";
                reset();
                text_field_begin(&row, whole, 127, done);
                assert(grid_size == 32 * sizeof(wchar_t) && grid_buffer[30] == L'0' && grid_buffer[31] == 0);
                grid_active = 0; grid_saved(grid_buffer);
                assert(done_calls == 1 && !strcmp(done_text, whole));
                reset();
                text_field_begin(&row, whole, 127, done);
                grid_buffer[30] = L'X';
                grid_active = 0; grid_saved(grid_buffer);
                assert(done_calls == 1 && strlen(done_text) == 31 && done_text[30] == 'X');
                reset();
                text_field_begin(&row, whole, 127, done);
                grid_active = 0; grid_saved(L"xyz");
                assert(done_calls == 1 && !strcmp(done_text, "xyz"));
            }
        }
    }
    /* the field's widget deleted while it is typed in (an invite or the host's start closes the screen): the field
    goes with it, unsaved, before its address can be another widget's; any other widget's deletion leaves it */
    for (int system = 0; system < 2; system++) {
        struct widget_instance other = {"other"};
        reset(); touch = system; keyboard = tv = 0;
        text_field_begin(&row, "abc", 8, done);
        text_field_insert("de");
        ui_widget_port_widget_deleted(&other); ui_widget_port_widget_deleted(NULL);
        assert(text_field.row == &row && ui_widget_port_text_editing());
        map_list.grid_list = &other;
        ui_widget_port_widget_deleted(&row);
        assert(map_list.grid_list == &other);
        ui_widget_port_widget_deleted(&other);
        assert(!map_list.grid_list);
        assert(!ui_widget_port_text_editing() && !text_field_grid && !grid_active);
        assert(system_shown == 0 && done_calls == 0 && !strcmp(text_field.text, "abc"));
    }
    /* the menus' input touch or a keyboard, and an Apple TV, keep the system's own entry */
    for (int which = 0; which < 3; which++) {
        reset(); touch = which == 0; keyboard = which == 1; tv = which == 2;
        text_field_begin(&row, "abc", 8, done);
        assert(system_opened == 1 && grid_launches == 0);
        text_field_end(FALSE);
    }
    return 0;
}
'''


def test_every_text_field_route_opens_the_letter_grid_on_controller_and_mouse(tmp_path):
    menu_text = probe_source.read(MENU)
    starts = [name for name, *_ in probe_source.definitions(menu_text, MENU)
              if "text_field_start" in probe_source.called_names(probe_source.function_in(menu_text, name, MENU))]
    # every route reaches text_field_start (directly, or through the begin wrappers), so the probe of it covers them all
    starts = set(starts) - {"text_field_start"}
    assert {"text_field_begin", "text_field_begin_masked"} <= starts, starts
    begins = [name for name, *_ in probe_source.definitions(menu_text, MENU)
              if {"text_field_begin", "text_field_begin_masked"} & set(
                  probe_source.called_names(probe_source.function_in(menu_text, name, MENU)))]
    assert len(begins) >= 4, begins
    run_probe(tmp_path, _text_field_probe(menu_text))


@pytest.mark.parametrize("before, after", [
    ("if (platform_text_system())", "if (1)"),
    ("\t\t\ttext_field_grid = FALSE;\n\t\t\ttext_field_end(FALSE);\n", "\t\t\ttext_field_grid = FALSE;\n"),
    ("text_field_grid_cut = text_field.text[length] ? length : 0;", "text_field_grid_cut = 0;"),
], ids=["routing", "launch-failure-end", "cut-copy-kept"])
def test_letter_grid_probe_fails_without_the_routing(tmp_path, before, after):
    menu_text = probe_source.mutated(probe_source.read(MENU), before, after)
    with pytest.raises(subprocess.CalledProcessError):
        run_probe(tmp_path, _text_field_probe(menu_text))


def test_text_fields_open_on_every_input_and_take_captions_from_the_menu():
    menu_text = probe_source.read(MENU)
    assert "platform_text_auto_open" not in menu_text
    for name in ["password_screen_initialize", "code_screen_initialize", "direct_ip_initialize"]:
        body = probe_source.function_in(menu_text, name, MENU)
        assert not re.search(r"host_menu_(touch|keyboard)|platform_text_(system|touch)", body), name
    title = probe_source.function_in(menu_text, "text_field_title", MENU)
    caption = probe_source.function_in(menu_text, "text_field_caption", MENU)
    assert "strstr" not in title + caption and '"' not in caption
    for path in ["port/runtime/guest/runtime/guest_sdl.c", "port/linux/src/xinput_sdl.c"]:
        assert "platform_text_auto_open" not in probe_source.read(path)



def _dispose_probe(dispose):
    """virtual_keyboard_dispose over stand-ins for the grid's globals: a field the grid was editing is told it
    closed, once, and none of its callbacks outlive the grid."""
    return r'''
#include <assert.h>
#include <stddef.h>
#include <wchar.h>
typedef unsigned char boolean;
#define TRUE 1
#define FALSE 0
#define NONE -1
static struct { boolean active, shift_active, caps_active, symbols_active; void *keyboard; short row, column;
    short buffer_size; short last_event, last_key; short number_of_event_repeats; wchar_t *text_buffer, *cursor;
    unsigned long time_of_last_event; } virtual_keyboard_globals;
static boolean virtual_keyboard_system;
static wchar_t const *virtual_keyboard_field_caption;
static void (*virtual_keyboard_field_saved)(wchar_t const *text);
static void (*virtual_keyboard_field_canceled)(void);
static int flushed, canceled_calls, saved_calls;
static void event_manager_flush(void) { flushed++; }
static void platform_text_field(int on, const char *title, const char *text, int masked)
{ (void)on; (void)title; (void)text; (void)masked; }
static void saved(wchar_t const *text) { (void)text; saved_calls++; }
static void canceled(void) { canceled_calls++; }
''' + dispose + r'''
int main(void) {
    virtual_keyboard_field_caption = L"PASSWORD";
    virtual_keyboard_field_saved = saved;
    virtual_keyboard_field_canceled = canceled;
    virtual_keyboard_dispose();
    assert(canceled_calls == 1 && saved_calls == 0);
    assert(!virtual_keyboard_field_caption && !virtual_keyboard_field_saved && !virtual_keyboard_field_canceled);
    virtual_keyboard_dispose();
    assert(canceled_calls == 1);
    /* a profile name (no field) has nothing to tell */
    virtual_keyboard_field_canceled = canceled;
    virtual_keyboard_dispose();
    assert(canceled_calls == 1 && !virtual_keyboard_field_canceled);
    return 0;
}
'''


def test_disposing_the_letter_grid_ends_the_field_it_was_editing(tmp_path):
    run_probe(tmp_path, _dispose_probe(probe_source.function(KEYBOARD, "virtual_keyboard_dispose")))


def test_dispose_probe_fails_when_the_callbacks_outlive_the_grid(tmp_path):
    dispose = probe_source.mutated(probe_source.function(KEYBOARD, "virtual_keyboard_dispose"),
                                         "\t\tvirtual_keyboard_field_saved = NULL;\n\t\tvirtual_keyboard_field_canceled = NULL;\n"
                                         "\t\tif (canceled)", "\t\tif (canceled)")
    with pytest.raises(subprocess.CalledProcessError):
        run_probe(tmp_path, _dispose_probe(dispose))


# Fields whose maximum may exceed the letter grid's capacity (VIRTUAL_KEYBOARD_FIELD_LENGTH): the grid shows
# and edits the first part, and DONE on an unedited copy keeps the whole value.
GRID_CAPACITY_ALLOWLIST = {
    "code_screen.text": "DIRECT LINK: join codes are short; a full invite link comes from the clipboard",
    "direct_address": "DIRECT IP: addresses are short; a long host name comes from the clipboard or a keyboard",
}
TEXT_FIELD_CALLS = ("text_field_start", "text_field_begin", "text_field_begin_masked")


def _arguments(text, opening):
    """The top-level arguments of the call whose '(' is at opening."""
    depth, start, arguments = 0, opening + 1, []
    for index in range(opening, len(text)):
        if text[index] in "([{":
            depth += 1
        elif text[index] in ")]}":
            depth -= 1
            if depth == 0:
                arguments.append(text[start:index].strip())
                return arguments
        elif text[index] == "," and depth == 1:
            arguments.append(text[start:index].strip())
            start = index + 1
    raise AssertionError("unclosed call")


def _branches(expression):
    """The two results of a top-level 'a ? b : c', or the expression itself."""
    match = re.fullmatch(r"\s*[\w.]+\s*\?\s*(.+?)\s*:\s*(.+?)\s*", expression, re.S)
    return [match.group(1), match.group(2)] if match else [expression.strip()]


def _value(expression, menu_text, header_text):
    def array_length(name, kind):
        field = name.split(".")[-1]
        sizes = set()
        for found in re.finditer(rf"\b{field}\[(\w+)\]", menu_text):
            statement = menu_text[max(menu_text.rfind(c, 0, found.start()) for c in ";{}") + 1:found.start()]
            words = statement.replace("*", " ").split()
            element = next((word for word in ("wchar_t", "char") if word in words), None)
            if element and "=" not in statement and "(" not in statement:
                sizes.add((element, found.group(1)))
        assert sizes, f"no array named {field}"
        assert len({size for _, size in sizes}) == 1, sizes
        element, size = sizes.pop()
        assert kind == "NUMBEROF" or element == "char", f"sizeof on a {element} array {field}"
        return f"({size})"

    text = re.sub(r"\b(NUMBEROF|sizeof)\s*\(\s*([\w.]+)\s*\)", lambda m: array_length(m.group(2), m.group(1)), expression)
    for _ in range(8):
        def macro(match):
            name = match.group(0)
            for source in (menu_text, header_text):
                try:
                    line = probe_source.macro_in(source, name, "the source")
                except LookupError:
                    continue
                return f"({line.split(name, 1)[1].strip()})"
            return name
        text = re.sub(r"\b[A-Z_][A-Z0-9_]+\b", macro, text)
    assert re.fullmatch(r"[\d\s()+\-*/]+", text), f"cannot resolve {expression!r}: {text!r}"
    return eval(text)  # digits and arithmetic only, checked above


def _grid_capacity_findings(menu_text, header_text):
    capacity = _value("VIRTUAL_KEYBOARD_FIELD_LENGTH", menu_text, header_text)
    wrappers = {name: probe_source.function_in(menu_text, name, MENU) for name in TEXT_FIELD_CALLS}
    callers, over = [], []
    for match in re.finditer(rf"\b({'|'.join(TEXT_FIELD_CALLS)})\s*\(", probe_source.mask(menu_text)):
        line_start = menu_text.rfind("\n", 0, match.start()) + 1
        if menu_text[line_start:match.start()].strip().startswith("static"):
            continue  # a declaration or the definition
        if any(match.start() > menu_text.find(body) and match.start() < menu_text.find(body) + len(body)
               for body in wrappers.values()):
            continue  # the wrappers pass their own maximum on
        arguments = _arguments(menu_text, match.end() - 1)
        for field, maximum in zip(*(_branches(argument) for argument in arguments[1:3])):
            if len(_branches(arguments[1])) != len(_branches(arguments[2])):
                raise AssertionError(f"unpaired field and maximum: {arguments[1:3]}")
            callers.append(field)
            if _value(maximum, menu_text, header_text) > capacity and field not in GRID_CAPACITY_ALLOWLIST:
                over.append((field, maximum))
    return capacity, callers, over


def test_every_text_field_fits_the_letter_grid_or_is_allowlisted():
    capacity, callers, over = _grid_capacity_findings(probe_source.read(MENU), probe_source.read(HEADER))
    assert capacity == 31
    assert len(callers) >= 10, callers
    assert not over, over
    assert set(GRID_CAPACITY_ALLOWLIST) <= set(callers), "stale allowlist entries"


def test_grid_capacity_check_finds_a_field_past_the_grid():
    menu_text = probe_source.mutated(probe_source.read(MENU), "#define PASSWORD_LENGTH VIRTUAL_KEYBOARD_FIELD_LENGTH",
                                     "#define PASSWORD_LENGTH 32")
    _, _, over = _grid_capacity_findings(menu_text, probe_source.read(HEADER))
    assert ("multiplayer.game_password", "PASSWORD_LENGTH") in over, over
    assert ('""', "PASSWORD_LENGTH") in over, over


def test_every_kept_widget_is_let_go_when_it_is_deleted():
    """Bug class: a pointer kept to a deleted widget, whose memory the next screen's widgets reuse. Every widget the
    menu code keeps in file-scope state is named, by its state and member, in the engine's deletion hook."""
    text = probe_source.read(MENU)
    kept = {(name, member) for name, _, _, body in probe_source.static_variables_in(text)
            for member in probe_source.members_in(body, "struct widget_instance")}
    kept |= {(name.split("=")[0].strip(), "")
             for name in probe_source.members_in(text, "static struct widget_instance")}
    kept.discard(("last_screen", ""))  # only compared with the current screen's address, never read through
    assert {("text_field", "row"), ("map_list", "grid_list"), ("chip_bindings", "row")} <= kept
    hook = probe_source.function(ROOT / MENU, "ui_widget_port_widget_deleted")
    hook += probe_source.function(ROOT / MENU, "text_field_editing")
    missed = [f"{name}.{member}" for name, member in sorted(kept)
              if not re.search(rf"\b{name}(?:\[\w+\])?" + (rf"\.{member}\b" if member else r"\b"), hook)]
    assert not missed, missed
