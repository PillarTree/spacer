import unittest

from spacer import protocol
from spacer.protocol import (
    GREETER_MESSAGE_AUTHENTICATE,
    GREETER_MESSAGE_AUTHENTICATE_AS_GUEST,
    GREETER_MESSAGE_AUTHENTICATE_REMOTE,
    GREETER_MESSAGE_CANCEL_AUTHENTICATION,
    GREETER_MESSAGE_CONNECT,
    GREETER_MESSAGE_CONTINUE_AUTHENTICATION,
    GREETER_MESSAGE_START_SESSION,
    SERVER_MESSAGE_CONNECTED,
    SERVER_MESSAGE_CONNECTED_V2,
    SERVER_MESSAGE_END_AUTHENTICATION,
    SERVER_MESSAGE_IDLE,
    SERVER_MESSAGE_PROMPT_AUTHENTICATION,
    SERVER_MESSAGE_RESET,
    SERVER_MESSAGE_SESSION_RESULT,
    Reader,
    parse_connected,
    parse_connected_v2,
    parse_end_authentication,
    parse_header,
    parse_prompt_authentication,
    parse_reset,
    parse_session_result,
)


class HeaderTests(unittest.TestCase):
    def test_header_roundtrip(self):
        frame = protocol.pack_message(7, b"xyz")
        message_id, reader = parse_header(frame)
        self.assertEqual(message_id, 7)
        self.assertEqual(reader.raw(3), b"xyz")

    def test_truncated_header(self):
        with self.assertRaises(protocol.ProtocolError):
            parse_header(b"\x00\x00")

    def test_length_mismatch(self):
        frame = protocol.pack_message(1, b"abc") + b"extra"
        with self.assertRaises(protocol.ProtocolError):
            parse_header(frame)


class ConnectTests(unittest.TestCase):
    def test_pack_connect(self):
        frame = protocol.pack_connect("1.2.3", True, 1)
        message_id, reader = parse_header(frame)
        self.assertEqual(message_id, GREETER_MESSAGE_CONNECT)
        self.assertEqual(reader.string(), "1.2.3")
        self.assertEqual(reader.int(), 1)
        self.assertEqual(reader.int(), 1)
        self.assertTrue(reader.eof())

    def test_pack_connect_defaults(self):
        frame = protocol.pack_connect("x", False, 0)
        _, reader = parse_header(frame)
        self.assertEqual(reader.string(), "x")
        self.assertEqual(reader.int(), 0)
        self.assertEqual(reader.int(), 0)


class AuthenticateTests(unittest.TestCase):
    def test_pack_authenticate(self):
        frame = protocol.pack_authenticate(5, "alice")
        message_id, reader = parse_header(frame)
        self.assertEqual(message_id, GREETER_MESSAGE_AUTHENTICATE)
        self.assertEqual(reader.int(), 5)
        self.assertEqual(reader.string(), "alice")

    def test_pack_authenticate_empty_username(self):
        frame = protocol.pack_authenticate(1, "")
        _, reader = parse_header(frame)
        self.assertEqual(reader.int(), 1)
        self.assertEqual(reader.string(), "")

    def test_pack_guest(self):
        frame = protocol.pack_authenticate_as_guest(9)
        message_id, reader = parse_header(frame)
        self.assertEqual(message_id, GREETER_MESSAGE_AUTHENTICATE_AS_GUEST)
        self.assertEqual(reader.int(), 9)

    def test_pack_remote(self):
        frame = protocol.pack_authenticate_remote(3, "vnc", "bob")
        _, reader = parse_header(frame)
        self.assertEqual(reader.int(), 3)
        self.assertEqual(reader.string(), "vnc")
        self.assertEqual(reader.string(), "bob")

    def test_pack_continue(self):
        frame = protocol.pack_continue_authentication(["s3cret", ""])
        message_id, reader = parse_header(frame)
        self.assertEqual(message_id, GREETER_MESSAGE_CONTINUE_AUTHENTICATION)
        self.assertEqual(reader.int(), 2)
        self.assertEqual(reader.string(), "s3cret")
        self.assertEqual(reader.string(), "")

    def test_pack_start_session(self):
        frame = protocol.pack_start_session("gnome")
        message_id, reader = parse_header(frame)
        self.assertEqual(message_id, GREETER_MESSAGE_START_SESSION)
        self.assertEqual(reader.string(), "gnome")

    def test_pack_start_default_session(self):
        frame = protocol.pack_start_session("")
        _, reader = parse_header(frame)
        self.assertEqual(reader.string(), "")

    def test_pack_cancel(self):
        frame = protocol.pack_cancel_authentication()
        message_id, reader = parse_header(frame)
        self.assertEqual(message_id, GREETER_MESSAGE_CANCEL_AUTHENTICATION)
        self.assertTrue(reader.eof())


