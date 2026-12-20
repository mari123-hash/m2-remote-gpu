from __future__ import annotations

import socket
import struct
from io import BytesIO
from threading import Thread
import unittest

from m2rg import commands as c, protocol as p
from m2rg.client import Client, FRAME, SETUP, VERTICES
from m2rg.server import NullRenderer, serve
from m2rg.transport import MemoryTransport, TcpTransport, Transport


class CodecTests(unittest.TestCase):
    msg = p.Message(p.Type.PING, 2**64 - 1, b"abcdefgh")

    def test_partial_and_consecutive(self):
        stream = BytesIO(self.msg.encode() * 2)
        for _ in range(2):
            self.assertEqual(p.read_message(lambda n: stream.read(1)), self.msg)
        with self.assertRaises(EOFError):
            p.read_message(stream.read)

    def test_truncation(self):
        data = self.msg.encode()
        for i in range(1, len(data)):
            with self.assertRaises(p.TruncatedFrame):
                p.read_message(BytesIO(data[:i]).read)

    def test_corruption(self):
        for index, error in [(0, p.BadMagic), (4, p.VersionMismatch),
                             (5, p.UnknownType), (6, p.ChecksumError),
                             (14, p.PayloadTooLarge), (18, p.ChecksumError),
                             (-1, p.ChecksumError)]:
            data = bytearray(self.msg.encode())
            data[index] ^= 255
            with self.assertRaises(error):
                p.read_message(BytesIO(data).read)

    def test_batch(self):
        batch = SETUP + FRAME + [c.CreateBuffer(2**64 - 1, 512)]
        encoded = c.encode_batch(batch)
        self.assertEqual(c.decode_batch(encoded), batch)
        for bad in (encoded[:-1], b"x", b"\xff" + encoded[1:]):
            with self.assertRaises(p.ProtocolError):
                c.decode_batch(bad)

    def test_feature_intersection(self):
        self.assertEqual(p.Capabilities().features, 127)
        a = p.Capabilities(features=p.TRIANGLE | p.TEXTURE | p.FENCE)
        b = p.Capabilities(features=p.TRIANGLE | p.INDEXED_DRAW | p.FENCE)
        self.assertEqual(a.negotiate(b).features, p.TRIANGLE | p.FENCE)
        with self.assertRaises(p.NegotiationError):
            a.negotiate(p.Capabilities(features=p.FENCE))

    def test_invalid_texture(self):
        renderer = NullRenderer()
        for texture in (c.CreateTexture(1, 0, 2, 1, 1),
                        c.CreateTexture(1, 2, 2, 1, 0)):
            with self.assertRaises(p.ProtocolError):
                renderer.execute([texture])
        # Mip chains and unknown formats degrade instead of killing
        # the session (recorded in renderer.degraded).
        renderer.execute([c.CreateTexture(10, 2, 2, 1, 2)])
        renderer.execute([c.CreateTexture(11, 2, 2, 999, 1)])
        self.assertEqual(len(renderer.degraded), 2)
        for fmt, size in ((1, 16), (2, 16), (3, 4)):
            renderer.execute([c.CreateTexture(fmt, 2, 2, fmt, 1)])
            renderer.upload(p.CHUNK.pack(fmt, 0) + bytes(size - 1))
            with self.assertRaisesRegex(p.ProtocolError, "texture upload size"):
                renderer.execute([c.UploadTextureData(fmt, fmt)])

    def test_partial_update(self):
        renderer = NullRenderer()
        renderer.upload(p.CHUNK.pack(1, 0) + VERTICES)
        renderer.upload(p.CHUNK.pack(2, 0) + b"abc")
        batch = SETUP + [c.UpdateBufferData(1, 2, 4)]
        renderer.execute(c.decode_batch(c.encode_batch(batch)))
        self.assertEqual(renderer.buffers[1], VERTICES[:4] + b"abc" + VERTICES[7:])
        renderer.upload(p.CHUNK.pack(3, 0) + b"abc")
        with self.assertRaises(p.ProtocolError):
            renderer.execute([c.UpdateBufferData(1, 3, len(VERTICES) - 2)])
        renderer.execute([c.DestroyResource(1)])
        self.assertNotIn(1, renderer.buffers)
        self.assertNotIn(1, renderer.sizes)
        with self.assertRaises(p.ProtocolError):
            renderer.execute([c.DestroyResource(1)])

    def test_indexed_frame(self):
        for width in (2, 4):
            renderer = NullRenderer()
            renderer.upload(p.CHUNK.pack(1, 0) + VERTICES)
            data = b"".join(i.to_bytes(width, "little") for i in range(4))
            renderer.upload(p.CHUNK.pack(2, 0) + data)
            renderer.execute(SETUP + [c.CreateBuffer(4, len(data)), c.UploadBufferData(4, 2)])
            view = c.SetViewport(0.5, 0, 640, 480)
            draw = c.DrawIndexed(3, 1, -1)
            prefix = FRAME[:3] + [view, c.BindIndexBuffer(4, width)]
            batch = prefix + [draw] + FRAME[4:]
            self.assertTrue(renderer.execute(c.decode_batch(c.encode_batch(batch))))
            self.assertEqual(renderer.viewport, view)
            self.assertEqual(renderer.last_draw, draw)
            with self.assertRaises(p.ProtocolError):
                renderer.execute(prefix + [c.DrawIndexed(3, 2, 0)] + FRAME[4:])
            with self.assertRaises(p.ProtocolError):
                renderer.execute(FRAME[:3] + [draw] + FRAME[4:])
            self.assertEqual(renderer.frames, 1)

    def test_renderer_validation(self):
        renderer = NullRenderer()
        with self.assertRaises(p.ProtocolError):
            renderer.upload(p.CHUNK.pack(1, 1) + VERTICES)
        renderer.upload(p.CHUNK.pack(1, 0) + VERTICES)
        renderer.execute(SETUP)
        with self.assertRaises(p.ProtocolError):
            renderer.execute(FRAME[:3] + [c.Draw(3, 1)] + FRAME[4:])
        self.assertEqual(renderer.frames, 0)


