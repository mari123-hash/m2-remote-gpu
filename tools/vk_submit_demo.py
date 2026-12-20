#!/usr/bin/env python3
"""Send one VK_SUBMIT triangle to a running lan_triangle.py receiver."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path
from time import perf_counter

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from m2rg import commands as c, vk_commands as vk
from m2rg.client import Client, VERTICES
from m2rg.protocol import COUNTER, VK_COMMANDS, ProtocolError, Type
from m2rg.spirv_demo import triangle_spirv


def setup(client):
    if not client.caps.features & VK_COMMANDS:
        raise ProtocolError("receiver lacks VK_COMMANDS")
    vert, frag = triangle_spirv()
    client.upload(1, VERTICES)
    client._send(Type.COMMAND_BATCH, c.encode_batch([
        c.CreateBuffer(1, len(VERTICES)), c.UploadBufferData(1, 1),
        c.CreateShaderModule(2, vert), c.CreateShaderModule(3, frag),
        c.CreateGraphicsPipeline(4, 2, 3, 8),
    ]))
    client.ping()


def triangle():
    return [vk.BeginRenderPass(0, 0, 0, 1, 0, 0, 256, 256),
            vk.BindPipeline(4, 0), vk.BindVertexBuffers(0, (1,), (0,)),
            vk.Draw(3, 1, 0, 0), vk.EndRenderPass()]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("host")
    parser.add_argument("--port", type=int, default=47610)
    args = parser.parse_args()
    client = Client.connect(args.host, args.port)
    try:
        setup(client)
        payload = vk.encode_submit(triangle())
        start = perf_counter()
        reply = client._request(Type.VK_SUBMIT, payload, Type.PRESENT)
        elapsed = perf_counter() - start
        print(f"Frame {COUNTER.unpack(reply)[0]} presented in {elapsed * 1000:.2f} ms")
    finally:
        client.close()


if __name__ == "__main__":
    main()
