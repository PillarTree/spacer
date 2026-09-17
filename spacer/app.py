import datetime
import os
import random
import select
import shlex
import signal
import subprocess
import sys
import time

from Xlib import X, XK

from . import accounts, protocol, sound
from .client import LightDMClient
from .ui import draw
from .ui.widgets import Button, Chip, Input
from .ui.xscreen import XScreen, keysym_to_string

STATE_CONNECTING = "connecting"
STATE_SELECT = "select"
STATE_AUTH = "auth"
STATE_PROMPT = "prompt"
STATE_STARTING = "starting"
STATE_BLANK = "blank"

KIND_USER = "user"
KIND_GUEST = "guest"
KIND_MANUAL = "manual"

POWER_BUTTON_LABELS = {
    "suspend": "Suspend",
    "restart": "Restart",
    "poweroff": "Power Off",
}
POWER_ACTION_LABELS = {
    "suspend": "Suspending…",
    "restart": "Restarting…",
    "poweroff": "Powering off…",
}
MESSAGE_COLORS = {"error": "error", "warning": "warning", "info": "info"}


class GreeterClient(LightDMClient):
    def __init__(self, app):
        self.app = app
        super().__init__()

    def on_connected(self):
        self.app.on_connected()

    def on_prompt(self, username, messages):
        self.app.on_prompt(username, messages)

    def on_end_authentication(self, username, result):
        self.app.on_end_authentication(username, result)

    def on_session_result(self, result):
        self.app.on_session_result(result)

    def on_shared_dir_result(self, directory):
        pass

    def on_idle(self):
        self.app.on_idle()

    def on_reset(self):
        self.app.on_reset()


