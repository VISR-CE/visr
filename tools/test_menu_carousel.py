"""Run the production carousel's state, pointer, and render orchestration in C.

Game-data callbacks and drawing are narrow stubs; carousel functions come from
ui_widget.c so binding restoration and target clipping regressions execute here.
"""

from pathlib import Path
import subprocess
import tempfile
from unittest import SkipTest

from probekit import cc
from probekit import source as probe_source

ROOT = Path(__file__).resolve().parents[1]


PREAMBLE = r'''
#include <assert.h>
#include <stdio.h>
#include <string.h>
#include "halo_ui_carousel.h"
typedef int boolean;
#define TRUE 1
#define FALSE 0
#define MIN(a,b) ((a)<(b)?(a):(b))
#define MAX(a,b) ((a)>(b)?(a):(b))
#define csmemset memset
#define _ui_widget_type_spinner_list 1
#define _ui_audio_feedback_flag_failure 1
typedef struct { short y0,x0,y1,x1; } rectangle2d;
typedef struct { short x,y; } point2d;
struct ui_widget_definition { struct {int count;} child_widgets; rectangle2d bounds,list_header_bounds,list_footer_bounds; };
struct widget_instance { long creation_time; int type,definition_tag_index; short horizontal_offset,vertical_offset; struct {struct {short selected_index;int number_of_items;} list;} parameters; struct widget_instance *child,*next,*focused_child,*parent; struct {int number_of_sprite_frames,current_frame_index;} animation; int visible,bound,disabled,can_receive; };
static struct ui_widget_definition defs[4];
static unsigned long now;
static struct { unsigned long current_system_milliseconds; } widget_globals;
static unsigned long system_milliseconds(void) { return now; }
static struct ui_widget_definition *ui_widget_definition_get(int i) { return &defs[i]; }
static struct widget_instance *widget_instance_get_nth_child(struct widget_instance *w,int n) { w=w->child; while(w && n-->0)w=w->next; return w; }
static void widget_instance_give_focus_directly(struct widget_instance *w,struct widget_instance *c){w->focused_child=c;}
static boolean widget_instance_can_receive_events(struct widget_instance *w) {return w->can_receive;}
static void ui_play_audio_feedback_sound(int s){(void)s;}
enum { _ui_mouse_target_item, _ui_mouse_target_value, _ui_mouse_target_list_slot, _ui_mouse_target_carousel_peek, _ui_mouse_target_button, _ui_mouse_target_action };
#define ABS(a) ((a)<0?-(a):(a))
static long ui_redraw_touch_target_units(void) { return 0; }
struct ui_mouse_target { struct widget_instance *widget; rectangle2d bounds; short kind,button_index; };
#define UI_MOUSE_MAXIMUM_TARGETS 64
static struct ui_mouse_target ui_mouse_targets[64];
static int ui_mouse_target_count,ui_mouse_noting_targets=1,ui_mouse_click_pending;
struct halo_ui_pointer { int x,y,radius,down,held,wheel_steps,left_clicks; };
'''


STUBS = r'''
static int controls;
static int ui_last_pointer_finger = -1;
struct halo_menu_screen { long x0,y0,x1,y1,safe_x0,safe_y0,safe_x1,safe_y1; };
static void halo_screen_menu_screen_rect(int zoomed, struct halo_menu_screen *s) {(void)zoomed;*s=(struct halo_menu_screen){-60,0,700,480,-50,0,690,480};}
static int halo_menu_pointer_controls(void) { return controls; }
static int a_presses;
#define _gamepad_analog_button_a 0
static void ui_mouse_press(int button) {assert(button==_gamepad_analog_button_a);a_presses++;}
static void ui_mouse_give_focus(struct widget_instance *w) {(void)w;}
static int step_to_slot_calls;
static short ui_mouse_radius;
static void ui_mouse_step_list_to_slot(struct widget_instance *slot) {(void)slot;step_to_slot_calls++;}
static int drawn[64],drawn_count;
static void ui_carousel_rebind(struct widget_instance *w) { int slot=0; for(struct widget_instance*c=w->child;c;c=c->next) c->bound=ui_widget_port_carousel_first(w)+slot++; }
static void spinner_list_update(struct widget_instance *w) { for(struct widget_instance*c=w->child;c;c=c->next)c->animation.current_frame_index=c==w->focused_child; }
static void widget_instance_render_recursive(struct widget_instance *w,rectangle2d *r,point2d o,boolean f,boolean fx) {(void)r;(void)o;(void)f;(void)fx;drawn[drawn_count++]=w->bound;}
'''


