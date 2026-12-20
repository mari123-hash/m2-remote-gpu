"""Mac-side Vulkan renderer (Phase 2.5).

Executes validated command batches on the real GPU via
vulkan_ctypes.render_frame (MoltenVK -> Metal -> M2), using the
vertex/index buffer contents received over the wire -- no fixed
triangle baked in. The fence wait inside render_frame completes
before execute() returns, so the server's Present ack means GPU
completion. Display readback is throttled to readback_hz (default 60; 0 = first/final only, None = every frame).
Without a display consumer only the first and final frames need
readback. on_present still runs every frame and may see stale pixels.
Throttled operation is UNVERIFIED on hardware.

Scope: one render pass, Draw/DrawIndexed, viewport, clear color.
Phase 3 adds textured pipelines (BindTexture), MVP constant buffer
(BindUniformBuffer) and client-supplied SPIR-V shader modules
(CreateGraphicsPipeline); the fixed vertex-color shader remains for
legacy CreatePipeline frames.

STATUS: LAN triangle VERIFIED on hardware 2026-12-19 (Windows
client -> LAN -> Mac VulkanRenderer, 3 frames, ack 198/131/130ms).
That run recreated instance/device/pipeline and recompiled shaders
every frame; the renderer now holds a persistent VulkanContext and
logs timings on readback frames. Persistent form UNVERIFIED on
hardware until the next M2 run.
"""
from __future__ import annotations

import inspect
import sys
import time
from dataclasses import dataclass

from . import commands as c
from .png import encode_png
from .readback import ReadbackThrottle
from .server import NullRenderer, RenderError


@dataclass
class RendererCaps:
    """What the Mac side can actually offer; filled from vulkaninfo probe."""
    api_version: str = "unknown"
    geometry_shader: bool = False
    tessellation_shader: bool = False
    transform_feedback: bool = False
    max_push_constants: int = 0
    extensions: frozenset = frozenset()
    verified_on_hardware: bool = False


