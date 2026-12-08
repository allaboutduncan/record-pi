#!/usr/bin/env python3
"""Writes a cursor theme whose every cursor is one transparent pixel.

The TV is looked at, not used, but cage draws a pointer in the middle of the screen whenever a mouse
(or anything the kernel takes for one) is attached, and Chromium shows its own over any page that has
not hidden it, or before the page has loaded. Making the kiosk user's "default" cursor theme invisible
hides both, whatever the page does. kiosk.sh runs this as:
    python3 blank-cursor.py /home/kiosk/.icons/default
"""
import os
import struct
import sys

IMAGE = 0xFFFD0002
SIZE = 24

# Names cage, wlroots and Chromium ask for: the CSS cursor names and the older X11 ones.
NAMES = """
default left_ptr arrow top_left_arrow pointer hand hand1 hand2 pointing_hand text xterm ibeam
vertical-text wait watch progress left_ptr_watch half-busy crosshair cross tcross cell move fleur
all-scroll grab openhand grabbing closedhand dnd-move dnd-none dnd-copy dnd-link copy alias
no-drop not-allowed forbidden circle crossed_circle help question_arrow whats_this context-menu
col-resize row-resize sb_h_double_arrow sb_v_double_arrow split_h split_v
n-resize s-resize e-resize w-resize ne-resize nw-resize se-resize sw-resize
ew-resize ns-resize nesw-resize nwse-resize size_hor size_ver size_bdiag size_fdiag size_all
top_side bottom_side left_side right_side top_left_corner top_right_corner bottom_left_corner
bottom_right_corner v_double_arrow h_double_arrow zoom-in zoom-out
""".split()


def blank_cursor() -> bytes:
    """An Xcursor file holding one 1x1 image, fully transparent."""
    header = struct.pack("<4sIII", b"Xcur", 16, 0x10000, 1)
    toc = struct.pack("<III", IMAGE, SIZE, 16 + 12)
    image = struct.pack("<IIIIIIIII", 36, IMAGE, SIZE, 1, 1, 1, 0, 0, 0)
    pixels = struct.pack("<I", 0)
    return header + toc + image + pixels


def write_theme(folder: str) -> None:
    cursors = os.path.join(folder, "cursors")
    os.makedirs(cursors, exist_ok=True)
    with open(os.path.join(folder, "index.theme"), "w") as theme:
        theme.write("[Icon Theme]\nName=Foreground blank\nComment=Every cursor is invisible: the TV is not pointed at\n")
    with open(os.path.join(cursors, "default"), "wb") as out:
        out.write(blank_cursor())
    for name in NAMES:
        path = os.path.join(cursors, name)
        if name == "default":
            continue
        if os.path.lexists(path):
            os.remove(path)
        os.symlink("default", path)


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("usage: blank-cursor.py <theme folder>")
    write_theme(sys.argv[1])