CHECKS = r'''
int main(void) {
 struct widget_instance w={0},c[3]={{0}};
 defs[0].child_widgets.count=3;
 for(int i=0;i<3;i++){c[i].definition_tag_index=i+1;c[i].parent=&w;c[i].visible=1;c[i].animation.number_of_sprite_frames=2;defs[i+1].bounds=(rectangle2d){100,38,300,196}; if(i<2)c[i].next=&c[i+1];}
 w.can_receive=1;w.type=1;w.child=c;w.focused_child=&c[2];w.parameters.list.selected_index=2;w.parameters.list.number_of_items=10;
 struct ui_carousel_state *state=ui_carousel_state(&w);
 state->first=state->binding_first=0;halo_ui_drag_reset(&state->drag,0);
 assert(ui_carousel_controller_move(&w,1));assert(w.parameters.list.selected_index==3 && state->first==1 && w.focused_child==&c[2]);
 halo_ui_drag_reset(&state->drag,2*167);state->first=state->binding_first=2;w.parameters.list.selected_index=3;w.focused_child=&c[1];
 ui_carousel_render(&w,(point2d){0,0});
 assert(drawn_count==5);for(int i=0;i<5;i++)assert(drawn[i]==i+1);
 assert(state->binding_first==2 && w.parameters.list.selected_index==3 && w.focused_child==&c[1] && ui_carousel_clip==NULL && ui_mouse_noting_targets);
 assert(ui_mouse_target_count==3);for(int i=0;i<3;i++)assert(ui_mouse_targets[i].button_index==i+2);
 struct halo_ui_pointer p={.x=250,.y=150,.down=1,.held=1};
 assert(ui_carousel_pointer(&p));assert(w.parameters.list.selected_index==3 && state->drag.state==HALO_UI_DRAG_PRESSED);
 p.x=230;now+=16;assert(ui_carousel_pointer(&p));p.x=0;now+=16;assert(ui_carousel_pointer(&p));
 p.down=0;p.held=0;p.left_clicks=1;p.wheel_steps=1;ui_mouse_click_pending=1;now+=16;assert(ui_carousel_pointer(&p));assert(!p.left_clicks && !p.wheel_steps && !ui_carousel_capture && !ui_mouse_click_pending);
 halo_ui_drag_reset(&state->drag,7*167);w.parameters.list.number_of_items=3;now+=16;widget_globals.current_system_milliseconds=now;ui_carousel_tick(&w);assert(state->drag.offset==0 && state->first==0);

 /* A tap-release leaves exactly the host click for ordinary target dispatch. */
 p=(struct halo_ui_pointer){.x=250,.y=150,.down=1,.held=1};now+=16;assert(ui_carousel_pointer(&p));
 p.x=256;p.y=154;p.down=0;p.held=0;p.left_clicks=1;ui_mouse_click_pending=1;now+=16;assert(ui_carousel_pointer(&p));assert(p.left_clicks==1 && ui_mouse_click_pending);
 /* Multiple render calls within one menu frame cannot accelerate a glide. */
 w.parameters.list.number_of_items=10;halo_ui_drag_reset(&state->drag,0);halo_ui_drag_glide(&state->drag,167);widget_globals.current_system_milliseconds+=16;
 ui_carousel_tick(&w);float once=state->drag.offset;ui_carousel_tick(&w);assert(state->drag.offset==once);

 /* A narrower frame clips both peeks and full-card targets to the drawn band. */
 halo_ui_drag_reset(&state->drag,2*167);state->first=state->binding_first=2;
 state->frame=(rectangle2d){120,100,250,600};ui_mouse_target_count=0;
 ui_mouse_note_carousel_peeks(&w,(point2d){0,0});
 assert(ui_mouse_target_count==2);
 assert(ui_mouse_targets[0].bounds.x0==100 && ui_mouse_targets[0].bounds.x1==232);
 assert(ui_mouse_targets[0].button_index==-1);
 assert(ui_mouse_targets[1].bounds.x0==575 && ui_mouse_targets[1].bounds.x1==600);
 assert(ui_mouse_targets[1].button_index==1);
 ui_carousel_render(&w,(point2d){0,0});assert(ui_mouse_target_count==4);
 for(int i=0;i<4;i++) {
  rectangle2d r=ui_mouse_targets[i].bounds;
  assert(r.x0>=100 && r.x1<=600 && r.y0==120 && r.y1==250);
 }
 assert(ui_mouse_targets[2].button_index==3 && ui_mouse_targets[3].button_index==4);
 /* The two large arrows sit outside the outermost visible card (a faded peek included), gap units clear of it, on
    every input but touch (controls 2), one step each way like a peek tap, and not at all for a list that fits. */
 defs[0].list_header_bounds=(rectangle2d){190,10,230,50};defs[0].list_footer_bounds=(rectangle2d){190,600,230,640};
 for(controls=0;controls<=2;controls++){
  ui_mouse_target_count=0;ui_mouse_note_carousel_peeks(&w,(point2d){0,0});
  int arrows=0,left=-1,right=-1,minx=10000,maxx=-10000;
  for(int i=0;i<ui_mouse_target_count;i++){
   rectangle2d r=ui_mouse_targets[i].bounds;
   if(r.y0==190){arrows++;assert(r.x1-r.x0==40&&ui_mouse_targets[i].kind==_ui_mouse_target_carousel_peek&&(ui_mouse_targets[i].button_index==-1||ui_mouse_targets[i].button_index==1));if(ui_mouse_targets[i].button_index<0)left=i;else right=i;}
   else{if(r.x0<minx)minx=r.x0;if(r.x1>maxx)maxx=r.x1;}
  }
  assert(arrows==(controls==2?0:2));
  if(controls!=2){
   assert(ui_mouse_targets[left].bounds.x1==minx-(int)HALO_UI_CAROUSEL_ARROW_GAP);
   assert(ui_mouse_targets[right].bounds.x0==maxx+(int)HALO_UI_CAROUSEL_ARROW_GAP);
  }
 }
 /* a mouse shown with touch glyphs (a mouse-only device's legend pills) still gets both arrows; a finger or an unknown pointer on touch controls does not */
 controls=2;ui_last_pointer_finger=0;ui_mouse_target_count=0;ui_mouse_note_carousel_peeks(&w,(point2d){0,0});
 {int arrows=0;for(long k=0;k<ui_mouse_target_count;k++)if(ui_mouse_targets[k].kind==_ui_mouse_target_carousel_peek && (ui_mouse_targets[k].button_index==-1||ui_mouse_targets[k].button_index==1)) arrows++;assert(arrows>=2);}
 ui_last_pointer_finger=1;ui_mouse_target_count=0;ui_mouse_note_carousel_peeks(&w,(point2d){0,0});
 {int hidden=1;rectangle2d a;for(int side=-1;side<=1;side+=2)if(ui_carousel_arrow_bounds(&w,&defs[0],(point2d){0,0},side,&a))hidden=0;assert(hidden);}
 ui_last_pointer_finger=-1;{rectangle2d a;assert(!ui_carousel_arrow_bounds(&w,&defs[0],(point2d){0,0},1,&a));}
 ui_last_pointer_finger=0;{rectangle2d a;assert(ui_carousel_arrow_bounds(&w,&defs[0],(point2d){0,0},1,&a));}
 ui_last_pointer_finger=-1;
 /* a peek appearing moves its side's arrow: scrolled to the end there is no right peek, and the arrow follows the last card */
 controls=0;halo_ui_drag_reset(&state->drag,7*167);state->first=state->binding_first=7;state->frame=(rectangle2d){120,0,250,640};
 {rectangle2d a;assert(ui_carousel_arrow_bounds(&w,&defs[0],(point2d){0,0},1,&a));
  assert(a.x0==(int)roundf(halo_ui_carousel_item_x(9,7.0f,10)+HALO_UI_CAROUSEL_CARD_WIDTH+HALO_UI_CAROUSEL_ARROW_GAP));}
 halo_ui_drag_reset(&state->drag,2*167);state->first=state->binding_first=2;state->frame=(rectangle2d){120,100,250,600};
 controls=0;w.parameters.list.number_of_items=3;ui_mouse_target_count=0;ui_mouse_note_carousel_peeks(&w,(point2d){0,0});assert(ui_mouse_target_count==0);
 w.parameters.list.number_of_items=10;
 ui_mouse_target_count=0;
 /* Disabled lists and lists without events do not create full-card targets. */
 ui_mouse_target_count=0;w.disabled=1;ui_carousel_render(&w,(point2d){0,0});assert(ui_mouse_target_count==0);
 w.disabled=0;w.can_receive=0;ui_carousel_render(&w,(point2d){0,0});assert(ui_mouse_target_count==0);
 w.can_receive=1;c[0].disabled=1;ui_carousel_render(&w,(point2d){0,0});
 assert(ui_mouse_target_count>0);
 for(int i=0;i<ui_mouse_target_count;i++)assert(!ui_mouse_targets[i].widget->disabled);
 c[0].disabled=0;
 /* Direct activation selects an absolute item and posts exactly one A. */
 struct ui_mouse_target tap={.widget=&c[0],.button_index=4};
 ui_carousel_activate(&tap);assert(w.parameters.list.selected_index==4 && w.focused_child==&c[2] && a_presses==1);
 ui_carousel_peek(&w,1);assert(state->drag.target==3*167 && w.parameters.list.selected_index==4 && a_presses==1);
 ui_carousel_forget(&w);assert(!ui_carousel_capture);
 /* Class: mouse hover on any carousel layout. The card under the pointer, by its drawn rectangle, is the
    focused item at every step; gaps, margins, and peeks change nothing; hovering never presses, steps through
    neighbors, or posts a step; the same spot again changes nothing. */
 {
  static const int counts[]={3,2,10};static const float offsets[]={0,2*167,100,7*167,3.5f*167};
  for(int ci=0;ci<3;ci++)for(int oi=0;oi<5;oi++){
   state=ui_carousel_state(&w);
   int count=counts[ci];float offset=count>3?offsets[oi]:0;
   if(count<=3&&oi>0)continue;
   w.parameters.list.number_of_items=count;w.can_receive=1;w.disabled=0;c[0].disabled=0;
   halo_ui_drag_reset(&state->drag,offset);
   state->first=state->binding_first=halo_ui_carousel_settled_first(offset,count);
   state->frame=(rectangle2d){100,0,300,640};
   w.parameters.list.selected_index=state->first;w.focused_child=&c[0];
   ui_mouse_target_count=0;ui_carousel_render(&w,(point2d){0,0});
   /* The touch commits give a picker zones that take half of each gap and run to the frame's edges; a mouse
      over them must still focus only by the drawn card. */
   if(count<=3)for(int i=0;i<ui_mouse_target_count;i++){
    float left=halo_ui_carousel_item_x(ui_mouse_targets[i].button_index,0,count),gap=167-158;
    ui_mouse_targets[i].bounds.x0=ui_mouse_targets[i].button_index==0?0:(short)roundf(left-gap*0.5f);
    ui_mouse_targets[i].bounds.x1=ui_mouse_targets[i].button_index==count-1?640:(short)roundf(left+167-gap*0.5f);
   }
   int presses=a_presses;
   for(int x=0;x<640;x++){
    int before=w.parameters.list.selected_index,expect=-1;
    int begin,end;halo_ui_carousel_visible_range(offset/167.0f,count,&begin,&end);
    for(int item=begin;item<end;item++){
     float left=halo_ui_carousel_item_x(item,offset/167.0f,count);
     int l=(int)roundf(left);
     if(x>=l&&x<l+158&&l>=0&&l+158<=640)expect=item;
    }
    struct ui_mouse_target *t=ui_mouse_target_at((short)x,200);
    if(t&&t->kind==_ui_mouse_target_list_slot){
     ui_mouse_focus_slot_target(t,(short)x);
     if(expect==-1){assert(w.parameters.list.selected_index==before);continue;}
     assert(expect==t->button_index && w.parameters.list.selected_index==expect);
     int again=w.parameters.list.selected_index,first=state->first;
     ui_mouse_focus_slot_target(t,(short)x);assert(w.parameters.list.selected_index==again && state->first==first);
     assert(w.focused_child==widget_instance_get_nth_child(&w,expect-state->first));
    }else{
     assert(expect==-1 || (t&&t->kind==_ui_mouse_target_carousel_peek));
     assert(w.parameters.list.selected_index==before);
    }
   }
   assert(a_presses==presses && step_to_slot_calls==0);
  }
 }
 puts("extracted carousel integration probe: ok");
}
'''