class ServerMessageTests(unittest.TestCase):
    def test_connected_v1(self):
        payload = protocol.pack_string("1.30.0") + \
            protocol.pack_string("hide-users") + protocol.pack_string("true") + \
            protocol.pack_string("default-session") + protocol.pack_string("xfce")
        frame = protocol.pack_message(SERVER_MESSAGE_CONNECTED, payload)
        message_id, reader = parse_header(frame)
        self.assertEqual(message_id, SERVER_MESSAGE_CONNECTED)
        version, hints = parse_connected(reader)
        self.assertEqual(version, "1.30.0")
        self.assertEqual(hints, {"hide-users": "true", "default-session": "xfce"})

    def test_connected_v2(self):
        payload = protocol.pack_int(1) + protocol.pack_string("1.32.0") + protocol.pack_int(2) + \
            protocol.pack_string("has-guest-account") + protocol.pack_string("true") + \
            protocol.pack_string("show-manual-login") + protocol.pack_string("false")
        frame = protocol.pack_message(SERVER_MESSAGE_CONNECTED_V2, payload)
        message_id, reader = parse_header(frame)
        self.assertEqual(message_id, SERVER_MESSAGE_CONNECTED_V2)
        api_version, version, hints = parse_connected_v2(reader)
        self.assertEqual(api_version, 1)
        self.assertEqual(version, "1.32.0")
        self.assertEqual(hints, {"has-guest-account": "true", "show-manual-login": "false"})

    def test_prompt_authentication(self):
        payload = protocol.pack_int(7) + protocol.pack_string("alice") + protocol.pack_int(3) + \
            protocol.pack_int(protocol.PAM_TEXT_INFO) + protocol.pack_string("Hello alice") + \
            protocol.pack_int(protocol.PAM_PROMPT_ECHO_OFF) + protocol.pack_string("Password:") + \
            protocol.pack_int(protocol.PAM_ERROR_MSG) + protocol.pack_string("nope")
        frame = protocol.pack_message(SERVER_MESSAGE_PROMPT_AUTHENTICATION, payload)
        message_id, reader = parse_header(frame)
        self.assertEqual(message_id, SERVER_MESSAGE_PROMPT_AUTHENTICATION)
        sequence, username, messages = parse_prompt_authentication(reader)
        self.assertEqual(sequence, 7)
        self.assertEqual(username, "alice")
        self.assertEqual(messages, [
            (protocol.PAM_TEXT_INFO, "Hello alice"),
            (protocol.PAM_PROMPT_ECHO_OFF, "Password:"),
            (protocol.PAM_ERROR_MSG, "nope"),
        ])

    def test_end_authentication(self):
        payload = protocol.pack_int(2) + protocol.pack_string("alice") + protocol.pack_int(0)
        frame = protocol.pack_message(SERVER_MESSAGE_END_AUTHENTICATION, payload)
        _, reader = parse_header(frame)
        sequence, username, result = parse_end_authentication(reader)
        self.assertEqual((sequence, username, result), (2, "alice", 0))

    def test_session_result(self):
        frame = protocol.pack_message(SERVER_MESSAGE_SESSION_RESULT, protocol.pack_int(1))
        _, reader = parse_header(frame)
        self.assertEqual(parse_session_result(reader), 1)

    def test_idle(self):
        frame = protocol.pack_message(SERVER_MESSAGE_IDLE)
        message_id, reader = parse_header(frame)
        self.assertEqual(message_id, SERVER_MESSAGE_IDLE)
        self.assertTrue(reader.eof())

    def test_reset(self):
        payload = protocol.pack_string("select-user") + protocol.pack_string("bob") + \
            protocol.pack_string("lock-screen") + protocol.pack_string("true")
        frame = protocol.pack_message(SERVER_MESSAGE_RESET, payload)
        _, reader = parse_header(frame)
        self.assertEqual(parse_reset(reader), {"select-user": "bob", "lock-screen": "true"})

    def test_unicode_strings(self):
        frame = protocol.pack_authenticate(1, "josé-𒀱")
        _, reader = parse_header(frame)
        self.assertEqual(reader.int(), 1)
        self.assertEqual(reader.string(), "josé-𒀱")


class ReaderTests(unittest.TestCase):
    def test_truncated_string(self):
        payload = protocol.pack_int(10) + b"short"
        reader = Reader(payload)
        self.assertEqual(reader.int(), 10)
        with self.assertRaises(protocol.ProtocolError):
            reader.string()

    def test_truncated_int(self):
        reader = Reader(b"\x00\x01")
        with self.assertRaises(protocol.ProtocolError):
            reader.int()


if __name__ == "__main__":
    unittest.main()