"""Best-effort looping background music for the greeter.

The greeter ships a single theme track next to this module in
``spacer/sounds`` (``theme.ogg``).  It is played through the first
Ogg-capable command line player that is installed (PipeWire / PulseAudio /
ffmpeg / mpv / vorbis-tools / SoX) and looped for as long as the greeter
runs.  Music can be muted and unmuted at runtime.

Playback is always best-effort: it never raises and never blocks the UI
loop, so a machine without an audio server or player simply stays silent.
"""

import os
import shlex
import shutil
import subprocess
import sys

DEFAULT_VOLUME = 0.5

_SOUND_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "sounds")


def _clamp(volume):
    try:
        return max(0.0, min(1.0, float(volume)))
    except Exception:
        return DEFAULT_VOLUME


def _pct(volume):
    return int(round(_clamp(volume) * 100))


def theme_path(name="theme.ogg"):
    """Return the path to a bundled track, or None if it is missing."""
    if not name:
        return None
    if os.path.isabs(name):
        return name if os.path.exists(name) else None
    path = os.path.join(_SOUND_DIR, name)
    return path if os.path.exists(path) else None


def music_name(config):
    """Pick the track to play for the configured theme.

    The retro theme swaps the default theme.ogg for retro.ogg unless the
    user has explicitly configured a music_file of their own.
    """
    name = config.get("sound", "music_file", "theme.ogg") or "theme.ogg"
    if (config.get("ui", "theme", "dark").strip().lower() == "retro"
            and config.is_default("sound", "music_file")):
        name = "retro.ogg"
    return name


# (name, builder(path, volume, loop)).  Players that understand a native loop
# flag get it; the rest are restarted by poll().
_PLAYERS = (
    ("paplay", lambda p, v, loop: ["paplay", "--volume=%d" % int(round(_clamp(v) * 65536)), p]),
    ("pw-play", lambda p, v, loop: ["pw-play", "--volume=%.3f" % _clamp(v), p]),
    ("ffplay", lambda p, v, loop: [
        "ffplay", "-nodisp", "-autoexit", "-loglevel", "quiet",
        "-volume", str(_pct(v))] + (["-loop", "0"] if loop else []) + [p]),
    ("mpv", lambda p, v, loop: [
        "mpv", "--no-video", "--really-quiet", "--volume=%d" % _pct(v)]
        + (["--loop=inf"] if loop else []) + [p]),
    ("ogg123", lambda p, v, loop: ["ogg123", "-q"] + (["-k", "99999"] if loop else []) + [p]),
    ("cvlc", lambda p, v, loop: [
        "cvlc", "--intf", "dummy", "--play-and-exit"]
        + (["--loop"] if loop else []) + [p]),
    ("play", lambda p, v, loop: ["play", "-q"] + (["repeat", "99999"] if loop else []) + [p]),
)

_LOOP_CAPABLE = {"ffplay", "mpv", "ogg123", "cvlc", "play"}


def find_player():
    """Return the name of the first available Ogg-capable player, or None."""
    for name, _builder in _PLAYERS:
        if shutil.which(name):
            return name
    return None


def build_argv(player, path, volume=DEFAULT_VOLUME, loop=False):
    """Build the argv used to play *path* with *player* at *volume*."""
    for name, builder in _PLAYERS:
        if name == player:
            return builder(path, volume, loop)
    return [player, path]


class MusicPlayer:
    """Loops a music file until stopped or muted."""

    def __init__(self, path=None, volume=DEFAULT_VOLUME, loop=True, command=None):
        self.path = path
        self.volume = _clamp(volume)
        self.loop = loop
        self.command = command or None
        self.player = find_player()
        self.enabled = True
        self._proc = None
        self._respawn = loop and self.player not in _LOOP_CAPABLE

    def available(self):
        return bool(self.path) or bool(self.command)

    def _argv(self):
        if self.command:
            return shlex.split(self.command)
        if not self.player or not self.path:
            return None
        return build_argv(self.player, self.path, self.volume, self.loop)

    def start(self):
        if not self.enabled:
            return
        if self._proc is not None and self._proc.poll() is None:
            return
        argv = self._argv()
        if not argv:
            return
        try:
            self._proc = subprocess.Popen(
                argv, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except Exception:
            self._proc = None
            try:
                sys.stderr.write("\a")
                sys.stderr.flush()
            except Exception:
                pass

    def stop(self):
        if self._proc is not None:
            try:
                self._proc.terminate()
            except Exception:
                pass
            self._proc = None

    def poll(self):
        """Restart the track for players without a native loop flag."""
        if not self.enabled or not self._respawn:
            return
        if self._proc is not None and self._proc.poll() is not None:
            self._proc = None
            self.start()

    def toggle(self):
        """Toggle mute; returns the new enabled state."""
        self.enabled = not self.enabled
        if self.enabled:
            self.start()
        else:
            self.stop()
        return self.enabled
