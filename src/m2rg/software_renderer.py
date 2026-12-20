"""CPU software rasterizer executing the same command batches as the
future Mac Vulkan renderer. This proves the pipeline
commands -> transport -> render -> PNG end to end on any machine.
It is NOT GPU execution and says nothing about MoltenVK/Metal.

Conventions (shared with tools/mac_triangle_vulkan.py):
- Vertex buffer: little-endian float32 XY pairs in NDC, pipeline stride
  bytes per vertex (client.py uses stride 8).
- No color attribute in the protocol yet: vertex color comes from the
  vertex index within the draw (0=red, 1=green, 2=blue, cycling),
  barycentrically interpolated. The Mac shader does the same via
  gl_VertexIndex so both paths should produce the same picture.
- Clear color from BeginRenderPass. Viewport from SetViewport if given
  (x, y, width, height in pixels, Vulkan-style y-down), else full frame.
- Depth (PIPELINE_DEPTH), stencil (SetStencilState), 4x MSAA via
  2x2 supersampling + resolve (PIPELINE_MSAA4) and BC1-BC5/sRGB
  texture decode are implemented. MRT secondary attachments hold
  clear color only (fragment outputs are not evaluated), BC6H/BC7
  and unknown formats degrade to a checkerboard; every degradation
  is recorded in self.degraded instead of failing the frame.
  No clipping beyond the framebuffer.
"""
from __future__ import annotations

import struct

from . import commands as c, texture_formats
from .png import encode_png
from .server import NullRenderer

VERTEX_COLORS = ((255, 0, 0), (0, 255, 0), (0, 0, 255))


