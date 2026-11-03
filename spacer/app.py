"""Spacer — a LightDM greeter written with customtkinter.

A login screen for LightDM with user selection, password entry,
session switching, power actions, and automatic login countdown.
The UI is built with customtkinter instead of raw X11 drawing.
"""

from __future__ import annotations

import datetime
import os
import select
import shlex
import signal
import subprocess
import sys
import time
from typing import Optional

import customtkinter as ctk

from . import accounts, protocol, sound
from .client import LightDMClient
from .config import SpacerConfig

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
MESSAGE_COLORS = {
    "error": "#ff6b6b",
    "warning": "#ffd166",
    "info": "#57c7ff",
}


class GreeterClient(LightDMClient):
    """LightDM client that forwards events to the GreeterApp."""

    def __init__(self, app: "GreeterApp"):
        self.app = app
        super().__init__()

    def on_connected(self) -> None:
        self.app.on_connected()

    def on_prompt(self, username: str, messages: list) -> None:
        self.app.on_prompt(username, messages)

    def on_end_authentication(self, username: str, result: int) -> None:
        self.app.on_end_authentication(username, result)

    def on_session_result(self, result: int) -> None:
        self.app.on_session_result(result)

    def on_shared_dir_result(self, directory: str) -> None:
        pass

    def on_idle(self) -> None:
        self.app.on_idle()

    def on_reset(self) -> None:
        self.app.on_reset()


