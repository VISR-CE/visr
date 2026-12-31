"""The event poll asks whether the system text prompt is up once per event: the answer must follow every change to the
prompt and never wait for the main thread."""
import subprocess
import sys

import pytest

from probekit import cc, source as probe_source

HARNESS = r'''
#import <Foundation/Foundation.h>
#include <assert.h>
#include <stdatomic.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#define SDL_strlcpy strlcpy
#define SDL_PROP_WINDOW_UIKIT_WINDOW_POINTER "window"
typedef struct SDL_Window SDL_Window;

/* fakes: the parts of UIKit the prompt uses; an action keeps its handler so the test can tap it */
enum { UIAlertControllerStyleAlert, UIAlertActionStyleCancel, UIAlertActionStyleDefault, UIReturnKeyGo,
    UIKeyboardTypeNumbersAndPunctuation, UIKeyboardTypeASCIICapable, UITextAutocorrectionTypeNo,
    UITextAutocapitalizationTypeNone, UITextSpellCheckingTypeNo };
@class UITextField;
@protocol UITextFieldDelegate @end
@interface UITextField : NSObject
@property(nonatomic, copy) NSString *text;
@property(nonatomic) BOOL secureTextEntry;
@property(nonatomic) int keyboardType, autocorrectionType, autocapitalizationType, spellCheckingType, returnKeyType;
@property(nonatomic, weak) id<UITextFieldDelegate> delegate;
- (void)becomeFirstResponder;
@end
@implementation UITextField
- (void)becomeFirstResponder {}
@end
@class UIAlertAction;
@interface UIAlertAction : NSObject
@property(nonatomic, copy) void (^handler)(UIAlertAction *);
@end
@implementation UIAlertAction
+ (instancetype)actionWithTitle:(NSString *)title style:(int)style handler:(void (^)(UIAlertAction *))handler {
    UIAlertAction *action = [self new]; action.handler = handler; return action;
}
@end
@interface UIViewController : NSObject
@property(nonatomic, strong) UIViewController *presentedViewController;
@end
@implementation UIViewController
- (void)presentViewController:(UIViewController *)shown animated:(BOOL)animated completion:(void (^)(void))done
{ self.presentedViewController = shown; if (done) done(); }
- (void)dismissViewControllerAnimated:(BOOL)animated completion:(void (^)(void))done
{ extern UIViewController *root; root.presentedViewController = nil; if (done) done(); }
@end
@interface UIAlertController : UIViewController
@property(nonatomic, strong) NSMutableArray<UITextField *> *textFields;
@property(nonatomic, strong) NSMutableArray<UIAlertAction *> *actions;
@end
@implementation UIAlertController
+ (instancetype)alertControllerWithTitle:(NSString *)title message:(NSString *)message preferredStyle:(int)style {
    UIAlertController *alert = [self new]; alert.textFields = [NSMutableArray new]; alert.actions = [NSMutableArray new];
    return alert;
}
- (void)addTextFieldWithConfigurationHandler:(void (^)(UITextField *))configure
{ UITextField *field = [UITextField new]; [self.textFields addObject:field]; configure(field); }
- (void)addAction:(UIAlertAction *)action { [self.actions addObject:action]; }
@end
@interface UIWindow : NSObject
@property(nonatomic, strong) UIViewController *rootViewController;
@end
@implementation UIWindow
@end
UIViewController *root;
static UIWindow *window;
/* fake: the test's one window */
static SDL_Window *host_sdl_window(void) { return (SDL_Window *)1; }
static int SDL_GetWindowProperties(SDL_Window *w) { return 1; }
static void *SDL_GetPointerProperty(int properties, const char *name, void *fallback) { return (__bridge void *)window; }

static int on_main, waits;
/* fake: the test is the game's thread */
static int host_on_main_thread(void) { return on_main; }
/* fake: runs the block as main and counts the wait */
static void host_main_sync(dispatch_block_t block)
{ int before = on_main; waits += !on_main; on_main = 1; block(); on_main = before; }

__PRODUCTION__

/* as the poll asks it, many times in a frame */
static int asked(void)
{
    int before = waits, active = 0, i;
    for (i = 0; i < 100; i++) active = host_menu_text_active();
    printf("waits for main in 100 questions: %d\n", waits - before);
    assert(waits == before);
    return active;
}

/* the prompt's field for a kind, under a title that says something else */
static UITextField *field_for(const char *title, int kind)
{
    static UITextField *field;
    assert(host_menu_text_prompt(1, title, "1", kind));
    field = menu_text.alert.textFields.firstObject;
    host_menu_text_prompt(0, NULL, NULL, 0);
    return field;
}

int main(void) { @autoreleasepool {
    char answer[16];
    int way;

    window = [UIWindow new];
    window.rootViewController = root = [UIViewController new];
    assert(!asked());
    /* Cancel, Done, Return and the game taking the prompt down itself */
    for (way = 0; way < 4; way++) {
        assert(host_menu_text_prompt(1, "Name", "Chief", 0));
        assert(asked());
        assert(!host_menu_text_result(answer, sizeof answer));
        assert(asked());
        if (way < 2) menu_text.alert.actions[way].handler(menu_text.alert.actions[way]);
        else if (way == 2) [menu_text textFieldShouldReturn:menu_text.alert.textFields.firstObject];
        if (way < 3) {
            assert(!asked());
            assert(host_menu_text_result(answer, sizeof answer) == 2 + way && !strcmp(answer, "Chief"));
        }
        host_menu_text_prompt(0, NULL, NULL, 0);
        assert(!asked());
    }
    /* the caller's kind picks the keyboard and hides the text; the title never does */
    assert(field_for("Name", HALO_TEXT_FIELD_NUMBER).keyboardType == UIKeyboardTypeNumbersAndPunctuation);
    assert(!field_for("Name", HALO_TEXT_FIELD_NUMBER).secureTextEntry);
    assert(field_for("Server Port", HALO_TEXT_FIELD_PLAIN).keyboardType == UIKeyboardTypeASCIICapable);
    assert(field_for("Name", HALO_TEXT_FIELD_PASSWORD).secureTextEntry);
    assert(!field_for("Password", HALO_TEXT_FIELD_PLAIN).secureTextEntry);
    /* something else is on screen: no prompt goes up */
    root.presentedViewController = [UIViewController new];
    assert(!host_menu_text_prompt(1, "Name", "", 0));
    assert(!asked());
} return 0; }
'''


@pytest.mark.skipif(sys.platform != "darwin" or not cc.available(apple=True), reason="Foundation probe requires macOS")
def test_the_poll_follows_the_text_prompt_without_waiting_for_main(tmp_path):
    production = probe_source.region("port/ios/host/host_menu_pointer.m", "menu-text-prompt")
    path = tmp_path / "menu_text.m"
    headers = ["port/ios/host/host_player_text.h", "port/runtime/include/halo_text_field.h"]
    path.write_text("".join(f'#include "{probe_source.ROOT / header}"\n' for header in headers) + HARNESS.replace("__PRODUCTION__", production))
    binary = tmp_path / "menu_text"
    cc.build([path], output=binary, apple=True, options=["-fobjc-arc", "-fblocks", "-framework", "Foundation"],
             host_stubs=True)
    done = subprocess.run([str(binary)], capture_output=True, text=True)
    assert done.returncode == 0, done.stdout + done.stderr
