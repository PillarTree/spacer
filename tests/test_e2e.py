import os
import pwd
import shutil
import socket
import subprocess
import sys
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from mock_daemon import MockDaemon
from spacer import protocol

DISPLAY = ":98"
PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def first_login_user():
    for entry in pwd.getpwall():
        if entry.pw_uid >= 1000 and entry.pw_uid < 65534 and entry.pw_shell not in (
                "/bin/false", "/usr/sbin/nologin", "/usr/bin/nologin"):
            return entry.pw_name
    return None


def xdotool(*args):
    subprocess.run(["xdotool", *args], check=True,
                   env={**os.environ, "DISPLAY": DISPLAY})


class E2ETests(unittest.TestCase):
    xvfb = None

    @classmethod
    def setUpClass(cls):
        if not shutil.which("xdotool"):
            raise unittest.SkipTest("xdotool not available")
        cls.xvfb = subprocess.Popen(
            ["Xvfb", DISPLAY, "-screen", "0", "1280x800x24", "-nolisten", "tcp"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        deadline = time.time() + 5
        while time.time() < deadline:
            try:
                sock = socket.socket(socket.AF_UNIX)
                sock.connect("/tmp/.X11-unix/X98")
                sock.close()
                break
            except OSError:
                time.sleep(0.1)
        else:
            raise RuntimeError("Xvfb did not start")

    @classmethod
    def tearDownClass(cls):
        if cls.xvfb:
            cls.xvfb.terminate()
            cls.xvfb.wait(timeout=5)

    def wait_for_window(self, timeout=5.0):
        deadline = time.time() + timeout
        while time.time() < deadline:
            result = subprocess.run(
                ["xdotool", "search", "--name", ".*"], capture_output=True,
                env={**os.environ, "DISPLAY": DISPLAY})
            if result.stdout.strip():
                return True
            time.sleep(0.1)
        return False

    def test_keyboard_login_flow(self):
        user = first_login_user()
        if user is None:
            self.skipTest("no login users on this system")
        daemon = MockDaemon(display=DISPLAY, cwd=PROJECT_ROOT)
        daemon.start()
        try:
            daemon.send_connected({
                "show-manual-login": "true",
                "has-guest-account": "false",
                "hide-users": "false",
            })
            time.sleep(0.5)
            xdotool("key", "--clearmodifiers", "Return")
            reader = daemon.expect(protocol.GREETER_MESSAGE_AUTHENTICATE)
            sequence = reader.int()
            self.assertEqual(reader.string(), user)
            sequence = 1
            daemon.send_prompt(sequence, user, [
                (protocol.PAM_TEXT_INFO, "Welcome"),
                (protocol.PAM_PROMPT_ECHO_OFF, "Password:"),
            ])
            xdotool("type", "--clearmodifiers", "--delay", "30", "hunter2")
            xdotool("key", "--clearmodifiers", "Return")
            reader = daemon.expect(protocol.GREETER_MESSAGE_CONTINUE_AUTHENTICATION)
            count = reader.int()
            secrets = [reader.string() for _ in range(count)]
            self.assertEqual(secrets, ["hunter2"])
            daemon.send_end(sequence, user, protocol.PAM_SUCCESS)
            reader = daemon.expect(protocol.GREETER_MESSAGE_START_SESSION)
            self.assertEqual(reader.string(), "")
            daemon.send_session_result(0)
            code = daemon.wait_exit()
            self.assertEqual(code, 0)
        finally:
            daemon.proc.kill()

    def test_escape_cancels_authentication(self):
        user = first_login_user()
        if user is None:
            self.skipTest("no login users on this system")
        daemon = MockDaemon(display=DISPLAY, cwd=PROJECT_ROOT)
        daemon.start()
        try:
            daemon.send_connected({
                "show-manual-login": "true",
                "has-guest-account": "false",
                "hide-users": "false",
            })
            time.sleep(0.5)
            xdotool("key", "--clearmodifiers", "Return")
            reader = daemon.expect(protocol.GREETER_MESSAGE_AUTHENTICATE)
            sequence = reader.int()
            self.assertEqual(reader.string(), user)
            daemon.send_prompt(sequence, user, [(protocol.PAM_PROMPT_ECHO_OFF, "Password:")])
            time.sleep(0.5)
            xdotool("key", "--clearmodifiers", "Escape")
            daemon.expect(protocol.GREETER_MESSAGE_CANCEL_AUTHENTICATION)
            xdotool("key", "--clearmodifiers", "Return")
            daemon.expect(protocol.GREETER_MESSAGE_AUTHENTICATE)
        finally:
            daemon.proc.kill()

    def test_autologin_flow(self):
        daemon = MockDaemon(display=DISPLAY, cwd=PROJECT_ROOT)
        daemon.start()
        try:
            daemon.send_connected({
                "autologin-user": "alice",
                "autologin-timeout": "1",
                "default-session": "gnome",
                "show-manual-login": "false",
                "has-guest-account": "false",
            })
            reader = daemon.expect(protocol.GREETER_MESSAGE_AUTHENTICATE, timeout=6)
            sequence = reader.int()
            self.assertEqual(reader.string(), "alice")
            daemon.send_end(sequence, "alice", protocol.PAM_SUCCESS)
            reader = daemon.expect(protocol.GREETER_MESSAGE_START_SESSION)
            self.assertEqual(reader.string(), "gnome")
            daemon.send_session_result(0)
            self.assertEqual(daemon.wait_exit(), 0)
        finally:
            daemon.proc.kill()

    def test_smoke_mode(self):
        daemon = MockDaemon(display=DISPLAY, cwd=PROJECT_ROOT, smoke=True)
        daemon.start()
        try:
            time.sleep(2)
            xdotool("mousemove", "640", "400")
            xdotool("key", "--clearmodifiers", "Tab")
            xdotool("key", "--clearmodifiers", "Down")
            self.assertFalse(daemon.proc.poll())
            daemon.proc.terminate()
            self.assertEqual(daemon.proc.wait(timeout=5), 0)
        finally:
            daemon.proc.kill()


if __name__ == "__main__":
    unittest.main()