class GreeterApp:
    """The Spacer greeter application with a customtkinter UI."""

    def __init__(self, config: SpacerConfig):
        self.config = config
        self.client: Optional[GreeterClient] = None
        self.running = True
        self.exit_code = 0
        self.state = STATE_CONNECTING
        self.users = accounts.list_users()
        self.sessions = accounts.list_sessions()
        self.entries: list[dict] = []
        self.entry_index = 0
        self.scroll = 0
        self.manual_mode = False
        self.responses: list[str] = []
        self.responses_needed = 0
        self.prompt_text = ""
        self.message: Optional[tuple[str, str]] = None
        self.selected_session: Optional[str] = None
        self.autologin_seconds: Optional[int] = None
        self.autologin_user: Optional[str] = None
        self.focus: Optional[str] = None
        self.blink_on = True

        # CTk UI widgets
        self.root: Optional[ctk.CTk] = None
        self._container: Optional[ctk.CTkFrame] = None
        self._users_frame: Optional[ctk.CTkScrollableFrame] = None
        self._auth_frame: Optional[ctk.CTkFrame] = None
        self._chips_frame: Optional[ctk.CTkFrame] = None
        self._power_frame: Optional[ctk.CTkFrame] = None
        self._clock_date_frame: Optional[ctk.CTkFrame] = None

        self._brand_label: Optional[ctk.CTkLabel] = None
        self._greeting_label: Optional[ctk.CTkLabel] = None
        self._clock_label: Optional[ctk.CTkLabel] = None
        self._date_label: Optional[ctk.CTkLabel] = None
        self._message_label: Optional[ctk.CTkLabel] = None
        self._banner_label: Optional[ctk.CTkLabel] = None

        self._username_entry: Optional[ctk.CTkEntry] = None
        self._password_entry: Optional[ctk.CTkEntry] = None
        self._login_button: Optional[ctk.CTkButton] = None

        self._user_buttons: list[ctk.CTkButton] = []
        self._session_chips: list[ctk.CTkButton] = []
        self._power_buttons: dict[str, ctk.CTkButton] = {}
        self._music_button: Optional[ctk.CTkButton] = None

        self._after_ids: list[str] = []

        self._setup_music()

    # ------------------------------------------------------------------
    # Config helpers
    # ------------------------------------------------------------------
    def c(self, name: str) -> str:
        """Return a color value from the config."""
        return self.config.get_color("colors", name)

    # ------------------------------------------------------------------
    # Music
    # ------------------------------------------------------------------
    def _setup_music(self) -> None:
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

    # ------------------------------------------------------------------
    # LightDM hints
    # ------------------------------------------------------------------
    def hint(self, name: str, default=None):
        if self.client is None:
            return default
        return self.client.hint(name, default)

    def hint_bool(self, name: str, default: bool = False) -> bool:
        if self.client is None:
            return default
        return self.client.hint_bool(name, default)

    def hint_int(self, name: str, default: int = 0) -> int:
        if self.client is None:
            return default
        return self.client.hint_int(name, default)

    def attach_client(self, client: GreeterClient) -> None:
        self.client = client

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------
    def start(self) -> int:
        signal.signal(signal.SIGTERM, self._on_signal)
        signal.signal(signal.SIGINT, self._on_signal)
        signal.signal(signal.SIGHUP, self._on_signal)

        self._build_ui()

        if self.client is not None:
            try:
                self.client.connect()
            except Exception as exc:
                self._fail("failed to connect to LightDM daemon: %s" % exc)
                return self.exit_code
        else:
            self.on_connected()

        self._reschedule_clock()
        self._arm_blink()
        self._arm_autologin()
        if self.music is not None:
            self.music.start()

        # Poll the LightDM fd on Tk's event loop
        self._poll_lightdm()

        self.root.mainloop()

        if self.music is not None:
            self.music.stop()
        return self.exit_code

    def _on_signal(self, signum, frame) -> None:
        self.running = False
        if self.root is not None:
            self.root.quit()

    def _fail(self, text: str) -> None:
        self.exit_code = 1
        self.running = False
        print("spacer: %s" % text, file=sys.stderr)
        if self.root is not None:
            self.root.quit()

    # ------------------------------------------------------------------
    # UI construction
    # ------------------------------------------------------------------
    def _build_ui(self) -> None:
        self.root = ctk.CTk()
        self.root.title("Spacer")
        self.root.attributes("-fullscreen", True)
        self.root.configure(fg_color=self.c("background_top"))

        self.root.bind("<Key>", self._on_key)
        self.root.bind("<Button-1>", self._on_button_press)
        self.root.bind("<Motion>", self._on_motion)
        self.root.bind("<Escape>", lambda _e: self.on_escape())
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)

        # Centered column container
        self._container = ctk.CTkFrame(self.root, fg_color="transparent")
        self._container.place(relx=0.5, rely=0.5, anchor="center")

        # Brand
        brand = self.config.get("ui", "brand", "Spacer")
        self._brand_label = ctk.CTkLabel(
            self._container,
            text=brand,
            font=ctk.CTkFont(family="DejaVu Sans", size=12),
            text_color=self.c("text_dim"),
        )
        self._brand_label.pack(pady=(0, 20))

        # Greeting
        greeting = self.config.get("ui", "greeting", "Welcome")
        self._greeting_label = ctk.CTkLabel(
            self._container,
            text=greeting,
            font=ctk.CTkFont(family="DejaVu Sans", size=18, weight="bold"),
            text_color=self.c("text_dim"),
        )
        self._greeting_label.pack(pady=(0, 30))

        # Clock / date
        self._clock_date_frame = ctk.CTkFrame(self._container, fg_color="transparent")
        self._clock_date_frame.pack(pady=(0, 40))

        self._clock_label = ctk.CTkLabel(
            self._clock_date_frame,
            text="",
            font=ctk.CTkFont(family="DejaVu Sans", size=24, weight="bold"),
            text_color=self.c("text_bright"),
        )
        self._clock_label.pack()

        self._date_label = ctk.CTkLabel(
            self._clock_date_frame,
            text="",
            font=ctk.CTkFont(family="DejaVu Sans", size=13),
            text_color=self.c("text"),
        )
        self._date_label.pack()

        # Users area (scrollable)
        self._users_frame = ctk.CTkScrollableFrame(
            self._container,
            fg_color="transparent",
            width=480,
            height=400,
        )

        # Auth area (manual mode)
        self._auth_frame = ctk.CTkFrame(self._container, fg_color="transparent")

        self._username_entry = ctk.CTkEntry(
            self._auth_frame,
            placeholder_text="Username",
            width=360,
            font=ctk.CTkFont(family="DejaVu Sans", size=14),
        )
        self._username_entry.pack(pady=(0, 10))

        self._password_entry = ctk.CTkEntry(
            self._auth_frame,
            placeholder_text="Password",
            show="•",
            width=360,
            font=ctk.CTkFont(family="DejaVu Sans", size=14),
        )
        self._password_entry.pack(pady=(0, 10))

        self._login_button = ctk.CTkButton(
            self._auth_frame,
            text="Log In",
            command=self._on_login_click,
            width=100,
            fg_color=self.c("accent"),
            hover_color=self.c("border_focus"),
        )
        self._login_button.pack()

        # Message label
        self._message_label = ctk.CTkLabel(
            self._container,
            text="",
            font=ctk.CTkFont(family="DejaVu Sans", size=12),
            text_color=self.c("text_dim"),
            wraplength=400,
        )
        self._message_label.pack(pady=(10, 0))

        # Session chips
        self._chips_frame = ctk.CTkFrame(self._container, fg_color="transparent")

        # Power buttons (bottom right)
        self._power_frame = ctk.CTkFrame(self.root, fg_color="transparent")
        self._power_frame.place(relx=1.0, rely=1.0, anchor="se", x=-20, y=-20)

        for key in ("suspend", "restart", "poweroff"):
            btn = ctk.CTkButton(
                self._power_frame,
                text=POWER_BUTTON_LABELS[key],
                width=80,
                height=32,
                command=lambda k=key: self.power_action(k),
                fg_color="transparent",
                hover_color=self.c("surface_hover"),
                text_color=self.c("text_dim"),
                border_width=1,
                border_color=self.c("border"),
            )
            btn.pack(side="right", padx=5)
            self._power_buttons[key] = btn

        # Music button (bottom left)
        if self.music is not None:
            self._music_button = ctk.CTkButton(
                self.root,
                text="Music On",
                width=90,
                height=28,
                command=self._on_music_click,
                fg_color="transparent",
                hover_color=self.c("surface_hover"),
                text_color=self.c("text_dim"),
                border_width=1,
                border_color=self.c("border"),
            )
            self._music_button.place(relx=0.0, rely=1.0, anchor="sw", x=20, y=-20)

        # Autologin banner
        self._banner_label = ctk.CTkLabel(
            self._container,
            text="",
            font=ctk.CTkFont(family="DejaVu Sans", size=12),
            text_color=self.c("text_dim"),
        )

        self._refresh_ui()

    # ------------------------------------------------------------------
    # UI refresh
    # ------------------------------------------------------------------
    def _refresh_ui(self) -> None:
        """Rebuild the UI based on current state."""
        for btn in self._user_buttons:
            btn.destroy()
        self._user_buttons = []

        for chip in self._session_chips:
            chip.destroy()
        self._session_chips = []

        self._users_frame.pack_forget()
        self._auth_frame.pack_forget()
        self._chips_frame.pack_forget()
        self._banner_label.pack_forget()

        if self.state == STATE_BLANK:
            return

        # Users list
        if not self.manual_mode and self.entries:
            self._users_frame.pack(pady=(0, 20))
            for index, entry in enumerate(self.entries):
                selected = index == self.entry_index
                btn = ctk.CTkButton(
                    self._users_frame,
                    text=entry["label"],
                    width=440,
                    height=40,
                    fg_color=self.c("surface_active") if selected else self.c("surface"),
                    hover_color=self.c("surface_hover"),
                    text_color=self.c("text_bright" if selected else "text"),
                    anchor="w",
                    command=lambda idx=index: self._on_user_click(idx),
                )
                btn.pack(pady=2, padx=10)
                self._user_buttons.append(btn)
        elif self.manual_mode:
            self._auth_frame.pack(pady=(0, 20))

        # Session chips
        if self.sessions_visible():
            self._chips_frame.pack(pady=(0, 20))
            current = self.session_index()
            for i, session in enumerate(self.sessions):
                chip = ctk.CTkButton(
                    self._chips_frame,
                    text=session["name"],
                    width=90,
                    height=30,
                    fg_color=self.c("surface_active") if i == current else self.c("surface"),
                    hover_color=self.c("surface_hover"),
                    text_color=self.c("text_bright" if i == current else "text_dim"),
                    command=lambda idx=i: self._on_session_click(idx),
                )
                chip.pack(side="left", padx=5)
                self._session_chips.append(chip)

        # Autologin banner
        if self.autologin_seconds is not None:
            self._update_banner()
            self._banner_label.pack(pady=(10, 0))

        self._update_message()

    def _update_clock(self) -> None:
        now = datetime.datetime.now()
        if self._clock_label is not None:
            self._clock_label.configure(
                text=now.strftime(self.config.get("clock", "time_format", "%H:%M")))
        if self._date_label is not None:
            self._date_label.configure(
                text=now.strftime(self.config.get("clock", "date_format",
                                                    "%A, %d %B %Y")))

    def _update_banner(self) -> None:
        if self._banner_label is not None and self.autologin_seconds is not None:
            if self.autologin_user:
                text = "Automatic login as %s in %d…" % (
                    self.autologin_user, self.autologin_seconds)
            else:
                text = "Automatic guest login in %d…" % self.autologin_seconds
            self._banner_label.configure(text=text)

    def _update_message(self) -> None:
        if self._message_label is not None:
            if self.message:
                text, kind = self.message
                self._message_label.configure(
                    text=text,
                    text_color=MESSAGE_COLORS.get(kind, "#57c7ff"),
                )
            else:
                self._message_label.configure(text="")

    # ------------------------------------------------------------------
    # Event handlers
    # ------------------------------------------------------------------
    def _on_key(self, event) -> None:
        if self.wake():
            return
        if self.autologin_seconds is not None:
            self.cancel_autologin()

        keysym = event.keysym
        if keysym in ("Return", "KP_Enter"):
            self.on_return()
        elif keysym == "Tab":
            self.on_tab(backward=bool(event.state & 0x0001))
        elif keysym == "Escape":
            self.on_escape()
        elif keysym == "BackSpace":
            field = self._focused_entry()
            if field is not None:
                field.delete(len(field.get()) - 1, "end")
        elif keysym in ("Left", "Right"):
            self.on_arrow(1 if keysym == "Right" else -1, horizontal=True)
        elif keysym in ("Up", "Down"):
            self.on_arrow(1 if keysym == "Down" else -1, horizontal=False)
        elif keysym == "Delete":
            field = self._focused_entry()
            if field is not None:
                field.delete(0, "end")
        elif len(keysym) == 1 and keysym.isprintable():
            field = self._focused_entry()
            if field is not None and len(field.get()) < 256:
                field.insert("end", keysym)

    def _focused_entry(self) -> Optional[ctk.CTkEntry]:
        if self.focus == "username" and self._username_entry is not None:
            return self._username_entry
        if self.focus == "password" and self._password_entry is not None:
            return self._password_entry
        return None

    def _on_button_press(self, event) -> None:
        pass  # CTk handles clicks via button commands

    def _on_motion(self, event) -> None:
        pass

    def _on_close(self) -> None:
        self.running = False
        if self.root is not None:
            self.root.quit()

    def _on_user_click(self, index: int) -> None:
        if self.autologin_seconds is not None:
            self.cancel_autologin()
        entry = self.entries[index]
        was_selected = self.entry_index == index
        self.entry_index = index
        if entry["kind"] in (KIND_MANUAL, KIND_GUEST) or was_selected:
            self.activate_entry(entry)
        else:
            self.focus = "users"
            self._refresh_ui()

    def _on_session_click(self, index: int) -> None:
        if index < len(self.sessions):
            self.selected_session = self.sessions[index]["key"]
            self._refresh_ui()

    def _on_login_click(self) -> None:
        if self.state == STATE_PROMPT:
            self.submit_response()
        elif (self.state == STATE_SELECT and self.manual_mode
              and self._username_entry is not None
              and self._username_entry.get()):
            self.start_auth(self._username_entry.get())

    def _on_music_click(self) -> None:
        if self.music is not None:
            self.music.toggle()

    # ------------------------------------------------------------------
    # LightDM polling
    # ------------------------------------------------------------------
    def _poll_lightdm(self) -> None:
        if self.client is not None and self.client.fileno() is not None:
            try:
                r, _, _ = select.select(
                    [self.client.fileno()], [], [], 0)
                if r:
                    alive = self.client.pump()
                    if not alive:
                        self.running = False
                        self.root.quit()
                        return
            except Exception:
                pass
        if self.running:
            self.root.after(50, self._poll_lightdm)

    # ------------------------------------------------------------------
    # Timer helpers
    # ------------------------------------------------------------------
    def _schedule(self, callback, ms: int) -> str:
        aid = self.root.after(ms, callback)
        self._after_ids.append(aid)
        return aid

    def _cancel_all_after(self) -> None:
        for aid in self._after_ids:
            try:
                self.root.after_cancel(aid)
            except Exception:
                pass
        self._after_ids = []

    def _reschedule_clock(self) -> None:
        self._update_clock()
        self._schedule(self._reschedule_clock, 1000)

    def _arm_blink(self) -> None:
        pass  # CTk entries have native blinking cursors

    def _arm_autologin(self) -> None:
        if self.autologin_seconds is not None:
            self._schedule(self._autologin_tick, 1000)

    # ------------------------------------------------------------------
    # State machine
    # ------------------------------------------------------------------
    def set_message(self, text: str, kind: str = "info") -> None:
        self.message = (text, kind)
        self._update_message()

    def on_connected(self) -> None:
        autologin_user = self.hint("autologin-user")
        autologin_guest = self.hint_bool("autologin-guest")
        timeout = self.hint_int("autologin-timeout")
        if ((autologin_user or autologin_guest)
                and timeout > 0 and self.client is not None):
            self.autologin_user = autologin_user
            self.autologin_seconds = timeout
            self.state = STATE_SELECT
            self._arm_autologin()
            self._refresh_ui()
            return
        self.to_select()

    def to_select(self) -> None:
        self.entries = []
        for user in self.users:
            self.entries.append({
                "kind": KIND_USER,
                "user": user,
                "label": user["real_name"],
            })
        if self.hint_bool("has-guest-account"):
            self.entries.append({
                "kind": KIND_GUEST,
                "user": None,
                "label": "Guest Session",
            })
        if self.hint_bool("show-manual-login") or not self.entries:
            self.entries.append({
                "kind": KIND_MANUAL,
                "user": None,
                "label": "Manual Login",
            })
        self.manual_mode = False
        if self._username_entry is not None:
            self._username_entry.delete(0, "end")
        if self._password_entry is not None:
            self._password_entry.delete(0, "end")
        self.responses = []
        self.responses_needed = 0
        self.prompt_text = ""
        self.state = STATE_SELECT
        selected = self.hint("select-user")
        self.entry_index = 0
        for i, entry in enumerate(self.entries):
            if (entry["kind"] == KIND_USER
                    and entry["user"]["name"] == selected):
                self.entry_index = i
                break
        self.focus = "username" if self.manual_mode else "users"
        self._refresh_ui()

    def current_entry(self) -> Optional[dict]:
        if 0 <= self.entry_index < len(self.entries):
            return self.entries[self.entry_index]
        return None

    def activate_entry(self, entry: Optional[dict]) -> None:
        if entry is None:
            return
        if entry["kind"] == KIND_USER:
            self.start_auth(entry["user"]["name"])
        elif entry["kind"] == KIND_GUEST:
            self.start_guest_auth()
        elif entry["kind"] == KIND_MANUAL:
            self.manual_mode = True
            self.focus = "username"
            self._refresh_ui()

    def start_auth(self, username: str) -> None:
        self._reset_auth()
        if self.client is None:
            self.set_message(
                "smoke mode: would authenticate %s" % username, "info")
            return
        self.state = STATE_AUTH
        self.client.authenticate(username)
        self._refresh_ui()

    def start_guest_auth(self) -> None:
        self._reset_auth()
        if self.client is None:
            self.set_message(
                "smoke mode: would start guest session", "info")
            return
        self.state = STATE_AUTH
        self.client.authenticate_as_guest()
        self._refresh_ui()

    def _reset_auth(self) -> None:
        self.responses = []
        self.responses_needed = 0
        self.prompt_text = ""
        self.message = None

    def on_prompt(self, username: str, messages: list) -> None:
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
            if self._password_entry is not None:
                self._password_entry.delete(0, "end")
            self.state = STATE_PROMPT
            self.focus = "password"
        self._refresh_ui()

    def submit_response(self) -> None:
        if self.responses_needed <= 0:
            return
        pw = self._password_entry.get() if self._password_entry is not None else ""
        self.responses.append(pw)
        if self._password_entry is not None:
            self._password_entry.delete(0, "end")
        self.responses_needed -= 1
        if self.responses_needed == 0:
            if self.client is not None:
                self.client.respond(self.responses)
            self.responses = []
            self.state = STATE_AUTH
        self._refresh_ui()

    def on_end_authentication(self, username: str, result: int) -> None:
        if result == 0:
            self.state = STATE_STARTING
            self.set_message("Starting session…", "info")
            session = self.chosen_session()
            if self.client is not None:
                self.client.start_session(session)
            else:
                self.running = False
                if self.root is not None:
                    self.root.quit()
        else:
            self.set_message(
                protocol.PAM_RESULTS.get(
                    result, "Authentication failed (%d)" % result),
                "error")
            self.to_select()
        self._refresh_ui()

    def chosen_session(self) -> str:
        if self.selected_session is not None:
            return self.selected_session
        default = self.hint("default-session")
        if default:
            return default
        return ""

    def on_session_result(self, result: int) -> None:
        if result == 0:
            self.running = False
            self.exit_code = 0
            if self.root is not None:
                self.root.quit()
        else:
            self.set_message(
                "Failed to start session (error %d)" % result, "error")
            self.to_select()
        self._refresh_ui()

    def on_idle(self) -> None:
        self.state = STATE_BLANK
        self._refresh_ui()

    def on_reset(self) -> None:
        self.autologin_seconds = None
        self.on_connected()

    def _autologin_tick(self) -> None:
        if self.autologin_seconds is None:
            return
        self.autologin_seconds -= 1
        self._update_banner()
        if self.autologin_seconds <= 0:
            self.autologin_seconds = None
            if self.client is not None:
                try:
                    self.client.authenticate_autologin()
                except Exception as exc:
                    self.set_message(str(exc), "error")
                self._reset_auth()
                self.state = STATE_AUTH
            self._refresh_ui()
        else:
            self._schedule(self._autologin_tick, 1000)

    def cancel_autologin(self) -> None:
        if self.autologin_seconds is not None:
            self.autologin_seconds = None
            self.to_select()

    def wake(self) -> bool:
        if self.state == STATE_BLANK:
            self.to_select()
            self._refresh_ui()
            return True
        return False

    def on_return(self) -> None:
        if self.state == STATE_PROMPT:
            self.submit_response()
        elif self.state == STATE_SELECT:
            if self.manual_mode:
                if (self.focus == "username"
                        and self._username_entry is not None
                        and self._username_entry.get()):
                    self.start_auth(self._username_entry.get())
            else:
                self.activate_entry(self.current_entry())

    def on_tab(self, backward: bool = False) -> None:
        ring = self.focus_ring()
        if not ring:
            return
        if self.focus not in ring:
            self.focus = ring[0]
        else:
            index = ring.index(self.focus)
            index = index - 1 if backward else index + 1
            self.focus = ring[index % len(ring)]
        self._refresh_ui()

    def focus_ring(self) -> list[str]:
        ring: list[str] = []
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

    def on_escape(self) -> None:
        if self.state in (STATE_PROMPT, STATE_AUTH):
            if self.client is not None:
                self.client.cancel_authentication()
            if self._password_entry is not None:
                self._password_entry.delete(0, "end")
            self.responses = []
            self.responses_needed = 0
            self.to_select()
        elif self.state == STATE_SELECT and self.manual_mode:
            self.manual_mode = False
            self.focus = "users"
            self._refresh_ui()

    def on_arrow(self, direction: int, horizontal: bool) -> None:
        if self.state != STATE_SELECT:
            return
        if self.focus == "users" and not horizontal:
            if self.entries:
                self.entry_index = (
                    self.entry_index + direction) % len(self.entries)
                self._refresh_ui()
        elif self.focus == "sessions" and horizontal:
            if self.sessions:
                current = self.session_index()
                self.selected_session = self.sessions[
                    (current + direction) % len(self.sessions)]["key"]
                self._refresh_ui()

    def session_index(self) -> int:
        if self.selected_session is None:
            return 0
        for i, session in enumerate(self.sessions):
            if session["key"] == self.selected_session:
                return i
        return 0

    def sessions_visible(self) -> bool:
        return (len(self.sessions) > 1
                and self.state in (STATE_SELECT, STATE_AUTH, STATE_PROMPT))

    def power_action(self, kind: str) -> None:
        command = self.config.get("power", "%s_command" % kind)
        if not command:
            return
        self.set_message(POWER_ACTION_LABELS.get(kind, "…"), "info")
        try:
            subprocess.Popen(shlex.split(command), start_new_session=True)
        except OSError as exc:
            self.set_message(
                "Failed to run %s: %s" % (command, exc), "error")
