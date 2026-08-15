import struct

HEADER_SIZE = 8
MAX_MESSAGE_LENGTH = 1024

GREETER_MESSAGE_CONNECT = 0
GREETER_MESSAGE_AUTHENTICATE = 1
GREETER_MESSAGE_AUTHENTICATE_AS_GUEST = 2
GREETER_MESSAGE_CONTINUE_AUTHENTICATION = 3
GREETER_MESSAGE_START_SESSION = 4
GREETER_MESSAGE_CANCEL_AUTHENTICATION = 5
GREETER_MESSAGE_SET_LANGUAGE = 6
GREETER_MESSAGE_AUTHENTICATE_REMOTE = 7
GREETER_MESSAGE_ENSURE_SHARED_DIR = 8

SERVER_MESSAGE_CONNECTED = 0
SERVER_MESSAGE_PROMPT_AUTHENTICATION = 1
SERVER_MESSAGE_END_AUTHENTICATION = 2
SERVER_MESSAGE_SESSION_RESULT = 3
SERVER_MESSAGE_SHARED_DIR_RESULT = 4
SERVER_MESSAGE_IDLE = 5
SERVER_MESSAGE_RESET = 6
SERVER_MESSAGE_CONNECTED_V2 = 7

API_VERSION = 1
PROTOCOL_VERSION = "1.32.0"

PAM_SUCCESS = 0

PAM_PROMPT_ECHO_OFF = 1
PAM_PROMPT_ECHO_ON = 2
PAM_ERROR_MSG = 3
PAM_TEXT_INFO = 4

PAM_RESULTS = {
    0: "Authentication succeeded",
    1: "PAM error while opening module",
    2: "Symbol error in PAM module",
    3: "Error in service module",
    4: "System error",
    5: "Memory buffer error",
    6: "Permission denied",
    7: "Authentication failure",
    8: "Insufficient credentials",
    9: "Authentication information unavailable",
    10: "User unknown",
    11: "Too many authentication attempts",
    12: "New authentication token required",
    13: "User account has expired",
    14: "PAM session error",
    15: "Credentials unavailable",
    16: "Credentials expired",
    17: "Credentials error",
    18: "No module data",
    19: "Conversation error",
    20: "Authentication token manipulation error",
    21: "Authentication token recovery error",
    22: "Authentication token lock busy",
    23: "Authentication token aging disabled",
    24: "No account for user",
    25: "PAM ignored this module",
    26: "Fatal error in PAM",
    27: "Authentication token expired",
    28: "PAM module unknown",
    29: "Bad item passed to PAM",
    30: "Conversation retry required",
    33: "PAM incomplete",
}

PROTOCOL_ERROR = "protocol-error"


def pack_string(value):
    if value is None:
        value = ""
    if isinstance(value, str):
        value = value.encode("utf-8")
    return struct.pack(">I", len(value)) + value


def pack_int(value):
    return struct.pack(">I", value)


def pack_message(message_id, payload=b""):
    return struct.pack(">II", message_id, len(payload)) + payload


def pack_connect(version, resettable, api_version):
    payload = pack_string(version) + pack_int(1 if resettable else 0) + pack_int(api_version)
    return pack_message(GREETER_MESSAGE_CONNECT, payload)


def pack_authenticate(sequence_number, username):
    payload = pack_int(sequence_number) + pack_string(username)
    return pack_message(GREETER_MESSAGE_AUTHENTICATE, payload)


def pack_authenticate_as_guest(sequence_number):
    return pack_message(GREETER_MESSAGE_AUTHENTICATE_AS_GUEST, pack_int(sequence_number))


def pack_authenticate_remote(sequence_number, session_name, username):
    payload = pack_int(sequence_number) + pack_string(session_name) + pack_string(username)
    return pack_message(GREETER_MESSAGE_AUTHENTICATE_REMOTE, payload)


def pack_continue_authentication(secrets):
    payload = pack_int(len(secrets))
    for secret in secrets:
        payload += pack_string(secret)
    return pack_message(GREETER_MESSAGE_CONTINUE_AUTHENTICATION, payload)


def pack_start_session(session_name):
    return pack_message(GREETER_MESSAGE_START_SESSION, pack_string(session_name))


def pack_cancel_authentication():
    return pack_message(GREETER_MESSAGE_CANCEL_AUTHENTICATION)


def pack_set_language(language):
    return pack_message(GREETER_MESSAGE_SET_LANGUAGE, pack_string(language))


class ProtocolError(Exception):
    pass


class Reader:
    def __init__(self, data):
        self.data = data
        self.offset = 0

    def eof(self):
        return self.offset >= len(self.data)

    def remaining(self):
        return len(self.data) - self.offset

    def int(self):
        if self.remaining() < 4:
            raise ProtocolError("truncated integer")
        value = struct.unpack_from(">I", self.data, self.offset)[0]
        self.offset += 4
        return value

    def string(self):
        length = self.int()
        if self.remaining() < length:
            raise ProtocolError("truncated string")
        value = self.data[self.offset:self.offset + length]
        self.offset += length
        return value.decode("utf-8", errors="replace")

    def raw(self, length):
        if self.remaining() < length:
            raise ProtocolError("truncated data")
        value = self.data[self.offset:self.offset + length]
        self.offset += length
        return value


def parse_header(frame):
    if len(frame) < HEADER_SIZE:
        raise ProtocolError("frame shorter than header")
    message_id, payload_length = struct.unpack_from(">II", frame, 0)
    if len(frame) != HEADER_SIZE + payload_length:
        raise ProtocolError("frame length mismatch")
    return message_id, Reader(frame[HEADER_SIZE:])


def parse_connected(reader):
    version = reader.string()
    hints = {}
    while not reader.eof():
        name = reader.string()
        value = reader.string()
        hints[name] = value
    return version, hints


def parse_connected_v2(reader):
    api_version = reader.int()
    version = reader.string()
    count = reader.int()
    hints = {}
    for _ in range(count):
        name = reader.string()
        value = reader.string()
        hints[name] = value
    return api_version, version, hints


def parse_prompt_authentication(reader):
    sequence_number = reader.int()
    username = reader.string()
    count = reader.int()
    messages = []
    for _ in range(count):
        style = reader.int()
        text = reader.string()
        messages.append((style, text))
    return sequence_number, username, messages


def parse_end_authentication(reader):
    sequence_number = reader.int()
    username = reader.string()
    result = reader.int()
    return sequence_number, username, result


def parse_session_result(reader):
    return reader.int()


def parse_shared_dir_result(reader):
    return reader.string()


def parse_reset(reader):
    hints = {}
    while not reader.eof():
        name = reader.string()
        value = reader.string()
        hints[name] = value
    return hints