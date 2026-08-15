from . import draw


class Input:
    def __init__(self, secret=False, font_role="regular"):
        self.text = ""
        self.secret = secret
        self.font_role = font_role
        self.rect = None

    def clear(self):
        self.text = ""

    def display_text(self):
        if self.secret:
            return "\u2022" * len(self.text)
        return self.text

    def insert_char(self, char):
        self.text += char

    def backspace(self):
        self.text = self.text[:-1]

    def draw(self, screen, focused=False, blink_on=True, accent_pixel=None):
        rect = self.rect
        if rect is None:
            return
        x, y, w, h = rect
        colors = screen.config
        if focused:
            draw.fill(screen, x, y, w, h, screen.color(colors.get("colors", "surface_active")))
        else:
            draw.fill(screen, x, y, w, h, screen.color(colors.get("colors", "surface")))
        draw.outline(screen, x, y, w, h, screen.color(
            colors.get("colors", "border_focus" if focused else "border")))
        font = screen.font(self.font_role)
        if font is None:
            return
        text = self.display_text()
        pad = 12
        baseline = int(y + h // 2 + (font.ascent - font.descent) // 2)
        pixel = screen.color(colors.get("colors", "text"))
        if text:
            gc = screen.gc(fg=pixel, font=font)
            font.draw(screen.window, gc, x + pad, baseline, text)
        if focused and blink_on:
            cursor_x = x + pad + font.width(text) + 2
            draw.fill(screen, cursor_x, baseline - font.ascent + 1, 1, font.height - 2, accent_pixel or pixel)


class Button:
    def __init__(self, label, font_role="regular"):
        self.label = label
        self.font_role = font_role
        self.rect = None

    def draw(self, screen, hovered=False, focused=False, primary=False):
        rect = self.rect
        if rect is None:
            return
        x, y, w, h = rect
        colors = screen.config
        if primary:
            bg = "accent" if (hovered or focused) else "accent_dim"
            fg = "background_top"
        elif hovered or focused:
            bg = "surface_hover"
            fg = "text_bright"
        else:
            bg = "surface"
            fg = "text"
        draw.fill(screen, x, y, w, h, screen.color(colors.get("colors", bg)))
        border = "border_focus" if focused else "border"
        draw.outline(screen, x, y, w, h, screen.color(colors.get("colors", border)))
        font = screen.font(self.font_role)
        if font is None:
            return
        draw.text_vcenter(screen, font, screen.color(colors.get("colors", fg)),
                          x + w // 2, y, h, self.label, anchor="center")


class Chip:
    def __init__(self, label, font_role="regular"):
        self.label = label
        self.font_role = font_role
        self.rect = None

    def draw(self, screen, selected=False, focused=False):
        rect = self.rect
        if rect is None:
            return
        x, y, w, h = rect
        colors = screen.config
        if selected:
            bg = "surface_active"
            fg = "text_bright"
        elif focused:
            bg = "surface_hover"
            fg = "text"
        else:
            bg = "surface"
            fg = "text_dim"
        draw.fill(screen, x, y, w, h, screen.color(colors.get("colors", bg)))
        border = "border_focus" if selected else "border"
        draw.outline(screen, x, y, w, h, screen.color(colors.get("colors", border)))
        font = screen.font(self.font_role)
        if font is None:
            return
        draw.text_vcenter(screen, font, screen.color(colors.get("colors", fg)),
                          x + w // 2, y, h, self.label, anchor="center")