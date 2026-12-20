"""Synchronous benchmark of CPU-projected textured cubes. GPU path unverified."""
from __future__ import annotations

import argparse
import math
import sys
from pathlib import Path
from struct import pack
from time import perf_counter

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from m2rg import commands as c
from m2rg.client import Client
from m2rg.protocol import CHUNK, COUNTER, CRC, PREFIX, ProtocolError, Type

MAX_CUBES = 65536 // 24  # uint16 indices


def cube_scene(cubes: int) -> tuple[bytes, bytes]:
    """Pack XYUV vertices and indices, with independent UVs per face."""
    if not 1 <= cubes <= MAX_CUBES:
        raise ValueError(f"cubes must be in 1..{MAX_CUBES}")
    cols = math.ceil(math.sqrt(cubes))
    rows = math.ceil(cubes / cols)
    step = 1.4 / cols  # keep the grid inside the viewport at any rotation
    scale = step * 0.27
    vertices, indices = bytearray(), bytearray()
    for i in range(cubes):
        cx = (i % cols - (cols - 1) / 2) * step
        cy = (i // cols - (rows - 1) / 2) * step
        # Isometric view from (+,+,+). Draw hidden faces first (no depth).
        for side in (-1, 1):
            for axis in range(3):
                base = len(vertices) // 16
                for u, v in ((0, 0), (1, 0), (1, 1), (0, 1)):
                    xyz = [side, 2 * u - 1, 2 * v - 1]
                    x, y, z = xyz[axis:] + xyz[:axis]
                    px = (x - z) / math.sqrt(2)
                    py = (2 * y - x - z) / math.sqrt(6)
                    vertices.extend(pack("<4f", cx + scale * px, cy + scale * py, u, v))
                indices.extend(pack("<6H", *(base + j for j in (0, 1, 2, 0, 2, 3))))
    return bytes(vertices), bytes(indices)


def run(client: Client, frames: int, cubes: int) -> str:
    """Use a fresh session. Exclude setup, include first draw and MVP transfer."""
    if frames < 1:
        raise ValueError("frames must be positive")
    vertices, indices = cube_scene(cubes)
    # Reuse the demo checker, shaders, pipeline and uniform. Leave the tiny
    # demo quad unused and bind the grid's buffers instead.
    client.setup_phase3()
    setup = []
    for handle, data in ((18, vertices), (19, indices)):
        client.upload(handle, data)
        setup.extend([c.CreateBuffer(handle, len(data)), c.UploadBufferData(handle, handle)])
    client._send(Type.COMMAND_BATCH, c.encode_batch(setup))
    client.ping()

    batch = c.encode_batch([
        c.UpdateBufferData(17, 17, 0), c.BeginRenderPass(0, 0, 0, 1),
        c.BindPipeline(16), c.BindVertexBuffer(18), c.BindIndexBuffer(19, 2),
        c.BindTexture(13), c.BindUniformBuffer(17), c.DrawIndexed(len(indices) // 2, 0, 0),
        c.EndRenderPass(), c.Present(),
    ])
    samples = []
    start = perf_counter()
    for i in range(frames):
        cos, sin = math.cos(i * .05), math.sin(i * .05)
        mvp = pack("<16f", cos, sin, 0, 0, -sin, cos, 0, 0,
                   0, 0, 1, 0, 0, 0, 0, 1)
        # Ordered transport: the Present reply also covers this upload.
        before = perf_counter()
        client._send(Type.BUFFER_UPLOAD, CHUNK.pack(17, 0) + mvp)
        ack = client._request(Type.COMMAND_BATCH, batch, Type.PRESENT)
        if ack != COUNTER.pack(client.frames + 1):
            raise ProtocolError("unexpected frame counter")
        client.frames += 1
        samples.append((perf_counter() - before) * 1000)
    fps = frames / (perf_counter() - start)
    wire = 3 * (PREFIX.size + CRC.size) + CHUNK.size + 64 + len(batch) + COUNTER.size
    samples.sort()
    p50 = samples[math.ceil(frames * .50) - 1]
    p95 = samples[math.ceil(frames * .95) - 1]
    return (f"cubes={cubes} frames={frames} ack ms min={samples[0]:.3f} "
            f"p50={p50:.3f} p95={p95:.3f} max={samples[-1]:.3f} "
            f"fps={fps:.2f} protocol bytes/frame~{wire} (both directions)")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("host")
    parser.add_argument("--port", type=int, default=47610)
    parser.add_argument("--frames", type=int, default=120)
    parser.add_argument("--cubes", type=int, default=1)
    args = parser.parse_args()
    if args.frames < 1 or not 1 <= args.cubes <= MAX_CUBES:
        parser.error(f"expected positive frames and 1..{MAX_CUBES} cubes")
    client = Client.connect(args.host, args.port)
    try:
        print(run(client, args.frames, args.cubes))
    finally:
        client.close()


if __name__ == "__main__":
    main()
