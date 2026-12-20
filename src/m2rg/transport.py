"""Blocking transports with one reader and one writer per endpoint."""
from __future__ import annotations

from abc import ABC, abstractmethod
from io import BytesIO
from queue import Queue
import socket

from .protocol import Message, read_message


class Transport(ABC):
    @abstractmethod
    def send_message(self, message: Message) -> None: ...

    @abstractmethod
    def recv_message(self) -> Message: ...

    @abstractmethod
    def close(self) -> None: ...


class MemoryTransport(Transport):
    def __init__(self) -> None:
        self._in: Queue[bytes] = Queue()
        self._peer: MemoryTransport
        self._closed = False

    @classmethod
    def pair(cls) -> tuple["MemoryTransport", "MemoryTransport"]:
        a, b = cls(), cls()
        a._peer, b._peer = b, a
        return a, b

    def send_message(self, message: Message) -> None:
        if self._closed or self._peer._closed:
            raise BrokenPipeError
        self._peer._in.put(message.encode())

    def recv_message(self) -> Message:
        if self._closed or (self._peer._closed and self._in.empty()):
            raise EOFError
        return read_message(BytesIO(self._in.get()).read)

    def close(self) -> None:
        if not self._closed:
            self._closed = True
            self._peer._in.put(b"")
            self._in.put(b"")


class TcpTransport(Transport):
    """Works over any IP interface, including a future NCM link."""
    def __init__(self, sock: socket.socket, nodelay: bool = True):
        self.sock = sock
        sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, int(nodelay))
        # TCP_QUICKACK (Linux; absent on macOS/Windows Python builds):
        # delayed ACK interacting with small request/response traffic
        # is a classic ~10-40ms stall. Best-effort only.
        quickack = getattr(socket, "TCP_QUICKACK", None)
        if quickack is not None:
            try:
                sock.setsockopt(socket.IPPROTO_TCP, quickack, 1)
            except OSError:
                pass

    def send_message(self, message: Message) -> None:
        self.sock.sendall(message.encode())

    def recv_message(self) -> Message:
        return read_message(self.sock.recv)

    def close(self) -> None:
        try:
            self.sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        self.sock.close()