class VulkanRenderer(NullRenderer):
    """NullRenderer validation/bookkeeping + real GPU execution.

    framebuffer is an immutable bytes snapshot, replaced on readback.
    Compare framebuffer_frame with frames or executed_frames for freshness.

    Injected executors may accept (spec, readback=bool). Legacy (spec)
    executors run every frame and skipped results are discarded unchecked.
    Default lazily imports vulkan_ctypes.render_frame so importing
    this module never touches libvulkan (Linux/Windows safe).
    """

    def __init__(self, width=256, height=256, out_png=None, executor=None,
                 caps=None, readback_hz=60.0, clock=None,
                 compute_executor=None):
        super().__init__()
        self.gpu_compute = True
        self._compute_executor = compute_executor
        self.width = width
        self.height = height
        self.out_png = out_png
        self._executor = executor
        self.caps = caps or RendererCaps()
        self.executed_frames = 0
        self.framebuffer = bytes(width * height * 4)
        self.framebuffer_frame = 0
        self.wants_display = False
        self.readbacks = self.skipped_readbacks = 0
        self._throttle = ReadbackThrottle(
            readback_hz, time.monotonic if clock is None else clock)
        self._last_spec = None
        self._closed = False
        self._closing = False
        self.clear_color = (0, 0, 0, 255)
        self._context = None
        self.last_timings = {}
        if executor is not None:
            try:
                inspect.signature(executor).bind_partial(None, readback=True)
            except (TypeError, ValueError):
                self._accepts_readback = False
            else:
                self._accepts_readback = True

    def _run_gpu(self, spec, readback):
        try:
            if self._executor is not None:
                if self._accepts_readback:
                    pixels = self._executor(spec, readback=readback)
                else:
                    pixels = self._executor(spec)
            else:
                from .vulkan_ctypes import VulkanContext
                if self._context is None:
                    self._context = VulkanContext()
                pixels = self._context.render(spec, readback=readback)
                for reason in getattr(self._context,
                                      "last_descriptor_notes", ()):
                    self.note_degraded(f"graphics descriptors: {reason}")
                self.last_timings = dict(self._context.last_timings)
                if readback:
                    print("[m2rg] frame timings ms: " + ", ".join(
                        f"{k}={v * 1000:.2f}"
                        for k, v in self.last_timings.items()), flush=True)
            if not readback:
                return None
            if not isinstance(pixels, bytes):
                pixels = bytes(pixels)
        except Exception as exc:
            raise RenderError(str(exc)) from exc
        if len(pixels) != self.width * self.height * 4:
            raise RenderError(
                f"readback size {len(pixels)} != framebuffer size")
        return pixels

    def _publish(self, pixels):
        self.framebuffer = pixels
        self.framebuffer_frame = self.executed_frames
        self.clear_color = tuple(
            max(0, min(255, round(v * 255))) for v in self._last_spec["clear"])
        self.readbacks += 1
        self._throttle.mark()

    def flush_readback(self):
        """Re-render the last successful frame if its pixels are stale.

        Call before close(); close() itself flushes for the final PNG
        and preview, then notifies on_present once if it flushed.
        """
        if self._closed:
            raise RenderError("renderer is closed")
        if self.framebuffer_frame >= self.executed_frames or self._last_spec is None:
            return False
        self._publish(self._run_gpu(self._last_spec, readback=True))
        return True

    def close(self):
        if self._closed or self._closing:
            return
        self._closing = True
        try:
            if self.executed_frames <= 1:
                return
            try:
                flushed = self.flush_readback()
            except Exception as exc:
                print(f"[m2rg] warning: final readback failed: {exc}", file=sys.stderr)
                flushed = False
            if self.out_png:
                self.save_png(self.out_png)
            callback = getattr(self, "on_present", None)
            if flushed and callback is not None:
                try:
                    callback(self)
                except Exception as exc:
                    print(f"[m2rg] warning: final preview failed: {exc}", file=sys.stderr)
        finally:
            try:
                if self._context is not None:
                    self._context.close()
                    self._context = None
            finally:
                self._closing = False
                self._closed = True

    def _run_compute_jobs(self, jobs):
        """Execute recorded compute dispatches on the GPU and apply
        storage writebacks to the receiver resource tables.
        Degradation guarantee: any failure is logged + recorded and
        the session/frame continues; storage results simply do not
        update. UNVERIFIED on hardware."""
        for job in jobs:
            try:
                if self._compute_executor is not None:
                    result = self._compute_executor(job)
                elif self._executor is not None:
                    self.note_degraded(
                        "compute dispatch skipped: injected graphics "
                        "executor has no compute path")
                    continue
                else:
                    from .vulkan_ctypes import VulkanContext
                    if self._context is None:
                        self._context = VulkanContext()
                    result = self._context.dispatch_compute(job)
            except Exception as exc:
                print(f"[m2rg] compute dispatch degraded: {exc}",
                      file=sys.stderr)
                self.note_degraded(
                    f"compute dispatch failed on GPU path, skipped: {exc}")
                continue
            for reason in result.get("degraded", ()):
                self.note_degraded(f"compute: {reason}")
            for handle, data in result.get("buffers", {}).items():
                old = self.buffers.get(handle)
                if old is None:
                    self.note_degraded(
                        f"compute writeback for unknown buffer "
                        f"{handle:#x}; dropped")
                elif len(data) == len(old):
                    self.buffers[handle] = bytes(data)
                else:
                    self.note_degraded(
                        f"compute buffer writeback size {len(data)} != "
                        f"{len(old)}; spliced")
                    merged = bytearray(old)
                    merged[:min(len(old), len(data))] = \
                        data[:min(len(old), len(data))]
                    self.buffers[handle] = bytes(merged)
            for handle, data in result.get("textures", {}).items():
                old = self.texture_data.get(handle)
                if old is not None and len(data) == len(old):
                    self.texture_data[handle] = bytes(data)
                    if self._context is not None:
                        self._context.evict_texture(handle)
                else:
                    self.note_degraded(
                        f"compute storage-image writeback for "
                        f"{handle:#x} size mismatch/unknown; dropped")

    def execute(self, batch):
        presented = super().execute(batch)  # validation + bookkeeping
        if self.compute_jobs:
            self._run_compute_jobs(list(self.compute_jobs))
        if self._context is not None:
            for cmd in batch:
                if isinstance(cmd, c.DestroyResource):
                    self._context.evict_texture(cmd.handle)
        if not presented:
            return presented
        spec = self._frame_spec(batch)
        readback = self.executed_frames == 0 or (
            self.wants_display and self._throttle.due())
        # Fence wait inside: GPU done here, ack can go out. On failure
        # frames stays counted (existing ack numbering); presenters
        # compare framebuffer_frame against executed_frames instead.
        pixels = self._run_gpu(spec, readback=readback)
        self.executed_frames += 1
        self._last_spec = spec
        if readback:
            self._publish(pixels)
        else:
            self.skipped_readbacks += 1
        if self.out_png and self.executed_frames == 1:
            self.save_png(self.out_png)
        return presented

    def _generic_spec(self, pipeline_handle, generic_sets):
        """Generic multi-set descriptor spec for one draw, or None
        when the legacy fixed layout (set 0 binding 0 uniform /
        binding 1 texture) covers the declared pipeline layout."""
        layouts = self.pipeline_layouts.get(pipeline_handle)
        if not layouts:
            return None
        legacy = len(layouts) == 1 and all(
            (b.binding, b.descriptor_type) in
            ((0, 6), (0, 8), (1, 1), (1, 2)) for b in layouts[0])
        if legacy:
            return None
        buffers, textures = {}, {}
        sets = {}
        for index, entries in generic_sets.items():
            sets[index] = tuple(
                (e.binding, e.descriptor_type, e.element, e.resource,
                 e.offset, e.range, e.sampler, e.dynamic_offset)
                for e in entries)
            for e in entries:
                if e.descriptor_type in c.DESCRIPTOR_STORAGE_TYPES:
                    self.note_degraded(
                        "graphics storage descriptor writes are not "
                        "read back (reads use the transferred snapshot)")
                if e.descriptor_type in c.DESCRIPTOR_BUFFER_TYPES \
                        and e.resource in self.buffers:
                    buffers[e.resource] = self.buffers[e.resource]
                elif e.descriptor_type in c.DESCRIPTOR_IMAGE_TYPES \
                        and e.resource in self.texture_data:
                    desc = self.textures.get(e.resource)
                    if desc is not None:
                        textures[e.resource] = {
                            "width": desc.width, "height": desc.height,
                            "format_code": desc.format_code,
                            "data": self.texture_data[e.resource]}
        return {"layouts": tuple(
                    tuple((b.binding, b.descriptor_type, b.count,
                           b.stage_flags) for b in bindings)
                    for bindings in layouts),
                "sets": sets, "buffers": buffers, "textures": textures}

    def _frame_spec(self, batch):
        pipeline = vertex_data = index_data = None
        texture = uniform_data = None
        push_constants = b""
        index_size = 0
        viewport = None
        clear = (0.0, 0.0, 0.0, 1.0)
        stencil_state = c.SetStencilState()
        color_attachments = 1
        draws = []
        pipeline_handle = None
        # Starts empty like the legacy texture/uniform locals:
        # translate() carries pre-pass binds into the batch, and
        # per-draw snapshots must not see binds recorded later.
        generic_sets = {}
        for cmd in batch:
            if isinstance(cmd, c.BeginRenderPass):
                clear = (cmd.red, cmd.green, cmd.blue, cmd.alpha)
            elif isinstance(cmd, c.SetViewport):
                viewport = (cmd.x, cmd.y, cmd.width, cmd.height)
            elif isinstance(cmd, c.SetStencilState):
                stencil_state = cmd
            elif isinstance(cmd, c.SetColorAttachmentCount):
                color_attachments = cmd.count
            elif isinstance(cmd, c.BindPipeline):
                pipeline = self.pipelines[cmd.pipeline]
                pipeline_handle = cmd.pipeline
            elif isinstance(cmd, c.BindDescriptorSetsGeneric):
                if cmd.bind_point == 0:
                    resolved, _missing = c.resolve_descriptor_sets(
                        self.descriptor_sets, cmd.first, cmd.sets,
                        cmd.dynamic_offsets)
                    generic_sets.update(resolved)
            elif isinstance(cmd, c.BindVertexBuffer):
                vertex_data = self.buffers[cmd.buffer][cmd.offset:]
            elif isinstance(cmd, c.BindIndexBuffer):
                index_data = self.buffers[cmd.buffer][cmd.offset:]
                index_size = cmd.index_type_code
            elif isinstance(cmd, c.BindTexture):
                desc = self.textures[cmd.texture]
                texture = {"key": cmd.texture, "width": desc.width,
                           "height": desc.height,
                           "format_code": desc.format_code,
                           "data": self.texture_data[cmd.texture]}
            elif isinstance(cmd, c.BindUniformBuffer):
                uniform_data = self.buffers[cmd.buffer]
            elif isinstance(cmd, c.BindUniformBufferRange):
                uniform_data = self.buffers[cmd.buffer][
                    cmd.offset:cmd.offset + 64]
            elif isinstance(cmd, c.SetPushConstants):
                push_constants = cmd.data[:c.PUSH_CONSTANTS_SIZE]
            elif isinstance(cmd, (c.Draw, c.DrawIndexed,
                                  c.DrawIndirectData)):
                if isinstance(cmd, c.DrawIndirectData):
                    expanded = c.expand_indirect(self.buffers, cmd) or []
                else:
                    expanded = [cmd]
                flags = getattr(pipeline, "flags", 0)
                for cmd in expanded:
                    # Unbound descriptor reference: null-descriptor
                    # degradation (magenta / zeros), matching software.
                    draw_texture = texture
                    if flags & c.PIPELINE_TEXTURED and draw_texture is None:
                        draw_texture = {
                            "key": c.NULL_TEXTURE_HANDLE, "width": 1,
                            "height": 1, "format_code": 1,
                            "data": c.NULL_TEXTURE_RGBA}
                    draw_uniform = uniform_data
                    if flags & c.PIPELINE_UNIFORM_MVP and draw_uniform is None:
                        draw_uniform = bytes(64)
                    generic = self._generic_spec(pipeline_handle,
                                                 generic_sets)
                    draw = dict(vertex_data=vertex_data, stride=pipeline.stride,
                                generic=generic,
                                flags=flags,
                                viewport=viewport, texture=draw_texture,
                                uniform_data=draw_uniform,
                                push_constants=push_constants,
                                stencil_state=stencil_state)
                    if isinstance(pipeline, c.CreateGraphicsPipeline):
                        draw.update(vert_spv=self.shaders[pipeline.vertex_shader],
                                    frag_spv=self.shaders[pipeline.fragment_shader])
                    if isinstance(cmd, c.DrawIndexed):
                        draw.update(kind="indexed", index_data=index_data,
                                    index_size=index_size, index_count=cmd.index_count,
                                    first_index=cmd.first_index,
                                    vertex_offset=cmd.vertex_offset,
                                    instance_count=cmd.instance_count,
                                    first_instance=cmd.first_instance)
                    else:
                        draw.update(kind="draw", vertex_count=cmd.vertex_count,
                                    first_vertex=cmd.first_vertex,
                                    instance_count=cmd.instance_count,
                                    first_instance=cmd.first_instance)
                    draws.append(draw)
        return dict(width=self.width, height=self.height, clear=clear,
                    draws=draws, color_attachments=color_attachments)

    # -- output (same surface as SoftwareRenderer) ----------------------
    def non_clear_pixels(self):
        clear = bytes(self.clear_color)
        return sum(1 for i in range(0, len(self.framebuffer), 4)
                   if self.framebuffer[i:i + 4] != clear)

    def png_bytes(self):
        return encode_png(self.width, self.height, bytes(self.framebuffer))

    def save_png(self, path):
        with open(path, "wb") as f:
            f.write(self.png_bytes())
