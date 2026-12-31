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
enum { _widget_pass_unhandled_events_to_children_bit = 3 };
#define TEST_FLAG(flags,bit) ((flags)>>(bit)&1)
struct ui_widget_definition { struct {int count;} child_widgets,event_handlers; unsigned long flags; rectangle2d bounds,list_header_bounds,list_footer_bounds; struct {int index;} list_header_bitmap,list_footer_bitmap; };
typedef float real;
struct bitmap_data { int id; };
struct rasterizer_dynamic_screen_geometry_parameters { int unused; };
static struct bitmap_data bitmaps[2];
static int arrows_drawn[2],arrows_drawn_count;
static struct bitmap_data *bitmap_group_get_bitmap_from_sequence(int group,int sequence,int frame){(void)sequence;(void)frame;return &bitmaps[group==1];}
static long fast_ftol(float v){return (long)v;}
static void draw_bitmap_in_rect(struct bitmap_data *b,rectangle2d *r,rectangle2d *r2,rectangle2d *clip,unsigned long color,struct rasterizer_dynamic_screen_geometry_parameters *p,boolean f){(void)r;(void)r2;(void)clip;(void)color;(void)p;(void)f;arrows_drawn[arrows_drawn_count++]=b==&bitmaps[1];}
struct widget_instance { long creation_time; int type,definition_tag_index; short horizontal_offset,vertical_offset; struct {struct {short selected_index,last_list_tab_direction;int number_of_items;} list;} parameters; struct widget_instance *child,*next,*focused_child,*parent; struct {int number_of_sprite_frames,current_frame_index;} animation; int visible,bound,disabled,can_receive; };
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
#define SIGN(a) ((a)<0?-1:(a)>0?1:0)
static long ui_redraw_touch_target_units(void) { return 0; }
struct ui_mouse_target { struct widget_instance *widget; rectangle2d bounds; short kind,button_index; };
#define UI_MOUSE_MAXIMUM_TARGETS 64
static struct ui_mouse_target ui_mouse_targets[64];
static int ui_mouse_target_count,ui_mouse_noting_targets=1,ui_mouse_click_pending;
struct halo_ui_pointer { int x,y,radius,down,held,wheel_steps,left_clicks; };
'''


STUBS = r'''
static int controls;
struct halo_menu_screen { long x0,y0,x1,y1,safe_x0,safe_y0,safe_x1,safe_y1; };
static void halo_screen_menu_screen_rect(int zoomed, struct halo_menu_screen *s) {(void)zoomed;*s=(struct halo_menu_screen){-60,0,700,480,-50,0,690,480};}
static int halo_menu_pointer_controls(void) { return controls; }
static int a_presses;
#define _gamepad_analog_button_a 0
static void ui_mouse_press(int button) {assert(button==_gamepad_analog_button_a);a_presses++;}
static void ui_mouse_give_focus(struct widget_instance *w) {(void)w;}
static int step_to_slot_calls;
static short ui_mouse_radius;
static boolean ui_pointer_is_finger(void) { return ui_mouse_radius > 0; }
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
 /* An arrow hides at the end of the list it cannot step toward: the left at the first card, the right at the last,
    for every input but touch; the other side's arrow stays and follows the outermost card. */
 controls=0;state->frame=(rectangle2d){120,0,250,640};
 for(controls=0;controls<=1;controls++){
  rectangle2d a;
  halo_ui_drag_reset(&state->drag,0);state->first=state->binding_first=0;
  assert(!ui_carousel_arrow_bounds(&w,&defs[0],(point2d){0,0},-1,&a));assert(ui_carousel_arrow_bounds(&w,&defs[0],(point2d){0,0},1,&a));
  halo_ui_drag_reset(&state->drag,7*167);state->first=state->binding_first=7;
  assert(ui_carousel_arrow_bounds(&w,&defs[0],(point2d){0,0},-1,&a));assert(!ui_carousel_arrow_bounds(&w,&defs[0],(point2d){0,0},1,&a));
  ui_mouse_target_count=0;ui_mouse_note_carousel_peeks(&w,(point2d){0,0});
  {int arrows=0;for(int i=0;i<ui_mouse_target_count;i++)if(ui_mouse_targets[i].bounds.y0==190)arrows++;assert(arrows==1);}
  halo_ui_drag_reset(&state->drag,3*167);state->first=state->binding_first=3;
  assert(ui_carousel_arrow_bounds(&w,&defs[0],(point2d){0,0},-1,&a)&&ui_carousel_arrow_bounds(&w,&defs[0],(point2d){0,0},1,&a));
 }
 controls=0;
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
   int presses=a_presses;
   for(int x=0;x<640;x++){
    int before=w.parameters.list.selected_index,expect=-1;
    int begin,end;halo_ui_carousel_visible_range(offset/167.0f,count,&begin,&end);
    for(int item=begin;item<end;item++){
     rectangle2d card;ui_carousel_card_rect(&w,item,(point2d){0,0},&card);
     if(x>=card.x0&&x<card.x1&&card.x0>=0&&card.x1<=640)expect=item;
    }
    struct ui_mouse_target *t=ui_mouse_target_at((short)x,200);
    if(t&&t->kind==_ui_mouse_target_list_slot){
     boolean took=ui_mouse_focus_slot_target(t,(short)x);
     assert(took==(expect!=-1));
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

 /* A finger (a touch radius) focuses through a card's whole zone, which the mouse's drawn rectangle does not. */
 {
  state=ui_carousel_state(&w);w.parameters.list.number_of_items=10;halo_ui_drag_reset(&state->drag,0);state->first=state->binding_first=0;
  state->frame=(rectangle2d){100,0,300,640};w.parameters.list.selected_index=0;w.focused_child=&c[0];
  ui_mouse_target_count=0;ui_carousel_render(&w,(point2d){0,0});
  struct ui_mouse_target *t=ui_mouse_target_at(300,200);assert(t&&t->kind==_ui_mouse_target_list_slot);
  rectangle2d card;ui_carousel_card_rect(&w,t->button_index,(point2d){0,0},&card);
  short gap_x=(short)(card.x1+2);ui_mouse_radius=0;assert(!ui_mouse_focus_slot_target(t,gap_x));
  ui_mouse_radius=6;assert(ui_mouse_focus_slot_target(t,gap_x)&&w.parameters.list.selected_index==t->button_index);ui_mouse_radius=0;
 }
 /* A strip on its way somewhere keeps its window: the cards in it take hover focus at once, a drawn card outside
    it waits (focusing it would rebind the cards and turn the glide around). The glide starts through the production
    peek, as a tap on an arrow does. */
 {
  state=ui_carousel_state(&w);w.parameters.list.number_of_items=10;halo_ui_drag_reset(&state->drag,0);state->first=state->binding_first=0;
  w.parameters.list.selected_index=0;w.focused_child=&c[0];state->frame=(rectangle2d){100,0,300,640};
  for(int k=0;k<4;k++)ui_carousel_peek(&w,1);
  assert(state->first==4 && state->drag.state==HALO_UI_DRAG_SETTLING);
  widget_globals.current_system_milliseconds+=48;now+=48;ui_carousel_tick(&w);
  assert(state->drag.offset>0 && state->drag.offset<4*167);
  ui_mouse_target_count=0;ui_carousel_render(&w,(point2d){0,0});
  int in_window=0,outside=0;
  for(int i=0;i<ui_mouse_target_count;i++){
   struct ui_mouse_target *t=&ui_mouse_targets[i];if(t->kind!=_ui_mouse_target_list_slot)continue;
   rectangle2d card;ui_carousel_card_rect(&w,t->button_index,(point2d){0,0},&card);
   int before=w.parameters.list.selected_index,inside=t->button_index>=state->first&&t->button_index<=state->first+2;
   boolean took=ui_mouse_focus_slot_target(t,(short)((card.x0+card.x1)/2));
   assert(took==inside);
   if(inside){assert(w.parameters.list.selected_index==t->button_index);in_window++;}
   else{assert(w.parameters.list.selected_index==before && state->first==4 && state->drag.target==4*167);outside++;}
  }
  assert(in_window>0 && outside>0);
 }
 /* The drawing asks the same rule as the pointer's targets: the arrows it draws are the arrows that can be hit, so a
    draw that ignored the end rule or touch would show a dead or a wrong arrow. Header bitmap 0 is the left, 1 the right. */
 defs[0].list_header_bitmap.index=0;defs[0].list_footer_bitmap.index=1;
 for(controls=0;controls<=2;controls++){
  static const float scrolls[]={0,3,7};
  for(int k=0;k<3;k++){
   rectangle2d clip={0,-60,480,700};
   state=ui_carousel_state(&w);halo_ui_drag_reset(&state->drag,scrolls[k]*167);state->first=state->binding_first=(int)scrolls[k];
   arrows_drawn_count=0;ui_carousel_draw_arrows(&w,&defs[0],&clip,(point2d){0,0},1.0f);
   if(controls==2)assert(arrows_drawn_count==0);
   else if(k==0){assert(arrows_drawn_count==1&&arrows_drawn[0]==1);}
   else if(k==2){assert(arrows_drawn_count==1&&arrows_drawn[0]==0);}
   else assert(arrows_drawn_count==2);
  }
 }
 controls=0;
 /* The arrow a step goes toward shows its pressed frame, then returns to rest: for a peek or arrow tap, and for a
    controller move, on the right side. */
 {
  long header,footer;
  w.parameters.list.last_list_tab_direction=0;ui_carousel_peek(&w,1);
  ui_list_arrow_frames(&w,&header,&footer);assert(header==0&&footer==1);
  for(int k=0;k<40;k++)ui_list_arrow_frames(&w,&header,&footer);assert(header==0&&footer==0);
  ui_carousel_peek(&w,-1);ui_list_arrow_frames(&w,&header,&footer);assert(header==1&&footer==0);
  for(int k=0;k<40;k++)ui_list_arrow_frames(&w,&header,&footer);assert(header==0&&footer==0);
  state=ui_carousel_state(&w);halo_ui_drag_reset(&state->drag,3*167);state->first=state->binding_first=3;
  w.parameters.list.selected_index=4;w.focused_child=&c[1];
  assert(ui_carousel_controller_move(&w,-1));ui_list_arrow_frames(&w,&header,&footer);assert(header==1&&footer==0);
  for(int k=0;k<40;k++)ui_list_arrow_frames(&w,&header,&footer);assert(header==0&&footer==0);
  assert(ui_carousel_controller_move(&w,1));ui_list_arrow_frames(&w,&header,&footer);assert(header==0&&footer==1);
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
        # the focus kinds are the header's own; every list here is the data's plain kind (no focus=)
        probe_source.enumeration(ROOT / "port/linux/include/halo_menu_meta.h", "HALO_MENU_FOCUS_ENTRY"),
        "struct halo_menu_meta { unsigned char focus; };",
        "static struct halo_menu_meta const *pc_menu_meta(long tag) { static struct halo_menu_meta const none; (void)tag; return &none; }",
        probe_source.function_in(source, "ui_widget_port_draws_focus", "ui_widget.c"),
        probe_source.function_in(source, "ui_list_focus_item", "ui_widget.c"),
        probe_source.function_in(source, "ui_widget_list_draws_focus", "ui_widget.c"),
        probe_source.function_in(source, "ui_list_child_draws_focus", "ui_widget.c"),
        probe_source.function_in(source, "ui_carousel_pointer", "ui_widget.c"),
        probe_source.function_in(source, "ui_carousel_card_rect", "ui_widget.c"),
        probe_source.function_in(source, "ui_list_arrow_frames", "ui_widget.c"),
        probe_source.function_in(source, "ui_large_arrows_for_input", "ui_widget.c"),
        probe_source.function_in(source, "ui_list_arrow_draw", "ui_widget.c"),
        probe_source.function_in(source, "ui_large_arrows_draw", "ui_widget.c"),
        probe_source.function_in(source, "ui_carousel_arrow_bounds", "ui_widget.c"),
        probe_source.function_in(source, "ui_carousel_draw_arrows", "ui_widget.c"),
        probe_source.function_in(source, "ui_mouse_note_large_arrows", "ui_widget.c"),
        probe_source.function_in(source, "ui_mouse_note_carousel_peeks", "ui_widget.c"),
        probe_source.function_in(source, "ui_carousel_render", "ui_widget.c"),
        probe_source.function_in(source, "ui_carousel_activate", "ui_widget.c"),
        probe_source.function_in(source, "ui_carousel_peek", "ui_widget.c"),
        probe_source.function_in(source, "ui_mouse_target_is_group", "ui_widget.c"),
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
    handler = probe_source.function_in(source, "ui_widgets_process_mouse", "ui_widget.c")
    assert probe_source.calls_in_order(
        handler, "target = ui_mouse_target_at(ui_mouse_hover_x", "case _ui_mouse_target_list_slot:",
        "if (ui_mouse_hover_dragging)", "break;", "if (ui_carousel_capture)", "break;", "ui_mouse_focus_slot_target("), \
        "a hovered slot must leave on a hover drag and on a held carousel capture before it takes focus"


def test_the_drawn_arrows_and_the_hit_targets_share_one_rule():
    path = "source/interface/ui_widget.c"
    # drawing and the pointer's targets both ask ui_carousel_arrow_bounds, the one place that hides an arrow
    # (the drawing hands ui_carousel_arrow_bounds to the arrows' shared drawing, ui_large_arrows_draw, as the rule
    # it asks for each side)
    probe_source.assert_reaches(path, "ui_carousel_draw_arrows", "ui_carousel_arrow_bounds,", depth=0)
    probe_source.assert_reaches(path, "ui_large_arrows_draw", "arrow_bounds(", depth=0)
    probe_source.assert_reaches(path, "ui_mouse_note_carousel_peeks", "ui_carousel_arrow_bounds,", depth=0)
    probe_source.assert_reaches(path, "ui_mouse_note_large_arrows", "arrow_bounds(", depth=0)
    probe_source.assert_reaches(path, "ui_carousel_arrow_bounds", "halo_ui_carousel_can_step(", depth=0)


def test_every_pointer_path_to_a_carousel_card_goes_through_the_hover_rule():
    source = (ROOT / "source/interface/ui_widget.c").read_text()
    handler = probe_source.mask(probe_source.function_in(source, "ui_widgets_process_mouse", "ui_widget.c"), strings=False)
    # the hover, the hold, the right-click and the press each take a slot through ui_mouse_focus_slot_target (the
    # drawn-card rule and the glide rule live there), never by stepping the list or focusing the card themselves
    sites = ["ui_mouse_focus_slot_target("] * 4
    assert probe_source.calls_in_order(handler, *sites) and not probe_source.calls_in_order(handler, *sites, sites[0])
    bypasses = {"ui_mouse_step_list_to_slot", "ui_carousel_focus", "widget_instance_give_focus_directly"}
    assert not bypasses & set(probe_source.called_names(handler)), bypasses & set(probe_source.called_names(handler))
    # the hover tick follows a focus that really changed: decided before the call (after it the focus has moved) and
    # fired only when the strip took the hover, so an ignored hover neither ticks nor spends the next one's
    hover = handler[handler.index("case _ui_mouse_target_list_slot:", handler.index("target = ui_mouse_target_at(ui_mouse_hover_x")):]
    assert probe_source.calls_in_order(hover, "boolean changes =", "ui_mouse_focus_slot_target(target, ui_mouse_hover_x) && changes",
                                       "halo_ui_pointer_feedback(1)")


def test_carousel_arrows_draw_after_cards():
    source = (ROOT / "source/interface/ui_widget.c").read_text()
    render = probe_source.function_in(source, "widget_instance_render_recursive", "ui_widget.c")
    assert probe_source.calls_in_order(render, "ui_carousel_render(widget, offset);", "ui_carousel_draw_arrows(widget, definition"), \
        "the arrows must draw after the cards"
    assert not probe_source.reach_contains("source/interface/ui_widget.c", "widget_instance_render_spinner_list",
                                           "ui_carousel_draw_arrows(", depth=1)