def test_carousel_production_integration():
    if not cc.available():
        raise SkipTest("A C compiler is required for the carousel integration probe")
    source = (ROOT / "source/interface/ui_widget.c").read_text()
    start = source.index("/* port: three reusable widgets")
    assert source.index("#define widget_globals ") < start
    end = source.index("/* port: carousel state helpers end. */", start)
    harness = "\n".join((
        PREAMBLE,
        source[start:end],
        STUBS,
        "enum halo_menu_focus_item { HALO_MENU_FOCUS_ROW, HALO_MENU_FOCUS_CARD };",
        probe_source.function_in(source, "ui_widget_port_draws_focus", "ui_widget.c"),
        probe_source.function_in(source, "ui_list_focus_item", "ui_widget.c"),
        probe_source.function_in(source, "ui_list_child_draws_focus", "ui_widget.c"),
        probe_source.function_in(source, "ui_carousel_pointer", "ui_widget.c"),
        probe_source.function_in(source, "ui_input_is_finger", "ui_widget.c"),
        probe_source.function_in(source, "ui_carousel_arrow_bounds", "ui_widget.c"),
        probe_source.function_in(source, "ui_mouse_note_carousel_peeks", "ui_widget.c"),
        probe_source.function_in(source, "ui_carousel_render", "ui_widget.c"),
        probe_source.function_in(source, "ui_carousel_activate", "ui_widget.c"),
        probe_source.function_in(source, "ui_carousel_peek", "ui_widget.c"),
        probe_source.function_in(source, "ui_mouse_distance_squared", "ui_widget.c"),
        probe_source.function_in(source, "ui_mouse_target_at", "ui_widget.c"),
        probe_source.function_in(source, "ui_mouse_focus_slot_target", "ui_widget.c"),
        CHECKS,
    ))
    with tempfile.TemporaryDirectory() as directory:
        probe = Path(directory) / "probe.c"
        binary = Path(directory) / "probe"
        probe.write_text(harness)
        cc.build([probe], output=binary, includes=[ROOT / "port/runtime/include"], extra_warnings=True, sanitize=True,
                 options=["-O2"], port_stubs=True)
        subprocess.run([str(binary)], check=True)


