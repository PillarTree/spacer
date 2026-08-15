import os
import tempfile
import unittest

from spacer.config import SpacerConfig


class ConfigTests(unittest.TestCase):
    def test_defaults(self):
        config = SpacerConfig([])
        self.assertTrue(config.get_bool("ui", "show_clock"))
        self.assertEqual(config.get("ui", "brand"), "Spacer")
        self.assertEqual(config.get_color("colors", "accent"), "#57c7ff")
        self.assertEqual(config.get_int("layout", "user_item_height", 0), 44)
        fonts = config.get_fonts("regular")
        self.assertIn("fixed", fonts)
        self.assertEqual(config.get("power", "poweroff_command"), "systemctl poweroff")

    def test_override(self):
        with tempfile.NamedTemporaryFile("w", suffix=".conf", delete=False) as fh:
            fh.write("[colors]\naccent = #ff0000\n\n[ui]\nstars = false\n\n[power]\npoweroff_command = /sbin/poweroff -f\n")
            path = fh.name
        try:
            config = SpacerConfig([path])
            self.assertEqual(config.get_color("colors", "accent"), "#ff0000")
            self.assertFalse(config.get_bool("ui", "stars"))
            self.assertEqual(config.get("power", "poweroff_command"), "/sbin/poweroff -f")
        finally:
            os.unlink(path)

    def test_bad_color_falls_back(self):
        with tempfile.NamedTemporaryFile("w", suffix=".conf", delete=False) as fh:
            fh.write("[colors]\naccent = red\n")
            path = fh.name
        try:
            config = SpacerConfig([path])
            self.assertEqual(config.get_color("colors", "accent"), "#ffffff")
        finally:
            os.unlink(path)

    def test_missing_file_ignored(self):
        config = SpacerConfig(["/nonexistent/spacer.conf"])
        self.assertEqual(config.get("ui", "brand"), "Spacer")

    def test_get_fonts_strips_whitespace(self):
        config = SpacerConfig([])
        fonts = config.get_fonts("regular")
        self.assertTrue(all(font == font.strip() for font in fonts))


if __name__ == "__main__":
    unittest.main()