"""Synchronous triangle client. Times include Python and transport overhead."""
from __future__ import annotations

import math
import socket
from struct import pack
from time import perf_counter_ns

from . import commands as c
from .protocol import (CHUNK, COUNTER, Capabilities, Message, NegotiationError,
                       PayloadTooLarge, ProtocolError, Type)
from .transport import TcpTransport, Transport

VERTICES = pack("<6f", 0, .5, -.5, -.5, .5, -.5)
SETUP = [c.CreateBuffer(1, len(VERTICES)), c.UploadBufferData(1, 1),
         c.CreateShaderModule(2, b"fake SPIR-V"), c.CreatePipeline(3, 2, 8)]
FRAME = [c.BeginRenderPass(0, 0, 0, 1), c.BindPipeline(3), c.BindVertexBuffer(1),
         c.Draw(3), c.EndRenderPass(), c.Present()]


class Client:
    def __init__(self, link: Transport, offer: Capabilities = Capabilities()):
        self.link = link
        self.sequence = self.frames = 0
        self.caps = Capabilities()
        try:
            reply = self._request(Type.HELLO, offer.encode(), Type.HELLO_ACK)
            selected = Capabilities.decode(reply)
            if offer.negotiate(selected) != selected:
                raise NegotiationError("invalid HELLO_ACK")
            self.caps = selected
        except Exception:
            link.close()
            raise

    @classmethod
    def connect(cls, host: str, port: int) -> "Client":
        return cls(TcpTransport(socket.create_connection((host, port))))

    def _send(self, kind: Type, data: bytes) -> None:
        if len(data) > self.caps.max_payload:
            raise PayloadTooLarge(len(data))
        self.sequence += 1
        self.link.send_message(Message(kind, self.sequence, data))

    def _request(self, kind: Type, data: bytes, expected: Type) -> bytes:
        self._send(kind, data)
        reply = self.link.recv_message()
        if reply.kind == Type.ERROR:
            error = NegotiationError if kind == Type.HELLO else ProtocolError
            raise error(reply.payload.decode(errors="replace"))
        if reply.sequence != self.sequence or reply.kind != expected:
            raise ProtocolError("unexpected response")
        return reply.payload

    def ping(self, size: int = 8) -> float:
        """Return microseconds. Payload size includes the timestamp."""
        if not COUNTER.size <= size <= self.caps.max_payload:
            raise ValueError("invalid ping size")
        padding = bytes(size - COUNTER.size)
        start = perf_counter_ns()
        data = COUNTER.pack(start) + padding
        if self._request(Type.PING, data, Type.PONG) != data:
            raise ProtocolError("bad echo")
        return (perf_counter_ns() - start) / 1000

    def upload(self, key: int, data: bytes) -> float:
        """MiB/s through receiver staging, including a final ping barrier."""
        return self._upload(Type.BUFFER_UPLOAD, key, data)

    def upload_texture(self, key: int, data: bytes) -> float:
        return self._upload(Type.TEXTURE_UPLOAD, key, data)

    def signal_fence(self, fence_id: int) -> None:
        batch = c.encode_batch([c.SignalFence(fence_id)])
        ack = self._request(Type.COMMAND_BATCH, batch, Type.FENCE_SIGNALED)
        if ack != COUNTER.pack(fence_id):
            raise ProtocolError("unexpected fence id")

    def _upload(self, kind: Type, key: int, data: bytes) -> float:
        step = self.caps.max_payload - CHUNK.size
        start = perf_counter_ns()
        for offset in range(0, len(data), step):
            chunk = CHUNK.pack(key, offset) + data[offset:offset + step]
            self._send(kind, chunk)
        self.ping()
        return len(data) * 1e9 / (1 << 20) / (perf_counter_ns() - start)

    def setup_triangle(self) -> None:
        self.upload(1, VERTICES)
        self._send(Type.COMMAND_BATCH, c.encode_batch(SETUP))
        self.ping()

    # -- Phase 3: textured quad + MVP constant buffer ------------------
    def setup_phase3(self, texture_size=64):
        """Upload a checker texture, SPIR-V shaders, MVP buffer and a
        textured quad; create the graphics pipeline. Handles:
        11 vertex, 12 index, 13 texture, 14/15 shaders, 16 pipeline,
        17 uniform buffer."""
        from .spirv_demo import fragment_spirv, vertex_spirv
        half = 0.8
        vertices = pack("<16f",
                        -half, half, 0, 0, half, half, 1, 0,
                        half, -half, 1, 1, -half, -half, 0, 1)
        indices = pack("<6H", 0, 1, 2, 0, 2, 3)
        tex = bytearray()
        cell = texture_size // 8
        for y in range(texture_size):
            for x in range(texture_size):
                on = (x // cell + y // cell) % 2 == 0
                tex += bytes((255, 64, 64, 255) if on
                             else (64, 64, 255, 255))
        self.upload(11, vertices)
        self.upload(12, indices)
        self.upload_texture(13, bytes(tex))
        self.upload(17, pack("<16f", 1, 0, 0, 0, 0, 1, 0, 0,
                             0, 0, 1, 0, 0, 0, 0, 1))
        batch = [
            c.CreateBuffer(11, len(vertices)), c.UploadBufferData(11, 11),
            c.CreateBuffer(12, len(indices)), c.UploadBufferData(12, 12),
            c.CreateTexture(13, texture_size, texture_size, 1, 1),
            c.UploadTextureData(13, 13),
            c.CreateBuffer(17, 64), c.UploadBufferData(17, 17),
            c.CreateShaderModule(14, vertex_spirv()),
            c.CreateShaderModule(15, fragment_spirv()),
            c.CreateGraphicsPipeline(
                16, 14, 15, 16,
                c.PIPELINE_TEXTURED | c.PIPELINE_UNIFORM_MVP),
        ]
        self._send(Type.COMMAND_BATCH, c.encode_batch(batch))
        self.ping()
        self._phase3_angle = 0.0

    def draw_phase3_one(self, angle=None) -> float:
        """One textured-quad frame; MVP rotates by `angle` radians
        (default: advance 0.1 rad/frame, the camera-move stand-in).
        Returns ack round-trip seconds."""
        if angle is None:
            self._phase3_angle = getattr(self, "_phase3_angle", 0.0) + 0.1
            angle = self._phase3_angle
        cos, sin = math.cos(angle), math.sin(angle)
        mvp = pack("<16f", cos, sin, 0, 0, -sin, cos, 0, 0,
                   0, 0, 1, 0, 0, 0, 0, 1)
        self.upload(17, mvp)
        batch = [c.UpdateBufferData(17, 17, 0),
                 c.BeginRenderPass(0, 0, 0, 1), c.BindPipeline(16),
                 c.BindVertexBuffer(11), c.BindIndexBuffer(12, 2),
                 c.BindTexture(13), c.BindUniformBuffer(17),
                 c.DrawIndexed(6, 0, 0), c.EndRenderPass(), c.Present()]
        return self._present(batch)

    def setup_depth(self) -> None:
        """Blue far quad on the left, red near quad on the right."""
        from .spirv_demo import vertex_spirv, fragment_spirv
        flags = c.PIPELINE_TEXTURED | c.PIPELINE_UNIFORM_MVP | c.PIPELINE_DEPTH
        batch = [c.CreateShaderModule(21, vertex_spirv(depth=True)),
                 c.CreateShaderModule(22, fragment_spirv()),
                 c.CreateGraphicsPipeline(23, 21, 22, 20, flags)]

        def buffer(handle, data):
            self.upload(handle, data)
            batch.extend([c.CreateBuffer(handle, len(data)),
                          c.UploadBufferData(handle, handle)])

        buffer(24, pack("<6H", 0, 1, 2, 0, 2, 3))
        for base, z, x, color in ((30, .75, -.25, (64, 64, 255, 255)),
                                  (40, .25, .25, (255, 64, 64, 255))):
            buffer(base, pack("<20f", -.5, .5, z, 0, 0, .5, .5, z, 1, 0,
                              .5, -.5, z, 1, 1, -.5, -.5, z, 0, 1))
            buffer(base + 1, pack("<16f", 1, 0, 0, 0, 0, 1, 0, 0,
                                  0, 0, 1, 0, x, 0, 0, 1))
            self.upload_texture(base + 2, bytes(color))
            batch.extend([c.CreateTexture(base + 2, 1, 1, 1, 1),
                          c.UploadTextureData(base + 2, base + 2)])
        self._send(Type.COMMAND_BATCH, c.encode_batch(batch))
        self.ping()

    def draw_depth_one(self, near_first=False) -> float:
        """Both orders should give a red center. Return ack seconds."""
        batch = [c.BeginRenderPass(0, 0, 0, 1), c.BindPipeline(23),
                 c.BindIndexBuffer(24, 2)]
        for base in ((40, 30) if near_first else (30, 40)):
            batch.extend([c.BindVertexBuffer(base), c.BindUniformBuffer(base + 1),
                          c.BindTexture(base + 2), c.DrawIndexed(6, 0, 0)])
        return self._present(batch + [c.EndRenderPass(), c.Present()])

    def _present(self, batch):
        start = perf_counter_ns()
        ack = self._request(Type.COMMAND_BATCH, c.encode_batch(batch),
                            Type.PRESENT)
        if ack != COUNTER.pack(self.frames + 1):
            raise ProtocolError("unexpected frame counter")
        self.frames += 1
        return (perf_counter_ns() - start) / 1e9

    def draw_one(self) -> float:
        """Send one triangle frame; return ack round-trip seconds.

        The ack arrives only after the receiver finished the frame
        (GPU fence wait on the Vulkan path)."""
        return self._present(FRAME)

    def draw_frames(self, count: int) -> float:
        """Acknowledged frame batches per second, including serialization."""
        start = perf_counter_ns()
        for _ in range(count):
            self.draw_one()
        return count * 1e9 / (perf_counter_ns() - start)

    def close(self) -> None:
        try:
            self._send(Type.SHUTDOWN, b"")
        finally:
            self.link.close()