class SoftwareRenderer(NullRenderer):
    def __init__(self, width=256, height=256, out_png=None):
        super().__init__()
        self.out_png = out_png
        self._closed = False
        self.wants_display = False
        self.framebuffer_frame = 0
        self.width = width
        self.height = height
        self.framebuffer = bytearray(width * height * 4)
        self.clear_color = (0, 0, 0, 255)
        self.pixels_drawn = 0
        self.depth = [1.0] * (width * height)
        self.stencil = bytearray(width * height)
        # Secondary MRT attachments (index 0 here = attachment 1).
        # Software cannot evaluate fragment outputs beyond location 0,
        # so these hold clear color; see SetColorAttachmentCount.
        self.secondary_framebuffers = []
        self._decoded_textures = {}

    # -- rendering ------------------------------------------------------
    def execute(self, batch):
        presented = super().execute(batch)  # validation + bookkeeping
        if presented:
            msaa = any(
                getattr(self.pipelines.get(cmd.pipeline), "flags", 0)
                & c.PIPELINE_MSAA4
                for cmd in batch if isinstance(cmd, c.BindPipeline))
            if msaa:
                self._render_msaa(batch)
            else:
                self._render(batch)
            self.framebuffer_frame = self.frames
        return presented

    def _render_msaa(self, batch):
        """4x MSAA by 2x2 supersampling + box resolve.

        Not identical sample positions to GPU MSAA, but the same
        contract: edges blend, interior/depth/stencil behave as the
        single-sample path at 4x density. UNVERIFIED against Mac GPU
        MSAA output (no hardware comparison yet).
        """
        width, height = self.width, self.height
        self.width, self.height = width * 2, height * 2
        self.framebuffer = bytearray(self.width * self.height * 4)
        try:
            self._render(batch, scale=2)
            resolved = self._resolve(self.framebuffer, width, height)
            secondaries = [self._resolve(buf, width, height)
                           for buf in self.secondary_framebuffers]
            stencil = bytearray(
                self.stencil[(y * 2) * self.width + x * 2]
                for y in range(height) for x in range(width))
        finally:
            self.width, self.height = width, height
        self.framebuffer = resolved
        self.secondary_framebuffers = secondaries
        self.stencil = stencil
        self.depth = [1.0] * (width * height)

    @staticmethod
    def _resolve(src, width, height):
        out = bytearray(width * height * 4)
        stride = width * 2 * 4
        for y in range(height):
            for x in range(width):
                base = (y * 2) * stride + x * 2 * 4
                dst = (y * width + x) * 4
                for ch in range(4):
                    out[dst + ch] = (src[base + ch] + src[base + 4 + ch]
                                     + src[base + stride + ch]
                                     + src[base + stride + 4 + ch] + 2) // 4
        return out

    def close(self):
        if self._closed:
            return
        self._closed = True
        if self.out_png and self.frames >= 1:
            self.save_png(self.out_png)

    def _render(self, batch, scale=1):
        pipeline = vertex_data = index_data = None
        texture = uniform = None
        stencil_state = c.SetStencilState()
        index_size = 0
        viewport = (0.0, 0.0, float(self.width), float(self.height))
        for cmd in batch:
            if isinstance(cmd, c.BeginRenderPass):
                self.clear_color = tuple(
                    max(0, min(255, round(v * 255)))
                    for v in (cmd.red, cmd.green, cmd.blue, cmd.alpha))
                self.framebuffer[:] = bytes(self.clear_color) * (
                    self.width * self.height)
                self.depth = [1.0] * (self.width * self.height)
                self.stencil = bytearray(self.width * self.height)
                self.secondary_framebuffers = []
                stencil_state = c.SetStencilState()
                self.pixels_drawn = 0
            elif isinstance(cmd, c.SetViewport):
                viewport = (cmd.x * scale, cmd.y * scale,
                            cmd.width * scale, cmd.height * scale)
            elif isinstance(cmd, c.SetStencilState):
                stencil_state = cmd
            elif isinstance(cmd, c.SetColorAttachmentCount):
                clear = bytes(self.clear_color) * (self.width * self.height)
                self.secondary_framebuffers = [
                    bytearray(clear) for _ in range(cmd.count - 1)]
                if cmd.count > 1:
                    self.note_degraded(
                        f"MRT x{cmd.count}: software secondary "
                        "attachments hold clear color only")
            elif isinstance(cmd, c.BindPipeline):
                pipeline = self.pipelines[cmd.pipeline]
            elif isinstance(cmd, c.BindVertexBuffer):
                vertex_data = self.buffers[cmd.buffer][cmd.offset:]
            elif isinstance(cmd, c.BindIndexBuffer):
                index_data = self.buffers[cmd.buffer][cmd.offset:]
                index_size = cmd.index_type_code
            elif isinstance(cmd, c.BindTexture):
                desc = self.textures[cmd.texture]
                data = self.texture_data[cmd.texture]
                key = (cmd.texture, hash(data))
                if key not in self._decoded_textures:
                    decoded = texture_formats.decode_to_rgba8(
                        desc.format_code, desc.width, desc.height, data)
                    if decoded is None:
                        fmt = texture_formats.get(desc.format_code)
                        self.note_degraded(
                            f"texture format "
                            f"{fmt.name if fmt else desc.format_code}: "
                            "software checkerboard substitution")
                        decoded = texture_formats.checkerboard_rgba8(
                            desc.width, desc.height)
                    self._decoded_textures[key] = decoded
                texture = (desc, self._decoded_textures[key])
            elif isinstance(cmd, c.BindUniformBuffer):
                uniform = self.buffers[cmd.buffer]
            elif isinstance(cmd, c.BindUniformBufferRange):
                uniform = self.buffers[cmd.buffer][cmd.offset:cmd.offset + 64]
            elif isinstance(cmd, (c.Draw, c.DrawIndexed,
                                  c.DrawIndirectData)):
                if isinstance(cmd, c.DrawIndirectData):
                    draws = c.expand_indirect(self.buffers, cmd) or []
                else:
                    draws = [cmd]
                for draw in draws:
                    if isinstance(draw, c.Draw):
                        indices = list(range(
                            draw.first_vertex,
                            draw.first_vertex + draw.vertex_count))
                    else:
                        fmt = "<H" if index_size == 2 else "<I"
                        indices = []
                        for i in range(draw.first_index,
                                       draw.first_index + draw.index_count):
                            (idx,) = struct.unpack_from(
                                fmt, index_data, i * index_size)
                            indices.append(idx + draw.vertex_offset)
                    # Instancing: the fixed-function path has no
                    # instance index, so instances repeat the same
                    # geometry (the Vulkan path passes the real
                    # instance count to vkCmdDraw*).
                    for _instance in range(max(1, draw.instance_count)):
                        self._draw(vertex_data, pipeline.stride, indices,
                                   viewport, texture, uniform,
                                   getattr(pipeline, "flags", 0),
                                   stencil_state)

    def _vertex(self, data, stride, index, viewport, uniform=None, depth=False):
        x, y = struct.unpack_from("<2f", data, index * stride)
        z = struct.unpack_from("<f", data, index * stride + 8)[0] if depth else None
        if uniform is not None:
            m = struct.unpack_from("<16f", uniform)  # column-major mat4
            if depth:
                # Match the depth demo shader's y flip before the MVP.
                v = (x, -y, z, 1.0)
                x, y, z, w = (sum(m[i + 4 * j] * v[j] for j in range(4))
                              for i in range(4))
                if w <= 0:
                    return None
                x, y, z = x / w, -y / w, z / w
            else:
                x, y = (m[0] * x + m[4] * y + m[12],
                        m[1] * x + m[5] * y + m[13])
        vx, vy, vw, vh = viewport
        # NDC (y up) -> framebuffer pixels (y down)
        px = vx + (x * 0.5 + 0.5) * vw
        py = vy + (0.5 - y * 0.5) * vh
        return px, py, z

    def _draw(self, data, stride, indices, viewport, texture=None,
              uniform=None, flags=0, stencil_state=None):
        # Unbound descriptor reference: null-descriptor degradation
        # (magenta texture / zero uniform), never a crash. The
        # validation layer records the degradation note.
        if flags & c.PIPELINE_TEXTURED and texture is None:
            texture = (c.CreateTexture(c.NULL_TEXTURE_HANDLE, 1, 1, 1, 1),
                       c.NULL_TEXTURE_RGBA)
        if flags & c.PIPELINE_UNIFORM_MVP and uniform is None:
            uniform = bytes(64)
        depth = flags & c.PIPELINE_DEPTH
        uv_offset = 12 if depth else 8
        for t in range(0, len(indices) - 2, 3):
            tri = indices[t:t + 3]
            pts = [self._vertex(data, stride, i, viewport,
                                uniform if flags & c.PIPELINE_UNIFORM_MVP
                                else None, depth) for i in tri]
            if None in pts:
                continue
            if flags & c.PIPELINE_TEXTURED and texture is not None:
                uvs = [struct.unpack_from("<2f", data, i * stride + uv_offset)
                       for i in tri]
                self._triangle_textured(pts, uvs, texture, stencil_state)
            else:
                colors = [VERTEX_COLORS[i % 3] for i in tri]
                self._triangle(pts, colors, stencil_state)

    @staticmethod
    def _stencil_compare(state, stored):
        ref = state.reference & state.compare_mask
        val = stored & state.compare_mask
        return (False, ref < val, ref == val, ref <= val, ref > val,
                ref != val, ref >= val, True)[state.compare_op]

    @staticmethod
    def _stencil_apply(state, stored, op):
        if op == 0:
            new = stored
        elif op == 1:
            new = 0
        elif op == 2:
            new = state.reference
        elif op == 3:
            new = min(255, stored + 1)
        elif op == 4:
            new = max(0, stored - 1)
        elif op == 5:
            new = ~stored & 0xFF
        elif op == 6:
            new = (stored + 1) & 0xFF
        else:
            new = (stored - 1) & 0xFF
        return (stored & ~state.write_mask) | (new & state.write_mask)

    def _fragments(self, pts, stencil_state=None):
        (x0, y0, z0), (x1, y1, z1), (x2, y2, z2) = pts
        area = (x1 - x0) * (y2 - y0) - (x2 - x0) * (y1 - y0)
        if area == 0:
            return
        min_x = max(0, int(min(x0, x1, x2)))
        max_x = min(self.width - 1, int(max(x0, x1, x2)))
        min_y = max(0, int(min(y0, y1, y2)))
        max_y = min(self.height - 1, int(max(y0, y1, y2)))
        for py in range(min_y, max_y + 1):
            for px in range(min_x, max_x + 1):
                cx, cy = px + 0.5, py + 0.5
                w0 = ((x1 - cx) * (y2 - cy) - (x2 - cx) * (y1 - cy)) / area
                w1 = ((x2 - cx) * (y0 - cy) - (x0 - cx) * (y2 - cy)) / area
                w2 = 1.0 - w0 - w1
                if w0 < 0 or w1 < 0 or w2 < 0:
                    continue
                offset = py * self.width + px
                stencil_on = bool(stencil_state and stencil_state.enable)
                if stencil_on and not self._stencil_compare(
                        stencil_state, self.stencil[offset]):
                    self.stencil[offset] = self._stencil_apply(
                        stencil_state, self.stencil[offset],
                        stencil_state.fail_op)
                    continue
                if z0 is not None:
                    # Difference form keeps constant-depth ties exact.
                    z = z2 + w0 * (z0 - z2) + w1 * (z1 - z2)
                    if not 0 <= z < self.depth[offset]:
                        if stencil_on:
                            self.stencil[offset] = self._stencil_apply(
                                stencil_state, self.stencil[offset],
                                stencil_state.depth_fail_op)
                        continue
                    self.depth[offset] = z
                if stencil_on:
                    self.stencil[offset] = self._stencil_apply(
                        stencil_state, self.stencil[offset],
                        stencil_state.pass_op)
                yield px, py, w0, w1, w2

    def _triangle_textured(self, pts, uvs, texture, stencil_state=None):
        """Nearest-neighbour sampling, clamp-to-edge. Texture data is
        decoded RGBA8 (see texture_formats), row 0 = v 0 (top)."""
        desc, data = texture
        for px, py, w0, w1, w2 in self._fragments(pts, stencil_state):
            u = w0 * uvs[0][0] + w1 * uvs[1][0] + w2 * uvs[2][0]
            v = w0 * uvs[0][1] + w1 * uvs[1][1] + w2 * uvs[2][1]
            tx = min(desc.width - 1, max(0, int(u * desc.width)))
            ty = min(desc.height - 1, max(0, int(v * desc.height)))
            src = (ty * desc.width + tx) * 4
            dst = (py * self.width + px) * 4
            self.framebuffer[dst:dst + 4] = data[src:src + 4]
            self.pixels_drawn += 1

    def _triangle(self, pts, colors, stencil_state=None):
        for px, py, w0, w1, w2 in self._fragments(pts, stencil_state):
            offset = (py * self.width + px) * 4
            for ch in range(3):
                self.framebuffer[offset + ch] = round(
                    w0 * colors[0][ch] + w1 * colors[1][ch]
                    + w2 * colors[2][ch])
            self.framebuffer[offset + 3] = 255
            self.pixels_drawn += 1

    # -- output ---------------------------------------------------------
    def pixel(self, x, y):
        offset = (y * self.width + x) * 4
        return tuple(self.framebuffer[offset:offset + 4])

    def non_clear_pixels(self):
        clear = bytes(self.clear_color)
        return sum(1 for i in range(0, len(self.framebuffer), 4)
                   if self.framebuffer[i:i + 4] != clear)

    def png_bytes(self):
        return encode_png(self.width, self.height, bytes(self.framebuffer))

    def save_png(self, path):
        with open(path, "wb") as f:
            f.write(self.png_bytes())
