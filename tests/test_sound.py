import tempfile
import os
import unittest

from spacer.config import SpacerConfig
from spacer.sound import MusicPlayer, build_argv, find_player, music_name, theme_path


class SoundTests(unittest.TestCase):
    def test_theme_track_is_bundled(self):
        self.assertIsNotNone(theme_path("theme.ogg"))

    def test_theme_path_absolute(self):
        self.assertIsNone(theme_path("/nonexistent/nope.ogg"))

    def test_ffplay_gets_loop_flag(self):
        argv = build_argv("ffplay", "/tmp/a.ogg", 0.5, loop=True)
        self.assertIn("-loop", argv)
        self.assertIn("0", argv)

    def test_ffplay_without_loop(self):
        argv = build_argv("ffplay", "/tmp/a.ogg", 0.5, loop=False)
        self.assertNotIn("-loop", argv)

    def test_paplay_has_no_loop(self):
        argv = build_argv("paplay", "/tmp/a.ogg", 0.5, loop=True)
        self.assertEqual(argv[0], "paplay")

    def test_find_player_returns_name_or_none(self):
        player = find_player()
        self.assertTrue(player is None or isinstance(player, str))

    def test_custom_command_overrides_player(self):
        player = MusicPlayer(path=None, command="echo hello")
        self.assertEqual(player._argv(), ["echo", "hello"])

    def test_available_requires_path_or_command(self):
        self.assertFalse(MusicPlayer(path=None).available())
        self.assertTrue(MusicPlayer(path=None, command="true").available())

    def test_toggle_flips_enabled(self):
        player = MusicPlayer(path=None, command="true")
        self.assertTrue(player.enabled)
        player.toggle()
        self.assertFalse(player.enabled)
        player.toggle()
        self.assertTrue(player.enabled)

    def _conf(self, text):
        with tempfile.NamedTemporaryFile("w", suffix=".conf", delete=False) as fh:
            fh.write(text)
            path = fh.name
        self.addCleanup(os.unlink, path)
        return SpacerConfig([path])

    def test_music_name_default_theme(self):
        config = self._conf("")
        self.assertEqual(music_name(config), "theme.ogg")

    def test_music_name_retro_swaps(self):
        config = self._conf("[ui]\ntheme = retro\n")
        self.assertEqual(music_name(config), "retro.ogg")

    def test_music_name_retro_respects_custom(self):
        config = self._conf(
            "[ui]\ntheme = retro\n\n[sound]\nmusic_file = /tmp/mine.ogg\n")
        self.assertEqual(music_name(config), "/tmp/mine.ogg")

    def test_retro_track_is_bundled(self):
        self.assertIsNotNone(theme_path("retro.ogg"))


if __name__ == "__main__":
    unittest.main()
