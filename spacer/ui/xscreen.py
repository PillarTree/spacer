import atexit
import math
import os
import random
import socket
import struct
import tempfile

from Xlib import X, XK, Xcursorfont, error, xauth
from Xlib.display import Display as XlibDisplay

from .font import FontManager


def _display_number():
    display = os.environ.get("DISPLAY", ":0")
    if display.startswith(":"):
        number = display[1:].split(".")[0]
        if number.isdigit():
            return int(number)
    return 0


def prepare_xauthority():
    """Point XAUTHORITY at a sanitized file containing only the first
    matching authority record for this display.

    python-xlib's Xauthority.get_best_auth() collects matches in a dict, so
    when several records exist for the same display the LAST record wins.
    LightDM (session-child.c) writes the current X server cookie into the
    FIRST matching record of the greeter's .Xauthority and leaves any older
    records untouched, so stale cookies commonly sort later and get selected,
    and the X server rejects the connection with 'Invalid MIT-MAGIC-COOKIE-1
    key'. libX11 (gtk-greeter) picks the first matching record and works.
    This mirrors libX11 by writing a one-record XAUTHORITY file.

    Returns the path of the temporary file, or None.
    """
    path = os.environ.get("XAUTHORITY")
    if not path:
        home = os.path.expanduser("~")
        if home:
            path = os.path.join(home, ".Xauthority")
    if not path:
        return None
    try:
        authority = xauth.Xauthority(filename=path)
    except Exception:
        return None
    hostname = socket.gethostname().encode()
    number = str(_display_number()).encode()
    for entry in authority.entries:
        family, addr, num, name, data = entry
        if (family == xauth.FamilyLocal
                and addr == hostname
                and num == number
                and name == b"MIT-MAGIC-COOKIE-1"):
            fd, tmp = tempfile.mkstemp(prefix="spacer-xauth-")
            try:
                with os.fdopen(fd, "wb") as fh:
                    fh.write(struct.pack(">H", family))
                    fh.write(struct.pack(">H", len(addr)))
                    fh.write(addr)
                    fh.write(struct.pack(">H", len(num)))
                    fh.write(num)
                    fh.write(struct.pack(">H", len(name)))
                    fh.write(name)
                    fh.write(struct.pack(">H", len(data)))
                    fh.write(data)
                os.environ["XAUTHORITY"] = tmp
                atexit.register(_remove_xauthority_file, tmp)
                return tmp
            except Exception:
                try:
                    os.close(fd)
                except Exception:
                    pass
                try:
                    os.unlink(tmp)
                except Exception:
                    pass
    return None


def _remove_xauthority_file(path):
    try:
        os.unlink(path)
    except Exception:
        pass


def keysym_to_string(keysym):
    if keysym & 0xFF00 == 0:
        return chr(keysym & 0xFF)
    if 0x01000000 <= keysym <= 0x0110FFFF:
        return chr(keysym & 0xFFFFFF)
    return None


# Hand-drawn fallback pointer.  Shapes mirror the "left_ptr" and
# "left_ptr_mask" glyphs of the X.Org cursor-misc font (cursor.bdf), so the
# fallback looks like the standard X arrow: 8x14 source with a 1 pixel
# transparent border, rendered onto a 10x16 canvas with the hotspot at the
# top-left tip.
_LEFT_PTR_ROWS = (
    "#.......",
    "##......",
    "###.....",
    "####....",
    "#####...",
    "######..",
    "#######.",
    "########",
    "#####...",
    "##.##...",
    "#...##..",
    "....##..",
    ".....##.",
    ".....##.",
)

_LEFT_PTR_MASK_ROWS = (
    "##........",
    "###.......",
    "####......",
    "#####.....",
    "######....",
    "#######...",
    "########..",
    "########.#",
    "##########",
    "##########",
    "#######...",
    "###.###...",
    "##..###...",
    "....####..",
    "....####..",
    "..##......",
)