class GreeterApp:
    def __init__(self, screen, config):
        self.screen = screen
        self.config = config
        self.client = None
        self.running = True
        self.exit_code = 0
        self.state = STATE_CONNECTING
        self.users = accounts.list_users()
        self.sessions = accounts.list_sessions()
        self.entries = []
        self.entry_index = 0
        self.scroll = 0
        self.manual_mode = False
        self.username_input = Input()
        self.password_input = Input(secret=True)
        self.login_button = Button("Log In")
        self.power_buttons = {}
        for key in ("suspend", "restart", "poweroff"):
            self.power_buttons[key] = Button(POWER_BUTTON_LABELS[key])
        self.music = None
        self.music_button = Button("Music On")
        self.responses = []
        self.responses_needed = 0
        self.prompt_text = ""
        self.message = None
        self.selected_session = None
        self.autologin_seconds = None
        self.autologin_user = None
        self.hover = None
        self.hover_user_index = None
        self.focus = None
        self.blink_on = True
        self.rects = {}
        self.stars = []
        self._dirty = True
        self._dirty_clock = False
        self._dirty_input = False
        self._dirty_banner = False
        self._background = None
        self._clock_deadline = None
        self._blink_deadline = None
        self._autologin_deadline = None
        self._make_stars()
        self._setup_music()

    def _setup_music(self):
        """Create the background music player from the [sound] config."""
        cfg = self.config
        if not cfg.get_bool("sound", "music", True):
            return
        name = sound.music_name(cfg)
        path = sound.theme_path(name)
        if path is None:
            return
        try:
            volume = float(cfg.get("sound", "music_volume", "0.5"))
        except (TypeError, ValueError):
            volume = sound.DEFAULT_VOLUME
        command = cfg.get("sound", "music_command", "") or None
        player = sound.MusicPlayer(path=path, volume=volume, loop=True,
                                   command=command)
        self.music = player if player.available() else None

    def c(self, name):
        return self.screen.color(self.config.get_color("colors", name))

    def _make_stars(self):
        if not self.config.get_bool("ui", "stars", True):
            return
        rng = random.Random(31415)
        count = min(400, self.screen.width * self.screen.height // 12000)
        for _ in range(count):
            x = rng.randrange(0, self.screen.width)
            y = rng.randrange(0, self.screen.height)
            size = 1 if rng.random() < 0.85 else 2
            self.stars.append((x, y, size))

    def hint(self, name, default=None):
        if self.client is None:
            return default
        return self.client.hint(name, default)

    def hint_bool(self, name, default=False):
        if self.client is None:
            return default
        return self.client.hint_bool(name, default)

    def hint_int(self, name, default=0):
        if self.client is None:
            return default
        return self.client.hint_int(name, default)

    def attach_client(self, client):
        self.client = client

    def start(self):
        signal.signal(signal.SIGTERM, self._on_signal)
        signal.signal(signal.SIGINT, self._on_signal)
        signal.signal(signal.SIGHUP, self._on_signal)
        if self.client is not None:
            try:
                self.client.connect()
            except Exception as exc:
                self._fail("failed to connect to LightDM daemon: %s" % exc)
                return self.exit_code
        else:
            self.on_connected()
        self._reschedule_clock()
        if self.music is not None:
            self.music.start()
        try:
            return self.run()
        finally:
            if self.music is not None:
                self.music.stop()

    def _on_signal(self, signum, frame):
        self.running = False

    def _fail(self, text):
        self.exit_code = 1
        self.running = False
        print("spacer: %s" % text, file=sys.stderr)

    def run(self):
        fds = [self.screen.fileno()]
        if self.client is not None:
            fds.append(self.client.fileno())
        while self.running:
            now = time.monotonic()
            timeout = self._next_timeout(now)
            if timeout is None or timeout > 0.2:
                timeout = 0.2
            try:
                readable, _, _ = select.select(fds, [], [], timeout)
            except InterruptedError:
                continue
            self.screen.process_events(self.on_event)
            if self.client is not None:
                try:
                    alive = self.client.pump()
                except Exception as exc:
                    self._fail("daemon communication error: %s" % exc)
                    alive = False
                if not alive:
                    self.running = False
            self._process_timers(time.monotonic())
            if self.music is not None:
                self.music.poll()
            self._flush_dirty()
        self.screen.close()
        return self.exit_code

    def _next_timeout(self, now):
        deadlines = []
        for deadline in (self._clock_deadline, self._blink_deadline, self._autologin_deadline):
            if deadline is not None:
                deadlines.append(deadline)
        if not deadlines:
            return 0.5
        return max(0.001, min(deadlines) - now)

    def _process_timers(self, now):
        if self._clock_deadline is not None and now >= self._clock_deadline:
            self._clock_deadline = None
            self._reschedule_clock()
            self._dirty_clock = True
        if self._blink_deadline is not None and now >= self._blink_deadline:
            self._blink_deadline = None
            self.blink_on = not self.blink_on
            self._arm_blink()
            self._dirty_input = True
        if self._autologin_deadline is not None and now >= self._autologin_deadline:
            self._autologin_deadline = None
            self._autologin_tick()

    def _flush_dirty(self):
        """Repaint the minimal area for timer-driven changes.

        A full :meth:`draw_all` is a screen-sized repaint; the clock, the
        blinking cursor and the autologin countdown only change a small
        region, so they get dedicated partial repaints instead.
        """
        if self._dirty:
            self.draw_all()
            return
        changed = False
        if self._dirty_banner:
            self._dirty_banner = False
            self._redraw_banner()
            changed = True
        if self._dirty_clock:
            self._dirty_clock = False
            self._redraw_clock()
            changed = True
        if self._dirty_input:
            self._dirty_input = False
            self._redraw_input()
            changed = True
        if changed:
            self.screen.sync()

    def _reschedule_clock(self):
        now = time.time()
        self._clock_deadline = time.monotonic() + (60 - int(now % 60))

    def _arm_blink(self):
        if self.state == STATE_PROMPT or (self.state == STATE_SELECT and self.manual_mode):
            self._blink_deadline = time.monotonic() + 0.5
        else:
            self._blink_deadline = None
            self.blink_on = True

    def _arm_autologin(self):
        if self.autologin_seconds is not None:
            self._autologin_deadline = time.monotonic() + 1.0
        else:
            self._autologin_deadline = None

    def set_message(self, text, kind="info"):
        self.message = (text, kind)

    def on_connected(self):
        autologin_user = self.hint("autologin-user")
        autologin_guest = self.hint_bool("autologin-guest")
        timeout = self.hint_int("autologin-timeout")
        if (autologin_user or autologin_guest) and timeout > 0 and self.client is not None:
            self.autologin_user = autologin_user
            self.autologin_seconds = timeout
            self.state = STATE_SELECT
            self._arm_autologin()
            self._dirty = True
            return
        self.to_select()

    def to_select(self):
        self.entries = []
        for user in self.users:
            self.entries.append({"kind": KIND_USER, "user": user, "label": user["real_name"]})
        if self.hint_bool("has-guest-account"):
            self.entries.append({"kind": KIND_GUEST, "user": None, "label": "Guest Session"})
        if self.hint_bool("show-manual-login") or not self.entries:
            self.entries.append({"kind": KIND_MANUAL, "user": None, "label": "Manual Login"})
        self.manual_mode = False
        self.username_input.clear()
        self.password_input.clear()
        self.responses = []
        self.responses_needed = 0
        self.prompt_text = ""
        self.state = STATE_SELECT
        selected = self.hint("select-user")
        self.entry_index = 0
        for i, entry in enumerate(self.entries):
            if entry["kind"] == KIND_USER and entry["user"]["name"] == selected:
                self.entry_index = i
                break
        self._clamp_scroll()
        if not self.entries:
            self.manual_mode = True
        if self.manual_mode:
            self.focus = "username"
        else:
            self.focus = "users"
        self._arm_blink()
        self._dirty = True

    def _clamp_scroll(self):
        max_visible = self.config.get_int("layout", "max_visible_users", 10)
        if len(self.entries) <= max_visible:
            self.scroll = 0
            return
        self.scroll = min(max(0, self.entry_index - max_visible + 1),
                          len(self.entries) - max_visible)

    def current_entry(self):
        if 0 <= self.entry_index < len(self.entries):
            return self.entries[self.entry_index]
        return None

    def activate_entry(self, entry):
        if entry is None:
            return
        if entry["kind"] == KIND_USER:
            self.start_auth(entry["user"]["name"])
        elif entry["kind"] == KIND_GUEST:
            self.start_guest_auth()
        elif entry["kind"] == KIND_MANUAL:
            self.manual_mode = True
            self.focus = "username"
            self._arm_blink()
            self._dirty = True

    def start_auth(self, username):
        self._reset_auth()
        if self.client is None:
            self.set_message("smoke mode: would authenticate %s" % username, "info")
            self._dirty = True
            return
        self.state = STATE_AUTH
        self.client.authenticate(username)
        self._arm_blink()
        self._dirty = True

    def start_guest_auth(self):
        self._reset_auth()
        if self.client is None:
            self.set_message("smoke mode: would start guest session", "info")
            self._dirty = True
            return
        self.state = STATE_AUTH
        self.client.authenticate_as_guest()
        self._arm_blink()
        self._dirty = True

    def _reset_auth(self):
        self.responses = []
        self.responses_needed = 0
        self.prompt_text = ""
        self.message = None

    def on_prompt(self, username, messages):
        self.responses = []
        self.responses_needed = 0
        self.prompt_text = ""
        for style, text in messages:
            if style == protocol.PAM_PROMPT_ECHO_OFF:
                self.responses_needed += 1
                if not self.prompt_text:
                    self.prompt_text = text or "Password"
            elif style == protocol.PAM_PROMPT_ECHO_ON:
                self.responses_needed += 1
                if not self.prompt_text:
                    self.prompt_text = text or "Response"
            elif style == protocol.PAM_ERROR_MSG:
                self.set_message(text, "error")
            elif style == protocol.PAM_TEXT_INFO:
                self.set_message(text, "info")
        if self.responses_needed > 0:
            self.password_input.clear()
            self.state = STATE_PROMPT
            self.focus = "password"
            self._arm_blink()
        self._dirty = True

    def submit_response(self):
        if self.responses_needed <= 0:
            return
        self.responses.append(self.password_input.text)
        self.password_input.clear()
        self.responses_needed -= 1
        if self.responses_needed == 0:
            if self.client is not None:
                self.client.respond(self.responses)
            self.responses = []
            self.state = STATE_AUTH
        self._arm_blink()
        self._dirty = True

    def on_end_authentication(self, username, result):
        if result == 0:
            self.state = STATE_STARTING
            self.set_message("Starting session…", "info")
            session = self.chosen_session()
            if self.client is not None:
                self.client.start_session(session)
            else:
                self.running = False
        else:
            self.set_message(
                protocol.PAM_RESULTS.get(result, "Authentication failed (%d)" % result),
                "error")
            self.to_select()
        self._dirty = True

    def chosen_session(self):
        if self.selected_session is not None:
            return self.selected_session
        default = self.hint("default-session")
        if default:
            return default
        return ""

    def on_session_result(self, result):
        if result == 0:
            self.running = False
            self.exit_code = 0
        else:
            self.set_message("Failed to start session (error %d)" % result, "error")
            self.to_select()
        self._dirty = True

    def on_idle(self):
        self.state = STATE_BLANK
        self._arm_blink()
        self._dirty = True

    def on_reset(self):
        self.autologin_seconds = None
        self._autologin_deadline = None
        self.on_connected()

    def _autologin_tick(self):
        if self.autologin_seconds is None:
            return
        self.autologin_seconds -= 1
        if self.autologin_seconds <= 0:
            self.autologin_seconds = None
            if self.client is not None:
                try:
                    self.client.authenticate_autologin()
                except Exception as exc:
                    self.set_message(str(exc), "error")
                self._reset_auth()
                self.state = STATE_AUTH
            self._dirty = True
        else:
            self._arm_autologin()
            self._dirty_banner = True

    def cancel_autologin(self):
        if self.autologin_seconds is not None:
            self.autologin_seconds = None
            self._autologin_deadline = None
            self.to_select()

    def wake(self):
        if self.state == STATE_BLANK:
            self.to_select()
            self._dirty = True
            return True
        return False

    def on_event(self, event):
        if event.type == X.Expose:
            self._dirty = True
        elif event.type == X.KeyPress:
            self.on_key(event)
        elif event.type == X.ButtonPress:
            self.on_button_press(event)
        elif event.type == X.MotionNotify:
            self.on_motion(event)

    def on_key(self, event):
        if self.wake():
            return
        if self.autologin_seconds is not None:
            self.cancel_autologin()
        data = event._data
        shift = 1 if (data["state"] & X.ShiftMask) else 0
        keysym = self.screen.display.keycode_to_keysym(data["detail"], shift)
        if keysym == XK.XK_Return:
            self.on_return()
            return
        if keysym == XK.XK_Tab:
            self.on_tab(backward=(data["state"] & X.ShiftMask) != 0)
            return
        if keysym == XK.XK_Escape:
            self.on_escape()
            return
        if keysym == XK.XK_BackSpace:
            field = self.input_focus()
            if field is not None:
                field.backspace()
                self._dirty = True
            return
        if keysym in (XK.XK_Left, XK.XK_Right):
            self.on_arrow(1 if keysym == XK.XK_Right else -1, horizontal=True)
            return
        if keysym in (XK.XK_Up, XK.XK_Down):
            self.on_arrow(1 if keysym == XK.XK_Down else -1, horizontal=False)
            return
        if keysym == XK.XK_Delete:
            field = self.input_focus()
            if field is not None:
                field.clear()
                self._dirty = True
            return
        char = keysym_to_string(keysym)
        if char is None or ord(char) < 32:
            return
        field = self.input_focus()
        if field is not None and len(field.text) < 256:
            field.insert_char(char)
            self._dirty = True

    def input_focus(self):
        if self.focus == "username":
            return self.username_input
        if self.focus == "password":
            return self.password_input
        return None

    def on_return(self):
        if self.state == STATE_PROMPT:
            self.submit_response()
        elif self.state == STATE_SELECT:
            if self.manual_mode:
                if self.focus == "username" and self.username_input.text:
                    self.start_auth(self.username_input.text)
            else:
                self.activate_entry(self.current_entry())

    def on_tab(self, backward=False):
        ring = self.focus_ring()
        if not ring:
            return
        if self.focus not in ring:
            self.focus = ring[0]
        else:
            index = ring.index(self.focus)
            index = index - 1 if backward else index + 1
            self.focus = ring[index % len(ring)]
        self._arm_blink()
        self._dirty = True

    def focus_ring(self):
        ring = []
        if not self.manual_mode and self.entries:
            ring.append("users")
        if self.manual_mode:
            ring.append("username")
            if self.state == STATE_PROMPT:
                ring.append("password")
        elif self.state == STATE_PROMPT:
            ring.append("password")
        if self.sessions_visible():
            ring.append("sessions")
        if self.state in (STATE_PROMPT, STATE_AUTH, STATE_SELECT):
            ring.append("login")
        if self.config.get_bool("power", "show_power", True):
            ring.extend(["suspend", "restart", "poweroff"])
        return ring

    def on_escape(self):
        if self.state in (STATE_PROMPT, STATE_AUTH):
            if self.client is not None:
                self.client.cancel_authentication()
            self.password_input.clear()
            self.responses = []
            self.responses_needed = 0
            self.to_select()
        elif self.state == STATE_SELECT and self.manual_mode:
            self.manual_mode = False
            self.focus = "users"
            self._dirty = True

    def on_arrow(self, direction, horizontal):
        if self.state != STATE_SELECT:
            return
        if self.focus == "users" and not horizontal:
            if self.entries:
                self.entry_index = (self.entry_index + direction) % len(self.entries)
                self._clamp_scroll()
                self._dirty = True
        elif self.focus == "sessions" and horizontal:
            if self.sessions:
                current = self.session_index()
                self.selected_session = self.sessions[
                    (current + direction) % len(self.sessions)]["key"]
                self._dirty = True

    def session_index(self):
        if self.selected_session is None:
            return 0
        for i, session in enumerate(self.sessions):
            if session["key"] == self.selected_session:
                return i
        return 0

    def on_motion(self, event):
        x, y = event._data["event_x"], event._data["event_y"]
        hovered = self.hit_test(x, y)
        user_index = self.hit_user_index(x, y)
        if hovered != self.hover or user_index != self.hover_user_index:
            self.hover = hovered
            self.hover_user_index = user_index
            self._dirty = True

    def on_button_press(self, event):
        if self.wake():
            return
        if self.autologin_seconds is not None:
            self.cancel_autologin()
        x, y = event._data["event_x"], event._data["event_y"]
        target = self.hit_test(x, y)
        self.hover = target
        if target is None:
            return
        if target == "users":
            index = self.hit_user_index(x, y)
            if index is None:
                return
            entry = self.entries[index]
            was_selected = self.entry_index == index
            self.entry_index = index
            if entry["kind"] in (KIND_MANUAL, KIND_GUEST) or was_selected:
                self.activate_entry(entry)
            else:
                self.focus = "users"
                self._dirty = True
        elif target == "username":
            self.focus = "username"
            self._arm_blink()
            self._dirty = True
        elif target == "password":
            if self.state == STATE_PROMPT:
                self.focus = "password"
                self._arm_blink()
                self._dirty = True
        elif target == "sessions":
            self.focus = "sessions"
            for chip_index, chip_rect in self.rects.get("chips", []):
                if chip_index < len(self.sessions) and self.point_in(chip_rect, x, y):
                    self.selected_session = self.sessions[chip_index]["key"]
                    break
            self._dirty = True
        elif target == "login":
            if self.state == STATE_PROMPT:
                self.submit_response()
            elif self.state == STATE_SELECT and self.manual_mode and self.username_input.text:
                self.start_auth(self.username_input.text)
        elif target == "music":
            self.music.toggle()
            self._dirty = True
        elif target in self.power_buttons:
            self.power_action(target)

    def hit_test(self, x, y):
        if (self.music is not None and self.music_button.rect
                and self.point_in(self.music_button.rect, x, y)):
            return "music"
        for key, button in self.power_buttons.items():
            if self.point_in(button.rect, x, y):
                return key
        login = self.rects.get("login")
        if login and self.point_in(login, x, y):
            return "login"
        password = self.rects.get("password")
        if password and self.point_in(password, x, y):
            return "password"
        username = self.rects.get("username")
        if username and self.point_in(username, x, y):
            return "username"
        if self.hit_user_index(x, y) is not None:
            return "users"
        for chip_index, chip_rect in self.rects.get("chips", []):
            if self.point_in(chip_rect, x, y):
                return "sessions"
        return None

    def hit_user_index(self, x, y):
        for index, rect in self.rects.get("user_rects", {}).items():
            if self.point_in(rect, x, y):
                return index
        return None

    def point_in(self, rect, x, y):
        rx, ry, rw, rh = rect
        return rx <= x < rx + rw and ry <= y < ry + rh

    def sessions_visible(self):
        return len(self.sessions) > 1 and self.state in (STATE_SELECT, STATE_AUTH, STATE_PROMPT)

    def power_action(self, kind):
        command = self.config.get("power", "%s_command" % kind)
        if not command:
            return
        self.set_message(POWER_ACTION_LABELS.get(kind, "…"), "info")
        self._dirty = True
        try:
            subprocess.Popen(shlex.split(command), start_new_session=True)
        except OSError as exc:
            self.set_message("Failed to run %s: %s" % (command, exc), "error")

    def layout(self):
        W = self.screen.width
        H = self.screen.height
        cfg = self.config
        col_w = cfg.get_int("layout", "column_width", 480)
        col_w = min(max(col_w, 300), int(W * 0.9))
        cx = W // 2
        x0 = (W - col_w) // 2
        item_h = cfg.get_int("layout", "user_item_height", 44)
        gap = cfg.get_int("layout", "user_gap", 8)
        rects = {}
        clock_font = self.screen.font("clock")
        clock_h = clock_font.height if clock_font else 24
        if cfg.get_bool("ui", "show_clock", True):
            rects["clock_y"] = int(H * 0.145)
            rects["date_y"] = int(rects["clock_y"] + clock_h + 12)
        else:
            rects["clock_y"] = None
            rects["date_y"] = int(H * 0.14)
        rects["greeting_y"] = int(H * 0.095)
        max_visible = cfg.get_int("layout", "max_visible_users", 10)
        self._clamp_scroll()
        visible = min(len(self.entries), max_visible)
        users_top = int(H * 0.30)
        user_rects = {}
        for i in range(visible):
            index = self.scroll + i
            y = users_top + i * (item_h + gap)
            user_rects[index] = (x0, y, col_w, item_h)
        rects["user_rects"] = user_rects
        users_bottom = users_top + visible * (item_h + gap) - gap
        if visible:
            row_y = users_bottom + 42
        else:
            row_y = int(H * 0.46)
        if self.manual_mode:
            rects["username"] = (x0, row_y, col_w, item_h)
            rects["password"] = (x0, row_y + item_h + 10, col_w - 100, item_h)
            rects["login"] = (x0 + col_w - 92, row_y + item_h + 10, 92, item_h)
            rects["message_y"] = int(row_y - 14)
            rects["chips_y"] = int(row_y + 2 * (item_h + 10))
        else:
            rects["password"] = (x0, row_y, col_w - 100, item_h)
            rects["login"] = (x0 + col_w - 92, row_y, 92, item_h)
            rects["message_y"] = int(row_y - 14)
            rects["chips_y"] = int(row_y + item_h + 18)
        rects["chips"] = self._layout_chips(W, cx, item_h, rects["chips_y"])
        if self.config.get_bool("power", "show_power", True):
            power_y = H - 56
            power_h = 36
            x = W - 24
            for key in ("suspend", "restart", "poweroff"):
                x -= 88
                self.power_buttons[key].rect = (x, power_y, 88, power_h)
                x -= 10
        if self.music is not None:
            self.music_button.rect = (24, H - 92, 108, 32)
        rects["brand_y"] = H - 18
        rects["brand_x"] = 24
        rects["banner_y"] = int(H * 0.44)
        self.rects = rects

    def _layout_chips(self, W, cx, item_h, chip_y):
        if not self.sessions_visible():
            return []
        font = self.screen.font("regular")
        chip_widths = []
        total = 0
        for session in self.sessions:
            w = (font.width(session["name"]) + 34) if font else 90
            chip_widths.append(w)
            total += w
        total += (len(self.sessions) - 1) * 10
        if total <= W - 40:
            x = cx - total // 2
            return [(i, (x + sum(chip_widths[:i]) + 10 * i, chip_y, w, item_h - 8))
                    for i, w in enumerate(chip_widths)]
        current = self.session_index()
        count = max(1, (W - 40) // (min(chip_widths) + 10))
        start = max(0, min(current, len(self.sessions) - count))
        x = 20
        chips = []
        for i in range(start, min(start + count, len(self.sessions))):
            chips.append((i, (x, chip_y, chip_widths[i], item_h - 8)))
            x += chip_widths[i] + 10
        return chips

    def _paint_background(self):
        """Cache the gradient plus stars in a pixmap and paint it once."""
        screen = self.screen
        if self._background is None:
            pixmap = screen.gradient_pixmap(
                self.c("background_top"), self.c("background_bottom"))
            if self.stars:
                gc = pixmap.create_gc(foreground=self.c("stars"))
                for x, y, size in self.stars:
                    pixmap.fill_rectangle(gc, x, y, size, size)
            self._background = pixmap
        gc = screen.gc(fg=screen.white)
        screen.window.copy_area(gc, self._background, 0, 0,
                                screen.width, screen.height, 0, 0)

    def _copy_background(self, x, y, w, h):
        """Restore a rectangular region from the cached background."""
        if self._background is None:
            self._paint_background()
        if w <= 0 or h <= 0:
            return
        gc = self.screen.gc(fg=self.screen.white)
        self.screen.window.copy_area(
            gc, self._background, int(x), int(y), int(w), int(h),
            int(x), int(y))

    def _clear_dirty(self):
        self._dirty = False
        self._dirty_clock = False
        self._dirty_input = False
        self._dirty_banner = False

    def draw_all(self):
        screen = self.screen
        self._paint_background()
        if self.state == STATE_BLANK:
            draw.fill(screen, 0, 0, screen.width, screen.height, self.screen.black)
            self._clear_dirty()
            screen.sync()
            return
        self.layout()
        regular = screen.font("regular")
        small = screen.font("small")
        clock_font = screen.font("clock")
        rects = self.rects
        brand = self.config.get("ui", "brand", "Spacer")
        if brand and small:
            draw.text_left(screen, small, self.c("text_dim"), rects["brand_x"],
                           rects["brand_y"] - small.descent, brand)
        greeting = self.config.get("ui", "greeting", "Welcome")
        if greeting and regular:
            draw.text_centered(screen, regular, self.c("text_dim"),
                               screen.width // 2, rects["greeting_y"], greeting)
        if rects.get("clock_y") and clock_font:
            now = datetime.datetime.now()
            time_text = now.strftime(self.config.get("clock", "time_format", "%H:%M"))
            draw.text_centered(screen, clock_font, self.c("text_bright"),
                               screen.width // 2, rects["clock_y"], time_text)
        if rects.get("date_y") and regular:
            now = datetime.datetime.now()
            date_text = now.strftime(self.config.get("clock", "date_format", "%A, %d %B %Y"))
            draw.text_centered(screen, regular, self.c("text"),
                               screen.width // 2, rects["date_y"], date_text)
        self.draw_entries(rects, regular)
        self.draw_inputs(rects, regular)
        self.draw_chips(rects, regular)
        self.draw_message(rects, regular)
        self.draw_power(regular)
        self.draw_music()
        self.draw_banner(clock_font, regular)
        self._clear_dirty()
        screen.sync()

    def _redraw_clock(self):
        rects = self.rects
        clock_y = rects.get("clock_y")
        date_y = rects.get("date_y")
        if clock_y is None and date_y is None:
            return
        clock_font = self.screen.font("clock")
        regular = self.screen.font("regular")
        top = (clock_y if clock_y is not None else date_y) - \
            (clock_font.ascent if clock_font else 20) - 2
        bottom = (date_y if date_y is not None else clock_y) + \
            (regular.descent if regular else 4) + 2
        self._copy_background(0, top, self.screen.width, bottom - top)
        now = datetime.datetime.now()
        if clock_y is not None and clock_font:
            draw.text_centered(
                self.screen, clock_font, self.c("text_bright"),
                self.screen.width // 2, clock_y,
                now.strftime(self.config.get("clock", "time_format", "%H:%M")))
        if date_y is not None and regular:
            draw.text_centered(
                self.screen, regular, self.c("text"),
                self.screen.width // 2, date_y,
                now.strftime(self.config.get("clock", "date_format",
                                             "%A, %d %B %Y")))

    def _redraw_input(self):
        key = self.focus
        if key not in ("username", "password"):
            return
        rect = self.rects.get(key)
        widget = self.input_focus()
        if rect is None or widget is None:
            return
        self._copy_background(*rect)
        if key == "password" and self.state == STATE_AUTH:
            x, y, w, h = rect
            draw.fill(self.screen, x, y, w, h, self.c("surface"))
            draw.outline(self.screen, x, y, w, h, self.c("border"))
            font = self.screen.font("regular")
            if font:
                draw.text_vcenter(self.screen, font, self.c("text_dim"),
                                  x + 12, y, h, "Authenticating…")
            return
        widget.rect = rect
        widget.draw(self.screen, focused=True, blink_on=self.blink_on,
                    accent_pixel=self.c("accent"))

    def _redraw_banner(self):
        if self.autologin_seconds is None:
            self._dirty = True
            return
        rects = self.rects
        y = rects.get("banner_y", int(self.screen.height * 0.44))
        clock_font = self.screen.font("clock")
        regular = self.screen.font("regular")
        top = y - (clock_font.ascent if clock_font else 20) - 2
        bottom = y + (clock_font.height if clock_font else 24) + 14
        if regular:
            bottom += regular.ascent + regular.descent
        self._copy_background(0, top, self.screen.width, bottom - top)
        self.draw_banner(clock_font, regular)

    def draw_entries(self, rects, font):
        if self.manual_mode or not self.entries:
            return
        for index, rect in rects["user_rects"].items():
            entry = self.entries[index]
            x, y, w, h = rect
            selected = index == self.entry_index
            hovered = index == self.hover_user_index and self.hover == "users"
            if selected:
                bg = "surface_active"
            elif hovered:
                bg = "surface_hover"
            else:
                bg = "surface"
            draw.fill(self.screen, x, y, w, h, self.c(bg))
            border = "border_focus" if selected else "border"
            draw.outline(self.screen, x, y, w, h, self.c(border))
            if font is None:
                continue
            label = entry["label"]
            text_pixel = self.c("text_bright" if selected else "text")
            sub = entry["user"]["name"] if entry["kind"] == KIND_USER else ""
            draw.text_vcenter(self.screen, font, text_pixel, x + 14, y, h, label)
            if sub:
                name_w = font.width(label)
                draw.text_vcenter(self.screen, font, self.c("text_dim"),
                                  x + 14 + name_w + 12, y, h, sub)

    def draw_inputs(self, rects, font):
        if self.manual_mode:
            username_rect = rects.get("username")
            if username_rect:
                self.username_input.rect = username_rect
                self.username_input.draw(self.screen, focused=self.focus == "username",
                                         blink_on=self.blink_on, accent_pixel=self.c("accent"))
        password_rect = rects.get("password")
        if password_rect:
            self.password_input.rect = password_rect
            if self.state == STATE_AUTH:
                x, y, w, h = password_rect
                draw.fill(self.screen, x, y, w, h, self.c("surface"))
                draw.outline(self.screen, x, y, w, h, self.c("border"))
                if font:
                    draw.text_vcenter(self.screen, font, self.c("text_dim"), x + 12, y, h,
                                      "Authenticating…")
            elif self.state in (STATE_PROMPT, STATE_SELECT):
                self.password_input.draw(self.screen,
                                         focused=self.focus == "password",
                                         blink_on=self.blink_on,
                                         accent_pixel=self.c("accent"))
        login_rect = rects.get("login")
        if login_rect:
            self.login_button.rect = login_rect
            enabled = self.state == STATE_PROMPT or (
                self.state == STATE_SELECT and self.manual_mode and self.username_input.text)
            self.login_button.draw(self.screen, hovered=self.hover == "login" and enabled,
                                   focused=self.focus == "login" and enabled, primary=True)

    def draw_chips(self, rects, font):
        chips = rects.get("chips", [])
        if not chips:
            return
        current = self.session_index()
        for session_index, chip_rect in chips:
            if session_index >= len(self.sessions):
                break
            chip = Chip(self.sessions[session_index]["name"])
            chip.rect = chip_rect
            chip.draw(self.screen, selected=session_index == current,
                      focused=self.focus == "sessions")

    def draw_message(self, rects, font):
        if not self.message or font is None:
            return
        text, kind = self.message
        pixel = self.c(MESSAGE_COLORS.get(kind, "info"))
        draw.text_centered(self.screen, font, pixel, self.screen.width // 2,
                           rects.get("message_y", 100), text)

    def draw_power(self, font):
        for key, button in self.power_buttons.items():
            button.draw(self.screen, hovered=self.hover == key,
                        focused=self.focus == key, primary=False)

    def draw_music(self):
        if self.music is None:
            return
        self.music_button.label = "Music On" if self.music.enabled else "Music Off"
        self.music_button.draw(self.screen, hovered=self.hover == "music")

    def draw_banner(self, clock_font, regular):
        if self.autologin_seconds is None:
            return
        if self.autologin_user:
            text = "Automatic login as %s in %d…" % (self.autologin_user, self.autologin_seconds)
        else:
            text = "Automatic guest login in %d…" % self.autologin_seconds
        y = self.rects.get("banner_y", int(self.screen.height * 0.44))
        if clock_font:
            draw.text_centered(self.screen, clock_font, self.c("text_bright"),
                               self.screen.width // 2, y, text)
        if regular:
            draw.text_centered(self.screen, regular, self.c("text_dim"),
                               self.screen.width // 2, y + (clock_font.height if clock_font else 24) + 14,
                               "Press any key to cancel")