class SessionTests(unittest.TestCase):
    def start_receiver(self, remote: Transport) -> NullRenderer:
        renderer = NullRenderer()
        thread = Thread(target=serve, args=(remote, renderer), daemon=True)
        thread.start()

        def check_exit():
            thread.join(2)
            self.assertFalse(thread.is_alive())

        self.addCleanup(check_exit)
        return renderer

    def triangle(self, local: Transport, remote: Transport):
        renderer = self.start_receiver(remote)
        self.addCleanup(local.close)
        client = Client(local, p.Capabilities(max_payload=256, features=7))
        self.assertEqual(client.caps, p.Capabilities(max_payload=256, features=7))
        data = bytes(range(256)) * 4
        client.upload(43, data)
        client.setup_triangle()
        client.draw_frames(3)
        client.close()
        self.assertEqual(renderer.uploads[43], data)
        self.assertEqual(renderer.buffers[1], VERTICES)
        self.assertEqual(renderer.last_draw, c.Draw(3))
        self.assertEqual(renderer.frames, 3)

    def test_texture_lifetime(self):
        local, remote = MemoryTransport.pair()
        renderer = self.start_receiver(remote)
        client = Client(local, p.Capabilities(max_payload=256))
        self.addCleanup(client.close)
        pixels = bytes(range(256)) * 4
        client.upload_texture(7, pixels)
        texture = c.CreateTexture(5, 16, 16, 1, 1)
        batch = [texture, c.UploadTextureData(5, 7)]
        client._send(p.Type.COMMAND_BATCH, c.encode_batch(batch))
        client.ping()
        self.assertEqual(renderer.textures[5], texture)
        self.assertEqual(renderer.texture_data[5], pixels)
        self.assertNotIn(7, renderer.uploads)
        client._send(p.Type.COMMAND_BATCH, c.encode_batch([c.DestroyResource(5)]))
        client.ping()
        self.assertNotIn(5, renderer.textures)
        self.assertNotIn(5, renderer.texture_data)

    def test_fence_round_trip(self):
        local, remote = MemoryTransport.pair()
        renderer = self.start_receiver(remote)
        client = Client(local)
        self.addCleanup(client.close)
        client.signal_fence(2**64 - 1)
        self.assertIn(2**64 - 1, renderer.fences)
        client.setup_triangle()
        batch = c.encode_batch(FRAME + [c.SignalFence(42)])
        client._send(p.Type.COMMAND_BATCH, batch)
        for kind, value in ((p.Type.PRESENT, 1), (p.Type.FENCE_SIGNALED, 42)):
            self.assertEqual(local.recv_message(),
                             p.Message(kind, client.sequence, p.COUNTER.pack(value)))
        self.assertIn(42, renderer.fences)

    def test_memory(self):
        self.triangle(*MemoryTransport.pair())

    def test_tcp(self):
        try:
            listener = socket.create_server(("127.0.0.1", 0))
        except PermissionError as exc:
            self.skipTest(f"loopback sockets denied: {exc}")
        with listener:
            local = socket.create_connection(listener.getsockname(), timeout=3)
            remote, _ = listener.accept()
            self.triangle(TcpTransport(local), TcpTransport(remote))

    def test_mismatch(self):
        for caps in (p.Capabilities(version=2), p.Capabilities(features=2),
                     p.Capabilities(max_payload=128)):
            local, remote = MemoryTransport.pair()
            self.start_receiver(remote)
            with self.assertRaises(p.NegotiationError):
                Client(local, caps)

    def test_disconnect(self):
        local, remote = MemoryTransport.pair()
        self.start_receiver(remote)
        Client(local)
        local.close()

    def test_hello_required(self):
        local, remote = MemoryTransport.pair()
        self.start_receiver(remote)
        local.send_message(p.Message(p.Type.PING, 1, bytes(8)))
        self.assertEqual(local.recv_message().kind, p.Type.ERROR)
        with self.assertRaises(EOFError):
            local.recv_message()

    def test_tcp_adapter(self):
        from unittest.mock import Mock

        sock = Mock(spec=socket.socket)
        msg = p.Message(p.Type.PING, 7, bytes(8))
        sock.recv.side_effect = [bytes([byte]) for byte in msg.encode()]
        link = TcpTransport(sock)
        sock.setsockopt.assert_any_call(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        link.send_message(msg)
        sock.sendall.assert_called_once_with(msg.encode())
        self.assertEqual(link.recv_message(), msg)
        link.close()
        sock.close.assert_called_once()


class Phase3Tests(unittest.TestCase):
    def parse_spirv(self, spv):
        words = struct.unpack("<%dI" % (len(spv) // 4), spv)
        self.assertEqual(words[:2], (0x07230203, 0x00010000))
        self.assertGreater(words[3], 10)
        ops = {}
        i = 5
        while i < len(words):
            count, opcode = divmod(words[i], 65536)
            self.assertGreater(count, 0)
            ops.setdefault(opcode, []).append(words[i + 1:i + count])
            i += count
        self.assertEqual(i, len(words))
        self.assertIn(54, ops)  # OpFunction
        return ops

    def test_spirv_demo_structure(self):
        from m2rg.spirv_demo import fragment_spirv, vertex_spirv

        def literal(words):
            data = struct.pack("<%dI" % len(words), *words)
            end = data.index(0)
            return data[:end].decode(), words[end // 4 + 1:]

        def interface(ops, model):
            names = {literal(args[1:])[0]: args[0] for args in ops[5]}
            entry, = ops[15]
            self.assertEqual(entry[:2], (model, names["main"]))
            name, ids = literal(entry[2:])
            self.assertEqual(name, "main")
            return names, set(ids)

        # Use numeric spec values independently of the assembler's OP table.
        v = self.parse_spirv(vertex_spirv())
        names, ids = interface(v, 0)
        block, mvp = names["gl_PerVertex"], names["MVP"]
        members = {(t, i): literal(data)[0] for t, i, *data in v[6]}
        self.assertEqual(members[block, 0], "gl_Position")
        self.assertEqual(members[mvp, 0], "mvp")
        self.assertIn((block, 2), v[71])
        self.assertIn((mvp, 2), v[71])
        self.assertIn((block, 0, 11, 0), v[72])
        self.assertIn((mvp, 0, 5), v[72])
        self.assertIn((mvp, 0, 7, 16), v[72])
        self.assertIn((mvp, 0, 35, 0), v[72])
        pointer, = [p for p, sc, t in v[32] if sc == 3 and t == block]
        output, = [var for p, var, sc in v[59] if sc == 3 and p == pointer]
        self.assertEqual(ids, {output, names["pos"], names["uv"], names["v_uv"]})
        position, = [ptr for _, ptr, base, idx in v[65] if base == output]
        self.assertIn((position, v[145][0][1]), v[62])  # MatrixTimesVector

        f = self.parse_spirv(fragment_spirv())
        names, ids = interface(f, 4)
        self.assertEqual(ids, {names["v_uv"], names["color"]})
        self.assertIn((names["main"], 7), f[16])
        self.assertIn((names["tex"], 33, 1), f[71])
        self.assertIn((names["color"], f[87][0][1]), f[62])  # ImageSampleImplicitLod

    def test_phase3_software_end_to_end(self):
        import threading
        from m2rg.client import Client
        from m2rg.software_renderer import SoftwareRenderer
        a, b = MemoryTransport.pair()
        renderer = SoftwareRenderer()
        thread = threading.Thread(target=serve, args=(b, renderer),
                                  daemon=True)
        thread.start()
        client = Client(a)
        client.setup_phase3()
        client.draw_phase3_one(0.0)
        # 0.8-half quad on 256px: ~205px square, checker red/blue.
        self.assertGreater(renderer.non_clear_pixels(), 40000)
        self.assertIn(renderer.pixel(40, 40),
                      [(255, 64, 64, 255), (64, 64, 255, 255)])
        self.assertEqual(renderer.pixel(2, 2), (0, 0, 0, 255))
        client.draw_phase3_one(0.5)  # rotated MVP still draws
        self.assertGreater(renderer.non_clear_pixels(), 20000)
        client.close()
        thread.join(2)

    def test_graphics_pipeline_validation(self):
        from m2rg.spirv_demo import fragment_spirv, vertex_spirv
        renderer = NullRenderer()
        bad = [c.CreateShaderModule(1, b"not spirv!"),
               c.CreateShaderModule(2, fragment_spirv()),
               c.CreateGraphicsPipeline(3, 1, 2, 16, 3)]
        with self.assertRaises(p.ProtocolError):
            renderer.execute(bad)
        renderer = NullRenderer()
        good = [c.CreateShaderModule(1, vertex_spirv()),
                c.CreateShaderModule(2, fragment_spirv()),
                c.CreateGraphicsPipeline(3, 1, 2, 16, 3)]
        renderer.execute(good)
        # Draw with a vertex buffer that was never uploaded is
        # rejected. (A textured draw without BindTexture now
        # degrades to the null-descriptor magenta dummy instead;
        # see tests/test_null_descriptor_dx12.py.)
        frame = [c.CreateBuffer(4, 64), c.BeginRenderPass(0, 0, 0, 1),
                 c.BindPipeline(3), c.BindVertexBuffer(4),
                 c.Draw(3, 0), c.EndRenderPass(), c.Present()]
        with self.assertRaises(p.ProtocolError):
            renderer.execute(frame)

    def test_phase3_command_codec(self):
        batch = [c.CreateGraphicsPipeline(16, 14, 15, 16, 3),
                 c.BindTexture(13), c.BindUniformBuffer(17)]
        self.assertEqual(c.decode_batch(c.encode_batch(batch)), batch)