def test_hover_during_carousel_drag_does_not_move_focus():
    source = (ROOT / "source/interface/ui_widget.c").read_text()
    handler = probe_source.mask(probe_source.function_in(source, "ui_widgets_process_mouse", "ui_widget.c"), strings=False)
    case = handler.index("case _ui_mouse_target_list_slot:", handler.index("target = ui_mouse_target_at(ui_mouse_hover_x"))
    body = handler[case:handler.index("ui_mouse_focus_slot_target(", case)]
    for guard in ("ui_mouse_hover_dragging", "ui_carousel_capture"):
        assert guard in body, guard + " must be checked before a hovered slot takes focus"
        assert "break;" in body[body.index(guard):], guard + " must leave the case before focus moves"


def test_pointer_kind_is_declared_before_its_first_use():
    source = probe_source.mask((ROOT / "source/interface/ui_widget.c").read_text(), strings=False)
    first = source.index("ui_last_pointer_finger")
    assert source[:first].endswith("static int "), "the first mention must be the declaration (a use above it fails to compile)"


def test_carousel_arrows_draw_after_cards():
    source = (ROOT / "source/interface/ui_widget.c").read_text()
    render = probe_source.function_in(source, "widget_instance_render_recursive", "ui_widget.c")
    assert probe_source.calls_in_order(render, "ui_carousel_render(widget, offset);", "ui_carousel_draw_arrows(widget, definition"), \
        "the arrows must draw after the cards"
    assert "ui_carousel_draw_arrows(" not in probe_source.function_in(source, "widget_instance_render_spinner_list", "ui_widget.c")


if __name__ == "__main__":
    test_carousel_production_integration()
    test_hover_during_carousel_drag_does_not_move_focus()
    test_pointer_kind_is_declared_before_its_first_use()
    test_carousel_arrows_draw_after_cards()
