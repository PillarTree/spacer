import sys


class Font:
    def __init__(self, display, xfont):
        self.display = display
        self.xfont = xfont
        data = xfont.query()._data
        self.ascent = data["font_ascent"]
        self.descent = data["font_descent"]
        self.two_byte = data["max_byte1"] > 0
        self._width_cache = {}

    @property
    def height(self):
        return self.ascent + self.descent

    def encode(self, text):
        if self.two_byte:
            return [ord(c) for c in text]
        return text.encode("latin-1", errors="replace")

    def width(self, text):
        if not text:
            return 0
        cached = self._width_cache.get(text)
        if cached is not None:
            return cached
        reply = self.xfont.query_text_extents(self.encode(text))._data
        width = max(0, reply["overall_width"])
        self._width_cache[text] = width
        return width

    def draw(self, drawable, gc, x, y, text):
        if not text:
            return
        if self.two_byte:
            drawable.image_text_16(gc, x, y, self.encode(text))
        else:
            drawable.draw_text(gc, x, y, self.encode(text))


# Last-resort aliases that exist on (almost) every X server, including the
# server's built-in fonts.  These are tried after the configured names for
# every font role, so a font in the configuration that the server cannot
# resolve never silently leaves a role without any text.
FALLBACK_FONTS = ("fixed", "6x13", "9x15", "10x20", "12x24")


class FontManager:
    def __init__(self, display):
        self.display = display
        self._cache = {}

    def load(self, names):
        candidates = []
        for name in list(names) + list(FALLBACK_FONTS):
            name = name.strip()
            if name and name not in candidates:
                candidates.append(name)
        for name in candidates:
            cached = self._cache.get(name)
            if cached:
                return cached
            try:
                xfont = self.display.open_font(name)
                if xfont is None:
                    continue
                font = Font(self.display, xfont)
            except Exception:
                continue
            self._cache[name] = font
            return font
        print("spacer: no usable font (tried: %s)" % ", ".join(candidates),
              file=sys.stderr)
        return None