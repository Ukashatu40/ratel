"""Restricted SMPP 3.4 codec for the local OsmoMSC 555 bind, no general SMS submission."""

import re
import struct
from dataclasses import dataclass

BIND, SUBMIT, DELIVER, UNBIND, PING, ALERT = 9, 4, 5, 6, 21, 258
RESPONSE = 0x80000000
HEADER = struct.Struct("!IIII")
# TON subscriber, NPI E.212. Supplied by OsmoMSC from the registered VLR subscriber.
E212 = b"\x04\x06"
SHORT = b"\x00\x01"
USER_REFERENCE = 0x0204
MAX_PACKET = 2048
GSM = (
    "@£$¥èéùìòÇ\nØø\rÅåΔ_ΦΓΛΩΠΨΣΘΞ\x1bÆæßÉ"
    " !\"#¤%&'()*+,-./0123456789:;<=>?"
    "¡ABCDEFGHIJKLMNOPQRSTUVWXYZÄÖÑÜ§"
    "¿abcdefghijklmnopqrstuvwxyzäöñüà"
)
EXT = {"^": 20, "{": 40, "}": 41, "\\": 47, "[": 60, "~": 61, "]": 62, "|": 64, "€": 101}


@dataclass(frozen=True, repr=False)
class Incoming:
    imsi: str
    reference: int
    text: str


def encode(text: str) -> bytes:
    """Unpacked GSM 03.38 septets. Never truncate a price or confirmation."""
    result = bytearray()
    for c in text.replace("₦", "N"):
        if c in EXT:
            result.extend((27, EXT[c]))
        elif c in GSM and c != "\x1b":
            result.append(GSM.index(c))
        else:
            result.append(GSM.index("?"))
    if not 1 <= len(result) <= 160:
        raise ValueError("outgoing SMS length")
    return bytes(result)


def decode(data: bytes, coding: int) -> str:
    if coding in (0, 1) and 1 <= len(data) <= 160 and all(i < 128 for i in data):
        text = "".join(GSM[i] for i in data)
    elif coding == 8 and 2 <= len(data) <= 140:
        text = data.decode("utf-16-be")
    else:
        raise ValueError("unsupported text")
    if not re.fullmatch(r"[\x20-\x7e\r\n]+", text):
        raise ValueError("unsupported command alphabet")
    return text


def packet(cmd: int, seq: int, body: bytes = b"", status: int = 0) -> bytes:
    return HEADER.pack(16 + len(body), cmd, status, seq) + body


async def read_packet(reader):
    size, cmd, status, seq = HEADER.unpack(await reader.readexactly(16))
    if not 16 <= size <= MAX_PACKET:
        raise ValueError("bad PDU size")
    return cmd, status, seq, await reader.readexactly(size - 16)


def bind(system: str, password: str) -> bytes:
    if not re.fullmatch(r"[!-~]{1,15}", system) or not re.fullmatch(r"[!-~]{1,8}", password):
        raise ValueError("invalid bind configuration")
    return system.encode() + b"\0" + password.encode() + b"\0\0\x34\0\0\0"


def parse(body: bytes) -> Incoming:
    """Only mobile-originated, single-part, normal texts to exactly 555."""
    service, tail = body.split(b"\0", 1)
    if service not in (b"CMT", b"") or not tail.startswith(E212):
        raise ValueError("wrong source type")
    sender, tail = tail[2:].split(b"\0", 1)
    if not re.fullmatch(rb"[0-9]{15}", sender) or tail[:2] not in (
        SHORT,
        b"\x00\x00",
        b"\x01\x01",
        b"\x02\x01",
    ):
        raise ValueError("address type")
    target, tail = tail[2:].split(b"\0", 1)
    if target != b"555" or len(tail) < 10:
        raise ValueError("wrong destination")
    flags, pid, _, schedule, validity, _, replace, coding, default, length = tail[:10]
    if flags not in (0, 1) or pid or schedule or validity or replace or default:
        raise ValueError("not a plain handset message")
    payload, extra = tail[10 : 10 + length], tail[10 + length :]
    if len(payload) != length or len(extra) != 6:
        raise ValueError("expected only a message reference")
    tag, size, ref = struct.unpack("!HHH", extra)
    if (tag, size) != (USER_REFERENCE, 2) or ref > 255:
        raise ValueError("invalid message reference")
    return Incoming(sender.decode("ascii"), ref, decode(payload, coding))


def reply(imsi: str, text: str) -> bytes:
    """Transaction mode uses the attached VLR subscriber directly, even without MSISDN."""
    if not re.fullmatch(r"[0-9]{15}", imsi):
        raise ValueError("invalid subscriber")
    data = encode(text)
    return (
        b"CMT\0"
        + SHORT
        + b"555\0"
        + E212
        + imsi.encode()
        + b"\0"
        + bytes([2, 0, 0, 0, 0, 0, 0, 0, 0, len(data)])
        + data
    )
