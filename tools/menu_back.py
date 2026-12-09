"""Where a screen's back action goes, when that is not another menu screen.

The touch BACK chevron (and the edge swipe) is for one case: back goes to another menu screen. A screen whose back
goes elsewhere says so with a `<back screen="..." to="game|none"/>` (spec: `port/assets/menus/README.md`), and the
engine reads that (`HALO_MENU_BACK_*`, `port/linux/include/halo_menu_meta.h`), never the screen's name or kind:

- `none`: back goes nowhere in the menus. The title screen, and every dialog (the layout kind K8), which answers its own
  OK and CANCEL.
- `game`: back returns to the game in progress. The top of the pause menu (the campaign's and the multiplayer's).

`DISC` names the disc's own screens by their path in `ui.map`; the generated dialogs come from the layout table, and the disc's dialogs from its layout (`disc_dialogs`).
"""

import json
import xml.etree.ElementTree as ET
from pathlib import Path

LAYOUT = Path(__file__).resolve().parent / 'fixtures' / 'disc_menu_layout.json'

# the disc's screens whose back is not another menu screen: path -> where it goes
DISC = {
    'ui\\shell\\main_menu\\main_menu': 'none',
    'ui\\shell\\solo_game\\pause_game\\pause_game': 'game',
    'ui\\shell\\solo_game\\pause_game\\pause_game_split_screen': 'game',
    'ui\\shell\\multiplayer_game\\pause_game\\1p_pause_game': 'game',
    'ui\\shell\\multiplayer_game\\pause_game\\2p_pause_game': 'game',
    'ui\\shell\\multiplayer_game\\pause_game\\4p_pause_game': 'game',
}

DIALOG_KIND = 'K8'
DISC_DIALOG_FOLDER = 'ui\\shell\\error\\'


def disc_dialogs(layout=None):
    """The disc's own dialogs, from its layout: the screens of the error folder that nothing embeds (every other widget
    there is a part of one of them) and that take input. Declared by structure, so a dialog the disc adds is covered."""
    layout = layout if layout is not None else json.loads(LAYOUT.read_text())
    embedded = {child['widget'] for spec in layout.values() for child in spec['children']}
    return sorted(name for name, spec in layout.items()
                  if name.startswith(DISC_DIALOG_FOLDER) and name not in embedded and spec['handlers'])


def declare(documents, layouts, root):
    """Add every <back> to root: the dialogs among the generated screens (those the layout table gives the dialog
    kind), and the disc's."""
    screens = {widget.get('name') for document in documents.values() for widget in document.iter('widget')}
    for name, spec in layouts.items():
        if spec['kind'] == DIALOG_KIND and name in screens:
            ET.SubElement(root, 'back', screen=name, to='none')
    for name in disc_dialogs():
        ET.SubElement(root, 'back', screen=name, to='none')
    for name, where in DISC.items():
        ET.SubElement(root, 'back', screen=name, to=where)
