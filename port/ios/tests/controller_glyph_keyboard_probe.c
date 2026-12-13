#include <assert.h>
#include <stddef.h>
#include <string.h>
#define NONE (-1)
/* GLYPH BLENDS */
#define FALSE 0
typedef int boolean;
typedef struct {short y0,x0,y1,x1;} rectangle2d;
struct bitmap_data {int unused;};
enum {_gamepad_analog_button_a,_gamepad_analog_button_b};
static short virtual_keyboard_glyph_player=2;
static int ready[2],hidden[2],originals,patches,glyphs,strips,separators;
static int patch_right[2],title_fills;
static rectangle2d strip_list[16];
static int controller_glyph_hidden(short player,short physical) { assert(player==2);return hidden[physical]; }
static int controller_glyph_ready(short player,short semantic,short physical,rectangle2d const *bounds) {
 assert(player==2 && semantic==-1 && bounds->y0==414);return ready[physical];
}
static void controller_glyph_blit(struct bitmap_data *b,rectangle2d const *bounds,rectangle2d const *source,
 rectangle2d const *clip,unsigned long color,short blend) {
 (void)b;(void)bounds;assert(color==0xffffffff && blend==0);
 if(clip){strip_list[strips++]=*clip;}else if(bounds->y0==42) {
 assert(bounds->x0==62 && bounds->y1==69 && bounds->x1==278);
 assert(source->y0==42 && source->x0==282 && source->y1==69 && source->x1==290);title_fills++;
 } else if(bounds->x0==397 || bounds->x0==498) {
 assert(bounds->x1-bounds->x0==11 && bounds->y0==414 && bounds->y1==440);separators++;
 } else {assert(source->x0==0 && source->y0==414);patch_right[patches++]=bounds->x1;}
}
static int controller_glyph_draw(short player,short semantic,short physical,rectangle2d const *bounds,
 rectangle2d const *clip,unsigned long color,short blend) {
 (void)physical;assert(player==2 && semantic==-1 && bounds->y0==414 && !clip);
 assert(color==0xff2996ff && blend==0);glyphs++;return 1;
}
static void draw_bitmap_in_rect(struct bitmap_data *b,rectangle2d *bounds,rectangle2d *source,
 rectangle2d *clip,unsigned long color,void *params,int plasma) {
 (void)b;(void)bounds;(void)source;(void)clip;(void)color;(void)params;(void)plasma;originals++;
}
/* BACKGROUND */
int main(void) {
 struct bitmap_data b;rectangle2d bounds={0,0,480,640};
 virtual_keyboard_draw_background(&b,&bounds,"ui\\bkd_virtual_keyboard",0);
 assert(originals==1 && !patches && !glyphs && !strips && separators==2); /* Xbox and missing keep their glyphs, with plain captions. */
 ready[0]=ready[1]=1;virtual_keyboard_draw_background(&b,&bounds,"ui\\bkd_virtual_keyboard",0);
 assert(originals==1 && patches==2 && glyphs==2 && strips==5);
 ready[0]=0;patches=glyphs=strips=0;virtual_keyboard_draw_background(&b,&bounds,"ui\\bkd_virtual_keyboard",0);
 assert(originals==1 && patches==1 && glyphs==1 && strips==5);
 ready[0]=ready[1]=hidden[0]=hidden[1]=1;patches=glyphs=strips=0;
 virtual_keyboard_draw_background(&b,&bounds,"ui\\bkd_virtual_keyboard",0);
 assert(patch_right[0]==408 && patch_right[1]==509);
 patches=glyphs=strips=0;virtual_keyboard_draw_background(&b,&bounds,"custom\\keyboard",1);
 assert(originals==2 && !patches && !glyphs && !strips && !title_fills);
 /* A field's title: the baked lettering is left out of every strip and the
 plate refills its box, with or without replaced legend glyphs. */
 for(int pass=0;pass<2;pass++) {
  ready[0]=ready[1]=pass;hidden[0]=hidden[1]=0;patches=glyphs=strips=title_fills=0;
  virtual_keyboard_draw_background(&b,&bounds,"ui\\bkd_virtual_keyboard",1);
  assert(originals==2 && title_fills==1 && strips==8 && glyphs==2*pass);
  int area=0;
  for(int i=0;i<strips;i++) {
   rectangle2d r=strip_list[i];
   assert(r.y1<=42 || r.y0>=69 || r.x1<=62 || r.x0>=278);
   area+=(r.y1-r.y0)*(r.x1-r.x0);
  }
  assert(area+(69-42)*(278-62)+(pass?2*26*21:0)==480*640); /* strips tile the rest */
 }
 return 0;
}
