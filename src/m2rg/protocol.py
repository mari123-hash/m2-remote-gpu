"""Network byte order. CRC covers the header prefix and payload."""
from __future__ import annotations

from dataclasses import dataclass
from enum import IntEnum
from struct import Struct
from typing import Callable
from zlib import crc32

MAGIC = b"M2RG"
VERSION = 1
MAX_PAYLOAD = 1 << 20
TRIANGLE = 1
TEXTURE = 2
INDEXED_DRAW = 4
FENCE = 8
TEXTURED_PIPELINE = 16
UNIFORM_BUFFER = 32
VK_COMMANDS = 64
PREFIX = Struct("!4sBBQI")
CRC = Struct("!I")
CAPS = Struct("!BIQ")
COUNTER = Struct("!Q")
CHUNK = Struct("!QQ")  # upload id and byte offset


class ProtocolError(ValueError):
    """Fatal session error."""


class BadMagic(ProtocolError): ...
class VersionMismatch(ProtocolError): ...
class UnknownType(ProtocolError): ...
class PayloadTooLarge(ProtocolError): ...
class ChecksumError(ProtocolError): ...
class TruncatedFrame(ProtocolError): ...
class NegotiationError(ProtocolError): ...


class Type(IntEnum):
    HELLO = 1
    HELLO_ACK = 2
    PING = 3
    PONG = 4
    COMMAND_BATCH = 5
    BUFFER_UPLOAD = 6
    TEXTURE_UPLOAD = 7
    PRESENT = 8
    SHUTDOWN = 9
    ERROR = 10
    FENCE_SIGNALED = 11
    VK_SUBMIT = 12


@dataclass(frozen=True)
class Capabilities:
    version: int = VERSION
    max_payload: int = MAX_PAYLOAD
    features: int = (TRIANGLE | TEXTURE | INDEXED_DRAW | FENCE
                     | TEXTURED_PIPELINE | UNIFORM_BUFFER | VK_COMMANDS)

    def encode(self) -> bytes:
        return CAPS.pack(self.version, self.max_payload, self.features)

    @classmethod
    def decode(cls, data: bytes) -> "Capabilities":
        if len(data) != CAPS.size:
            raise NegotiationError("invalid capability length")
        return cls(*CAPS.unpack(data))

    def negotiate(self, peer: "Capabilities") -> "Capabilities":
        limit = min(self.max_payload, peer.max_payload, MAX_PAYLOAD)
        common = self.features & peer.features
        if self.version != VERSION or peer.version != VERSION:
            raise NegotiationError("unsupported protocol version")
        if limit < 256 or not (common & TRIANGLE):
            raise NegotiationError("need triangle support and >=256 bytes")
        return Capabilities(VERSION, limit, common)


@dataclass(frozen=True)
class Message:
    kind: Type
    sequence: int
    payload: bytes = b""

    def encode(self) -> bytes:
        if len(self.payload) > MAX_PAYLOAD:
            raise PayloadTooLarge(len(self.payload))
        prefix = PREFIX.pack(MAGIC, VERSION, self.kind, self.sequence, len(self.payload))
        return prefix + CRC.pack(crc32(self.payload, crc32(prefix))) + self.payload


def read_message(read: Callable[[int], bytes]) -> Message:
    """Read one frame from a recv-like callable. EOFError means clean boundary."""
    def exact(size: int, boundary: bool = False) -> bytes:
        buf = bytearray()
        while len(buf) < size:
            part = read(size - len(buf))
            if not part:
                if boundary and not buf:
                    raise EOFError
                raise TruncatedFrame("EOF inside frame")
            buf.extend(part)
        return bytes(buf)

    prefix = exact(PREFIX.size, True)
    magic, version, code, seq, size = PREFIX.unpack(prefix)
    if magic != MAGIC:
        raise BadMagic(magic)
    if version != VERSION:
        raise VersionMismatch(version)
    if size > MAX_PAYLOAD:
        raise PayloadTooLarge(size)
    try:
        kind = Type(code)
    except ValueError as exc:
        raise UnknownType(code) from exc
    expected, = CRC.unpack(exact(CRC.size))
    payload = exact(size)
    if crc32(payload, crc32(prefix)) != expected:
        raise ChecksumError(seq)
    return Message(kind, seq, payload)