class XScreen:
    def __init__(self, config):
        self.config = config
        prepare_xauthority()
        self.display = XlibDisplay()
        self.install_error_handler()
        self.screen = self.display.screen()
        self.width = self.screen.width_in_pixels
        self.height = self.screen.height_in_pixels
        self.cmap = self.screen.default_colormap
        self.black = self.screen.black_pixel
        self.white = self.screen.white_pixel
        self.window = self.screen.root.create_window(
            0, 0, self.width, self.height, 0,
            self.screen.root_depth,
            X.InputOutput, X.CopyFromParent,
            event_mask=(
                X.ExposureMask
                | X.KeyPressMask
                | X.ButtonPressMask
                | X.ButtonReleaseMask
                | X.PointerMotionMask
                | X.FocusChangeMask
                | X.EnterWindowMask
                | X.LeaveWindowMask
            ),
            background_pixel=self.black,
        )
        self.window.map()
        self.display.sync()
        try:
            self.window.set_input_focus(X.RevertToParent, X.CurrentTime)
        except error.XError:
            pass
        try:
            status = self.window.grab_keyboard(
                False, X.GrabModeAsync, X.GrabModeAsync, X.CurrentTime)
            if status != X.GrabSuccess:
                raise RuntimeError("keyboard grab failed (status %d)" % status)
        except Exception:
            pass
        self._colors = {}
        self._gcs = {}
        self._gradients = {}
        self._install_cursor()
        self.fonts = FontManager(self.display)

    def gradient_pixmap(self, top_pixel, bottom_pixel, band_height=3):
        key = (top_pixel, bottom_pixel, band_height)
        cached = self._gradients.get(key)
        if cached is not None:
            return cached
        pixmap = self.window.create_pixmap(self.width, self.height, self.screen.root_depth)
        n_bands = max(1, int(self.height // band_height))
        top_rgb = self.cmap.query_colors([top_pixel])[0]
        bottom_rgb = self.cmap.query_colors([bottom_pixel])[0]
        gc = pixmap.create_gc()
        for i in range(n_bands):
            t = i / n_bands
            r = int(top_rgb.red * (1 - t) + bottom_rgb.red * t)
            g = int(top_rgb.green * (1 - t) + bottom_rgb.green * t)
            b = int(top_rgb.blue * (1 - t) + bottom_rgb.blue * t)
            pixel = self.cmap.alloc_color(r, g, b).pixel
            gc.change(foreground=pixel)
            band_y = i * band_height
            band_h = band_height if i < n_bands - 1 else self.height - i * band_height
            pixmap.fill_rectangle(gc, 0, band_y, self.width, band_h)
        self._gradients[key] = pixmap
        return pixmap

    def draw_gradient(self, x, y, w, h, top_pixel, bottom_pixel, band_height=3):
        pixmap = self.gradient_pixmap(top_pixel, bottom_pixel, band_height)
        gc = self.gc(fg=self.white)
        self.window.copy_area(gc, pixmap, 0, 0, int(w), int(h), int(x), int(y))

    def _rgb(self, pixel):
        color = self.cmap.query_colors([pixel])[0]
        return (color.red, color.green, color.blue)

    def _install_cursor(self):
        cursor = self._glyph_cursor() or self._bitmap_cursor()
        if cursor is None:
            return
        try:
            self.window.change_attributes(cursor=cursor)
        except Exception:
            pass
        try:
            self.screen.root.change_attributes(cursor=cursor)
        except Exception:
            pass

    def _glyph_cursor(self):
        try:
            font = self.display.open_font("cursor")
            if font is None:
                return None
            accent = self.color(self.config.get("colors", "accent"))
            fg = self._rgb(accent)
            bg = self._rgb(self.color(self.config.get("colors", "background_bottom")))
            return font.create_glyph_cursor(font, Xcursorfont.left_ptr,
                                            Xcursorfont.left_ptr, fg, bg)
        except Exception:
            return None

    def _bitmap_cursor(self):
        width = len(_LEFT_PTR_MASK_ROWS[0])
        height = len(_LEFT_PTR_MASK_ROWS)
        source = self.window.create_pixmap(width, height, 1)
        mask = self.window.create_pixmap(width, height, 1)
        for pixmap in (source, mask):
            clear = pixmap.create_gc(foreground=0)
            pixmap.fill_rectangle(clear, 0, 0, width, height)
        set_gc = source.create_gc(foreground=1)
        for y, row in enumerate(_LEFT_PTR_ROWS):
            for x, char in enumerate(row):
                if char == "#":
                    source.fill_rectangle(set_gc, x + 1, y + 1, 1, 1)
        for y, row in enumerate(_LEFT_PTR_MASK_ROWS):
            for x, char in enumerate(row):
                if char == "#":
                    mask.fill_rectangle(set_gc, x, y, 1, 1)
        return source.create_cursor(mask, (0, 0, 0), (65535, 65535, 65535), 1, 1)

    def install_error_handler(self):
        if getattr(self, "_error_handler_installed", False):
            return
        self._error_handler_installed = True
        self.display.set_error_handler(self._handle_x_error)

    def _handle_x_error(self, err, request):
        pass

    def fileno(self):
        return self.display.fileno()

    def color(self, value):
        value = str(value).strip()
        cached = self._colors.get(value)
        if cached is not None:
            return cached
        if value.startswith("#"):
            value = value.lstrip("#")
            try:
                r, g, b = (int(value[i:i + 2], 16) for i in (0, 2, 4))
            except ValueError:
                return self.white
            try:
                pixel = self.cmap.alloc_color(r << 8, g << 8, b << 8).pixel
            except error.XError:
                return self.white
        else:
            try:
                pixel = self.cmap.alloc_named_color(value).pixel
            except (error.XError, Exception):
                return self.white
        self._colors[value] = pixel
        return pixel

    def gc(self, fg=None, bg=None, font=None):
        key = (fg, bg, font.xfont.id if font is not None else None)
        cached = self._gcs.get(key)
        if cached is not None:
            return cached
        kwargs = {"foreground": fg if fg is not None else self.white,
                  "background": bg if bg is not None else self.black}
        if font is not None:
            kwargs["font"] = font.xfont.id
        gc = self.window.create_gc(**kwargs)
        self._gcs[key] = gc
        return gc

    def font(self, role):
        names = self.config.get_fonts(role)
        return self.fonts.load(names)

    def process_events(self, handler):
        while self.display.pending_events():
            event = self.display.next_event()
            if event.type == X.MappingNotify:
                continue
            handler(event)

    def sync(self):
        self.display.sync()

    def close(self):
        try:
            self.display.ungrab_keyboard(X.CurrentTime)
        except Exception:
            pass
        self.display.close()