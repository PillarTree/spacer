import errno
import os
import select
import socket
import struct

from . import protocol


class LightDMError(Exception):
    pass


class LightDMClient:
    def __init__(self):
        self.hints = {}
        self.api_version = 0
        self.server_version = ""
        self.connected = False
        self.closed = False
        self.sequence_number = 0
        self._in_fd = None
        self._out_fd = None
        self._buffer = b""
        self._open_transport()

    def _open_transport(self):
        to_server_fd = os.environ.get("LIGHTDM_TO_SERVER_FD")
        from_server_fd = os.environ.get("LIGHTDM_FROM_SERVER_FD")
        pipe_path = os.environ.get("LIGHTDM_GREETER_PIPE")
        if to_server_fd and from_server_fd:
            self._out_fd = int(to_server_fd)
            self._in_fd = int(from_server_fd)
            os.set_blocking(self._out_fd, False)
            os.set_blocking(self._in_fd, False)
            return
        if pipe_path:
            sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            sock.connect(pipe_path)
            sock.setblocking(False)
            self._in_fd = sock.fileno()
            self._out_fd = sock.fileno()
            self._socket = sock
            return
        raise LightDMError(
            "no LightDM transport available "
            "(LIGHTDM_TO_SERVER_FD/LIGHTDM_FROM_SERVER_FD/LIGHTDM_GREETER_PIPE not set)"
        )

    def fileno(self):
        return self._in_fd

    def hint(self, name, default=None):
        value = self.hints.get(name)
        if value is None:
            return default
        return value

    def hint_bool(self, name, default=False):
        value = self.hints.get(name)
        if value is None:
            return default
        return value == "true" or value == "1"

    def hint_int(self, name, default=0):
        value = self.hints.get(name)
        if value is None:
            return default
        try:
            return int(value)
        except ValueError:
            return default

    def send(self, frame):
        data = frame
        while data:
            try:
                written = os.write(self._out_fd, data)
            except OSError as exc:
                if exc.errno == errno.EAGAIN:
                    select.select([], [self._out_fd], [])
                    continue
                if exc.errno == errno.EPIPE:
                    self.closed = True
                    return
                raise
            data = data[written:]

    def connect(self, version=None, resettable=False, api_version=None):
        if api_version is None:
            api_version = protocol.API_VERSION
        if version is None:
            version = protocol.PROTOCOL_VERSION
        self.send(protocol.pack_connect(version, resettable, api_version))

    def authenticate(self, username=None):
        self.sequence_number += 1
        self.send(protocol.pack_authenticate(self.sequence_number, username or ""))
        return self.sequence_number

    def authenticate_as_guest(self):
        self.sequence_number += 1
        self.send(protocol.pack_authenticate_as_guest(self.sequence_number))
        return self.sequence_number

    def authenticate_remote(self, session_name, username=None):
        self.sequence_number += 1
        self.send(protocol.pack_authenticate_remote(self.sequence_number, session_name, username or ""))
        return self.sequence_number

    def authenticate_autologin(self):
        if self.hint_bool("autologin-guest"):
            return self.authenticate_as_guest()
        user = self.hint("autologin-user")
        if user:
            return self.authenticate(user)
        raise LightDMError("autologin not configured")

    def respond(self, secrets):
        self.send(protocol.pack_continue_authentication(secrets))

    def start_session(self, session_name=None):
        self.send(protocol.pack_start_session(session_name or ""))

    def cancel_authentication(self):
        self.send(protocol.pack_cancel_authentication())

    def set_language(self, language):
        self.send(protocol.pack_set_language(language))

    def pump(self):
        if self.closed:
            return False
        try:
            chunk = os.read(self._in_fd, 4096)
        except OSError as exc:
            if exc.errno == errno.EAGAIN:
                return True
            raise
        if not chunk:
            self.closed = True
            return False
        self._buffer += chunk
        while True:
            if len(self._buffer) < protocol.HEADER_SIZE:
                break
            message_id, payload_length = struct.unpack(
                ">II", self._buffer[:protocol.HEADER_SIZE])
            total = protocol.HEADER_SIZE + payload_length
            if len(self._buffer) < total:
                break
            frame = self._buffer[:total]
            self._buffer = self._buffer[total:]
            self._dispatch(message_id, frame)
            if self.closed:
                return False
        return not self.closed

    def _dispatch(self, message_id, frame):
        _, reader = protocol.parse_header(frame)
        if message_id == protocol.SERVER_MESSAGE_CONNECTED:
            version, hints = protocol.parse_connected(reader)
            self.api_version = 0
            self.server_version = version
            self.hints = hints
            self.connected = True
            self.on_connected()
        elif message_id == protocol.SERVER_MESSAGE_CONNECTED_V2:
            api_version, version, hints = protocol.parse_connected_v2(reader)
            self.api_version = api_version
            self.server_version = version
            self.hints = hints
            self.connected = True
            self.on_connected()
        elif message_id == protocol.SERVER_MESSAGE_PROMPT_AUTHENTICATION:
            sequence_number, username, messages = protocol.parse_prompt_authentication(reader)
            if sequence_number == self.sequence_number:
                self.on_prompt(username, messages)
        elif message_id == protocol.SERVER_MESSAGE_END_AUTHENTICATION:
            sequence_number, username, result = protocol.parse_end_authentication(reader)
            if sequence_number == self.sequence_number:
                self.on_end_authentication(username, result)
        elif message_id == protocol.SERVER_MESSAGE_SESSION_RESULT:
            self.on_session_result(protocol.parse_session_result(reader))
        elif message_id == protocol.SERVER_MESSAGE_SHARED_DIR_RESULT:
            self.on_shared_dir_result(protocol.parse_shared_dir_result(reader))
        elif message_id == protocol.SERVER_MESSAGE_IDLE:
            self.on_idle()
        elif message_id == protocol.SERVER_MESSAGE_RESET:
            self.hints = protocol.parse_reset(reader)
            self.on_reset()
        else:
            raise LightDMError("unknown server message %d" % message_id)

    def on_connected(self):
        pass

    def on_prompt(self, username, messages):
        pass

    def on_end_authentication(self, username, result):
        pass

    def on_session_result(self, result):
        pass

    def on_shared_dir_result(self, directory):
        pass

    def on_idle(self):
        pass

    def on_reset(self):
        pass