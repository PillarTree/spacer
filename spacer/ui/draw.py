def fill(screen, x, y, w, h, pixel):
    if w <= 0 or h <= 0:
        return
    gc = screen.gc(fg=pixel)
    screen.window.fill_rectangle(gc, int(x), int(y), int(w), int(h))


def outline(screen, x, y, w, h, pixel):
    if w <= 0 or h <= 0:
        return
    gc = screen.gc(fg=pixel)
    screen.window.rectangle(gc, int(x), int(y), int(w), int(h))


def gradient(screen, x, y, w, h, top_pixel, bottom_pixel, band_height=3):
    if w <= 0 or h <= 0:
        return
    screen.draw_gradient(x, y, w, h, top_pixel, bottom_pixel, band_height)


def text_centered(screen, font, pixel, cx, y, text):
    if not text:
        return
    width = font.width(text)
    gc = screen.gc(fg=pixel, font=font)
    font.draw(screen.window, gc, int(cx - width // 2), int(y), text)


def text_left(screen, font, pixel, x, y, text):
    if not text:
        return
    gc = screen.gc(fg=pixel, font=font)
    font.draw(screen.window, gc, int(x), int(y), text)


def text_right(screen, font, pixel, x, y, text):
    if not text:
        return
    width = font.width(text)
    gc = screen.gc(fg=pixel, font=font)
    font.draw(screen.window, gc, int(x - width), int(y), text)


def text_vcenter(screen, font, pixel, x, y, h, text, anchor="left"):
    baseline = int(y + h // 2 + (font.ascent - font.descent) // 2)
    if anchor == "center":
        text_centered(screen, font, pixel, x, baseline, text)
    elif anchor == "right":
        text_right(screen, font, pixel, x, baseline, text)
    else:
        text_left(screen, font, pixel, x, baseline, text)