import os
import select
import socket
import struct
import subprocess
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

from spacer import protocol


class MockDaemon:
    def __init__(self, display=":98", cwd=None, extra_env=None, smoke=False):
        self.display = display
        self.cwd = cwd
        self.extra_env = extra_env or {}
        self.smoke = smoke
        self.proc = None
        self._to_server = None
        self._from_server = None
        self._buffer = b""

    def start(self):
        to_greeter, from_greeter = socket.socketpair()
        to_daemon, from_daemon = socket.socketpair()
        env = dict(os.environ)
        env["DISPLAY"] = self.display
        env["LIGHTDM_TO_SERVER_FD"] = str(to_greeter.fileno())
        env["LIGHTDM_FROM_SERVER_FD"] = str(from_daemon.fileno())
        env["PYTHONPATH"] = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        env.update(self.extra_env)
        cmd = [sys.executable, "-m", "spacer"]
        if self.smoke:
            cmd.append("--smoke")
        self.proc = subprocess.Popen(
            cmd, env=env, cwd=self.cwd,
            pass_fds=(to_greeter.fileno(), from_daemon.fileno()),
            stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        to_greeter.close()
        from_daemon.close()
        self._to_server = from_greeter
        self._from_server = to_daemon
        if not self.smoke:
            reader = self.expect(protocol.GREETER_MESSAGE_CONNECT, timeout=10)
            self._greeter_version = reader.string()
            self._resettable = reader.int()
            self._api_version = reader.int()

    def send(self, message_id, payload=b""):
        self._from_server.sendall(protocol.pack_message(message_id, payload))

    def send_connected(self, hints=None, version="1.32.0", api_version=1):
        hints = hints or {}
        payload = protocol.pack_int(api_version) + protocol.pack_string(version) + \
            protocol.pack_int(len(hints))
        for name, value in hints.items():
            payload += protocol.pack_string(name) + protocol.pack_string(value)
        self.send(protocol.SERVER_MESSAGE_CONNECTED_V2, payload)

    def send_prompt(self, sequence_number, username, messages):
        payload = protocol.pack_int(sequence_number) + protocol.pack_string(username) + \
            protocol.pack_int(len(messages))
        for style, text in messages:
            payload += protocol.pack_int(style) + protocol.pack_string(text)
        self.send(protocol.SERVER_MESSAGE_PROMPT_AUTHENTICATION, payload)

    def send_end(self, sequence_number, username, result):
        payload = protocol.pack_int(sequence_number) + protocol.pack_string(username) + \
            protocol.pack_int(result)
        self.send(protocol.SERVER_MESSAGE_END_AUTHENTICATION, payload)

    def send_session_result(self, result):
        self.send(protocol.SERVER_MESSAGE_SESSION_RESULT, protocol.pack_int(result))

    def read_frame(self, timeout=5.0):
        deadline = time.monotonic() + timeout
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError("no message from greeter within %ss" % timeout)
            if len(self._buffer) >= protocol.HEADER_SIZE:
                message_id, payload_length = struct.unpack(
                    ">II", self._buffer[:protocol.HEADER_SIZE])
                if len(self._buffer) >= protocol.HEADER_SIZE + payload_length:
                    total = protocol.HEADER_SIZE + payload_length
                    frame = self._buffer[:total]
                    self._buffer = self._buffer[total:]
                    return protocol.parse_header(frame)
            readable, _, _ = select.select([self._to_server], [], [], remaining)
            if not readable:
                continue
            chunk = self._to_server.recv(4096)
            if not chunk:
                raise EOFError("greeter closed the pipe")
            self._buffer += chunk

    def expect(self, message_id, timeout=5.0):
        received, reader = self.read_frame(timeout)
        if received != message_id:
            raise AssertionError(
                "expected message %d but received %d" % (message_id, received))
        return reader

    def wait_exit(self, timeout=10.0):
        try:
            return self.proc.wait(timeout)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            raise TimeoutError("greeter did not exit")


def main():
    import argparse
    parser = argparse.ArgumentParser(description="Spacer mock LightDM daemon for manual testing")
    parser.add_argument("--display", default=":98")
    args = parser.parse_args()
    daemon = MockDaemon(display=args.display)
    daemon.start()
    print("greeter pid", daemon.proc.pid)
    try:
        daemon.send_connected({
            "show-manual-login": "true",
            "show-remote-login": "false",
            "has-guest-account": "false",
            "hide-users": "false",
        })
        while True:
            message_id, reader = daemon.read_frame()
            print("got message %d" % message_id, file=sys.stderr)
            if message_id == protocol.GREETER_MESSAGE_AUTHENTICATE:
                sequence = reader.int()
                username = reader.string()
                print("authenticate %r seq %d" % (username, sequence), file=sys.stderr)
                daemon.send_prompt(sequence, username, [
                    (protocol.PAM_PROMPT_ECHO_OFF, "Password:")])
            elif message_id == protocol.GREETER_MESSAGE_CONTINUE_AUTHENTICATION:
                count = reader.int()
                secrets = [reader.string() for _ in range(count)]
                print("respond %r" % secrets, file=sys.stderr)
                daemon.send_end(1, "user", protocol.PAM_SUCCESS)
            elif message_id == protocol.GREETER_MESSAGE_START_SESSION:
                session = reader.string()
                print("start session %r" % session, file=sys.stderr)
                daemon.send_session_result(0)
                break
            elif message_id == protocol.GREETER_MESSAGE_CANCEL_AUTHENTICATION:
                print("cancel authentication", file=sys.stderr)
    except Exception as exc:
        print("mock daemon error: %r" % exc, file=sys.stderr)
    finally:
        daemon.proc.kill()


if __name__ == "__main__":
    main()