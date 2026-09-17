import configparser
import os

DEFAULTS = {
    "ui": {
        "theme": "dark",
        "show_clock": "true",
        "show_date": "true",
        "brand": "Spacer",
        "stars": "true",
        "greeting": "Welcome",
    },
    "clock": {
        "time_format": "%H:%M",
        "date_format": "%A, %d %B %Y",
    },
    "colors": {
        "background_top": "#0b0f17",
        "background_bottom": "#151d2c",
        "accent": "#57c7ff",
        "accent_dim": "#2f6f9f",
        "text": "#dbe4f0",
        "text_dim": "#8b98ab",
        "text_bright": "#ffffff",
        "surface": "#1a2334",
        "surface_hover": "#223048",
        "surface_active": "#243a5c",
        "border": "#2e3f5c",
        "border_focus": "#57c7ff",
        "error": "#ff6b6b",
        "warning": "#ffd166",
        "info": "#57c7ff",
        "stars": "#3a4c6b",
    },
    "fonts": {
        "regular": (
            "-misc-fixed-medium-r-semicondensed--13-120-75-75-c-70-iso10646-1,"
            "-misc-fixed-medium-r-normal--13-120-75-75-c-80-iso10646-1,"
            "fixed,6x13"
        ),
        "clock": (
            "-misc-fixed-medium-r-semicondensed--20-200-75-75-c-100-iso10646-1,"
            "-misc-fixed-medium-r-semicondensed--18-180-75-75-c-90-iso10646-1,"
            "-misc-fixed-medium-r-semicondensed--16-160-75-75-c-80-iso10646-1,"
            "-misc-fixed-medium-r-semicondensed--13-120-75-75-c-70-iso10646-1,"
            "fixed"
        ),
        "small": (
            "-misc-fixed-medium-r-semicondensed--12-120-75-75-c-60-iso10646-1,"
            "-misc-fixed-medium-r-semicondensed--13-120-75-75-c-70-iso10646-1,"
            "fixed,6x13"
        ),
    },
    "layout": {
        "column_width": "480",
        "user_item_height": "44",
        "user_gap": "8",
        "max_visible_users": "10",
    },
    "power": {
        "show_power": "true",
        "poweroff_command": "systemctl poweroff",
        "reboot_command": "systemctl reboot",
        "suspend_command": "systemctl suspend",
    },
    "sound": {
        "music": "true",
        "music_file": "theme.ogg",
        "music_volume": "0.5",
        "music_command": "",
    },
}

CONFIG_PATHS = [
    "/etc/spacer.conf",
    "/etc/spacer/spacer.conf",
    os.path.expanduser("~/.config/spacer.conf"),
]

RETRO_COLORS = {
    "background_top": "#04100a",
    "background_bottom": "#0a1a10",
    "accent": "#00e255",
    "accent_dim": "#0f9d44",
    "text": "#35ff6a",
    "text_dim": "#1f8f45",
    "text_bright": "#7cffa0",
    "surface": "#0d1f13",
    "surface_hover": "#12301c",
    "surface_active": "#123a22",
    "border": "#1d2b1d",
    "border_focus": "#00e255",
    "error": "#ff5f57",
    "warning": "#ffd166",
    "info": "#35ff6a",
    "stars": "#1a4a2c",
}


class SpacerConfig:
    def __init__(self, paths=None):
        self._parser = configparser.ConfigParser(interpolation=None)
        self._parser.read_dict(DEFAULTS)
        for path in paths or CONFIG_PATHS:
            try:
                self._parser.read(path)
            except (configparser.Error, OSError):
                continue
        self._apply_theme()

    def _apply_theme(self):
        if self.get("ui", "theme", "dark").strip().lower() != "retro":
            return
        for key, retro_val in RETRO_COLORS.items():
            if self.is_default("colors", key):
                self._parser.set("colors", key, retro_val)

    def is_default(self, section, key):
        if key not in DEFAULTS.get(section, {}):
            return False
        if not self._parser.has_option(section, key):
            return True
        return self._parser.get(section, key) == DEFAULTS[section][key]

    def get(self, section, key, default=None):
        if self._parser.has_option(section, key):
            return self._parser.get(section, key)
        return default

    def get_bool(self, section, key, default=False):
        value = self.get(section, key)
        if value is None:
            return default
        return value.strip().lower() in ("true", "1", "yes", "on")

    def get_int(self, section, key, default=0):
        value = self.get(section, key)
        if value is None:
            return default
        try:
            return int(value)
        except ValueError:
            return default

    def get_color(self, section, key, default="#ffffff"):
        value = self.get(section, key, default)
        value = value.strip()
        if not value.startswith("#"):
            value = "#" + value
        if len(value) != 7:
            return default
        return value

    def get_fonts(self, role):
        value = self.get("fonts", role, "")
        return [part.strip() for part in value.split(",") if part.strip()]