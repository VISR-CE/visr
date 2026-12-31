/* A pointer kept to a widget lets go of it when the widget is deleted.

The pool gives a deleted widget's address to the next screen's widgets, so a pointer kept past the delete finds a
widget that has nothing to do with it: another caption drawn moved, another text box showing an old error, a text field
still up over a game. Each file that keeps such pointers lists them once, and the delete walks the lists
(ui_widget_forget_kept in ui_widget.c, ui_widget_port_widget_deleted in menu_functions.c). A new kept pointer is one new
line in its file's list.

What was kept beside the pointer (a text, a shift, a row's binding) goes with it in the entry's let_go, which is called
after the pointer is cleared. */
#ifndef UI_WIDGET_KEPT_H
#define UI_WIDGET_KEPT_H

#include <stddef.h>

struct widget_instance;

struct ui_widget_kept
{
	struct widget_instance **first; /* the pointer, or the one in the first element of an array */
	size_t stride; /* bytes from one element's pointer to the next's */
	int count;
	void (*let_go)(int index); /* clears what was kept with the pointer of that element; may be NULL */
};

/* a lone pointer, and the pointers in an array (of pointers, or of structures: the first element's is given) */
#define UI_WIDGET_KEPT(pointer, let_go) { &(pointer), 0, 1, (let_go) }
#define UI_WIDGET_KEPT_IN(array, first_pointer, let_go) \
	{ &(first_pointer), sizeof((array)[0]), (int)(sizeof(array) / sizeof((array)[0])), (let_go) }

static __inline void ui_widget_kept_forget(struct ui_widget_kept const *kept, int kept_count,
	struct widget_instance const *widget)
{
	int entry, index;

	for (entry = 0; widget && entry < kept_count; entry++)
	{
		for (index = 0; index < kept[entry].count; index++)
		{
			struct widget_instance **pointer =
				(struct widget_instance **)((char *)kept[entry].first + kept[entry].stride * (size_t)index);

			if (*pointer != widget)
				continue;
			*pointer = NULL;
			if (kept[entry].let_go)
				kept[entry].let_go(index);
		}
	}
}

#endif
