"""Single-session reference receiver for trusted prototype clients."""
from __future__ import annotations

import logging
from dataclasses import dataclass, field

from . import commands as c, texture_formats, vk_commands
from .protocol import CHUNK, COUNTER, Capabilities, Message, ProtocolError, Type
from .transport import Transport


# Legacy name; authoritative table is texture_formats.FORMATS.
BYTES_PER_PIXEL = texture_formats.BYTES_PER_PIXEL


class RenderError(Exception):
    """Renderer/GPU execution failure. The server replies ERROR and
    keeps the session alive (unlike ProtocolError, which is fatal)."""


def require(ok: bool, reason: str) -> None:
    if not ok:
        raise ProtocolError(reason)


@dataclass
class NullRenderer:
    """Record resources and validate draw ranges. Never rasterizes anything."""
    sizes: dict[int, int] = field(default_factory=dict)
    buffers: dict[int, bytes] = field(default_factory=dict)
    uploads: dict[int, bytearray] = field(default_factory=dict)
    shaders: dict[int, bytes] = field(default_factory=dict)
    pipelines: dict = field(default_factory=dict)
    textures: dict[int, c.CreateTexture] = field(default_factory=dict)
    texture_data: dict[int, bytes] = field(default_factory=dict)
    descriptor_sets: dict[int, tuple] = field(default_factory=dict)
    compute_pipelines: dict[int, c.CreateComputePipeline] = field(
        default_factory=dict)
    pipeline_layouts: dict[int, tuple] = field(default_factory=dict)
    # Resolved descriptor bindings per (bind_point, set_index);
    # persists across batches like Vulkan binding state.
    bound_descriptor_sets: dict = field(default_factory=dict)
    bound_compute_pipeline: int | None = None
    compute_dispatches: int = 0
    # Jobs recorded by the most recent execute() call, for the GPU
    # renderer to run; each snapshots its inputs at dispatch time.
    compute_jobs: list = field(default_factory=list)
    gpu_compute: bool = False  # VulkanRenderer sets True
    push_constants: bytes = b""
    viewport: c.SetViewport | None = None
    fences: set[int] = field(default_factory=set)
    last_pass: c.BeginRenderPass | None = None
    last_draw: c.Draw | c.DrawIndexed | None = None
    frames: int = 0
    # Non-fatal degradations (unsupported texture format, truncated
    # mip chain, software MRT, ...). One bad resource must not kill
    # the session; it is recorded here and rendered degraded instead.
    degraded: list = field(default_factory=list)

    def note_degraded(self, reason: str) -> None:
        if reason not in self.degraded:
            self.degraded.append(reason)

    def ensure_null_resources(self) -> None:
        """Provision the null-descriptor dummies (magenta 1x1 texture,
        zero buffer). Idempotent: the ICD also transfers them once
        per connection, and a reconnect or an old ICD that still
        sends resource 0 must not fail validation."""
        if c.NULL_TEXTURE_HANDLE not in self.texture_data:
            self.textures[c.NULL_TEXTURE_HANDLE] = c.CreateTexture(
                c.NULL_TEXTURE_HANDLE, 1, 1, 1, 1)
            self.texture_data[c.NULL_TEXTURE_HANDLE] = c.NULL_TEXTURE_RGBA
        if c.NULL_BUFFER_HANDLE not in self.buffers:
            self.sizes[c.NULL_BUFFER_HANDLE] = c.NULL_BUFFER_SIZE
            self.buffers[c.NULL_BUFFER_HANDLE] = bytes(c.NULL_BUFFER_SIZE)

    # -- transfer execution (outside a pass, submit order) ----------
    def _write_buffer(self, handle, offset, data, what):
        old = self.buffers.get(handle)
        if old is None or offset < 0 or offset + len(data) > len(old):
            self.note_degraded(
                f"{what}: buffer {handle:#x} missing or range "
                f"[{offset}, {offset + len(data)}) out of bounds; skipped")
            return
        self.buffers[handle] = old[:offset] + data + old[offset + len(data):]

    def _transfer(self, cmd) -> None:
        if isinstance(cmd, c.CopyBufferData):
            src = self.buffers.get(cmd.src)
            for src_off, dst_off, size in cmd.regions:
                if src is None or src_off + size > len(src):
                    self.note_degraded(
                        f"CopyBuffer: source {cmd.src:#x} missing or "
                        "region out of bounds; region skipped")
                    continue
                # Snapshot per region so overlapping self-copies use
                # pre-region bytes for that region.
                self._write_buffer(cmd.dst, dst_off,
                                   src[src_off:src_off + size], "CopyBuffer")
                src = self.buffers.get(cmd.src)
        elif isinstance(cmd, c.FillBufferData):
            old = self.buffers.get(cmd.buffer)
            size = cmd.size
            if old is not None and size == c.WHOLE_RANGE:
                size = len(old) - cmd.offset
            if old is None or size < 0:
                self.note_degraded(
                    f"FillBuffer: buffer {cmd.buffer:#x} missing; skipped")
                return
            pattern = cmd.data.to_bytes(4, "little")
            data = (pattern * (size // 4 + 1))[:size]
            self._write_buffer(cmd.buffer, cmd.offset, data, "FillBuffer")
        elif isinstance(cmd, c.WriteBufferData):
            self._write_buffer(cmd.buffer, cmd.offset, cmd.data,
                               "UpdateBuffer")
        elif isinstance(cmd, c.ClearTextureData):
            desc = self.textures.get(cmd.texture)
            data = self.texture_data.get(cmd.texture)
            fmt = texture_formats.get(desc.format_code) if desc else None
            if desc is None or data is None or fmt is None \
                    or fmt.bytes_per_pixel != 4:
                self.note_degraded(
                    f"ClearColorImage: texture {cmd.texture:#x} not a "
                    "transferred RGBA/BGRA8 texture; clear skipped")
                return
            px = [max(0, min(255, round(v * 255))) for v in
                  (cmd.red, cmd.green, cmd.blue, cmd.alpha)]
            if desc.format_code in (2, 5):  # BGRA order
                px[0], px[2] = px[2], px[0]
            self.texture_data[cmd.texture] = bytes(px) * (len(data) // 4)
        elif isinstance(cmd, c.CopyTextureData):
            src, dst = self.textures.get(cmd.src), self.textures.get(cmd.dst)
            data = self.texture_data.get(cmd.src)
            if src is None or dst is None or data is None \
                    or (src.width, src.height, src.format_code) != \
                    (dst.width, dst.height, dst.format_code) \
                    or (cmd.width and (cmd.width, cmd.height) !=
                        (src.width, src.height)):
                self.note_degraded(
                    f"CopyImage: {cmd.src:#x} -> {cmd.dst:#x} not a "
                    "same-size/format transferred pair; skipped")
                return
            self.texture_data[cmd.dst] = data
        elif isinstance(cmd, c.CopyTextureToBufferData):
            desc = self.textures.get(cmd.texture)
            data = self.texture_data.get(cmd.texture)
            if desc is not None and cmd.width and \
                    (cmd.width, cmd.height) != (desc.width, desc.height):
                data = None
            if data is None:
                self.note_degraded(
                    f"CopyImageToBuffer: texture {cmd.texture:#x} not "
                    "transferred; skipped")
                return
            self._write_buffer(cmd.buffer, cmd.offset, data,
                               "CopyImageToBuffer")

    def _bind_descriptor_sets_generic(self, cmd) -> None:
        if cmd.bind_point not in (0, 1):
            self.note_degraded(
                f"descriptor bind point {cmd.bind_point} unsupported; "
                "bind skipped")
            return
        resolved, missing = c.resolve_descriptor_sets(
            self.descriptor_sets, cmd.first, cmd.sets,
            cmd.dynamic_offsets)
        for index in missing:
            self.note_degraded(
                f"descriptor set index {index} (bind point "
                f"{cmd.bind_point}) never defined; dummy substitution")
        for index, entries in resolved.items():
            if index >= c.MAX_DESCRIPTOR_SETS:
                self.note_degraded(
                    f"descriptor set index {index} exceeds "
                    f"maxBoundDescriptorSets={c.MAX_DESCRIPTOR_SETS}; "
                    "set dropped")
                continue
            self.bound_descriptor_sets[(cmd.bind_point, index)] = entries

    def _record_dispatch(self, groups, indirect=None) -> None:
        """Record one compute dispatch as a job (GPU renderer runs
        it; other renderers degrade). Never raises: missing pipeline
        or indirect buffer is a logged skip."""
        handle = self.bound_compute_pipeline
        pipeline = self.compute_pipelines.get(handle) \
            if handle is not None else None
        if pipeline is None:
            self.note_degraded(
                "compute dispatch without a transferred compute "
                "pipeline; dispatch skipped")
            return
        if pipeline.flags & c.COMPUTE_PIPELINE_SPECIALIZATION:
            self.note_degraded(
                "compute pipeline uses specialization constants "
                "(not transferred); dispatch skipped")
            return
        if indirect is not None:
            data = self.buffers.get(indirect[0])
            if data is None or indirect[1] + 12 > len(data):
                self.note_degraded(
                    "dispatch-indirect argument buffer missing/short; "
                    "dispatch skipped")
                return
        sets = {index: entries for (point, index), entries
                in self.bound_descriptor_sets.items() if point == 1}
        buffers, textures = {}, {}
        for entries in sets.values():
            for e in entries:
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
        if indirect is not None:
            buffers[indirect[0]] = self.buffers[indirect[0]]
        self.compute_jobs.append({
            "pipeline": pipeline,
            "spirv": self.shaders.get(pipeline.shader, b""),
            "entry": pipeline.entry or b"main",
            "layouts": tuple(
                tuple((b.binding, b.descriptor_type, b.count,
                       b.stage_flags) for b in bindings)
                for bindings in pipeline.layouts),
            "sets": {index: tuple(
                (e.binding, e.descriptor_type, e.element, e.resource,
                 e.offset, e.range, e.sampler, e.dynamic_offset)
                for e in entries) for index, entries in sets.items()},
            "buffers": buffers, "textures": textures,
            "push_constants": self.push_constants,
            "groups": groups, "indirect": indirect})
        self.compute_dispatches += 1
        if not self.gpu_compute:
            self.note_degraded(
                "compute dispatch recorded but not executed "
                "(no GPU renderer); storage writes do not happen")

    def upload(self, payload: bytes) -> None:
        require(len(payload) > CHUNK.size, "empty or short upload")
        key, offset = CHUNK.unpack_from(payload)
        data = self.uploads.setdefault(key, bytearray())
        require(offset == len(data), "noncontiguous upload")
        data.extend(payload[CHUNK.size:])

    def execute(self, batch: list[c.Command]) -> bool:
        """Accept resource setup or a complete single-pass frame."""
        self.ensure_null_resources()
        self.compute_jobs = []
        resources = (self.sizes, self.textures, self.shaders, self.pipelines,
                     self.compute_pipelines)
        pipeline = vertex = index_data = None
        bound_texture = bound_uniform = None
        index_size = 0
        presented = False
        active = ended = False
        for cmd in batch:
            if isinstance(cmd, c.SignalFence):
                self.fences.add(cmd.fence_id)
                continue
            require(not presented, "command after present")
            if isinstance(cmd, c.Present):
                require(ended, "misplaced present")
                presented = True
                continue
            require(not ended, "expected present")
            if isinstance(cmd, (c.CreateBuffer, c.CreateTexture, c.CreateShaderModule,
                                c.CreatePipeline, c.CreateGraphicsPipeline,
                                c.CreateComputePipeline)):
                # The reserved null-descriptor dummies are auto-
                # provisioned above; the ICD transferring them (once
                # per connection, possibly after a reconnect) is an
                # idempotent redefinition, not a duplicate.
                if cmd.handle not in (c.NULL_TEXTURE_HANDLE,
                                      c.NULL_BUFFER_HANDLE):
                    require(all(cmd.handle not in table for table in resources),
                            "duplicate resource handle")
            if isinstance(cmd, c.SetViewport):
                self.viewport = cmd
            elif isinstance(cmd, c.BeginRenderPass):
                require(not active, "nested pass")
                active = True
                self.last_pass = cmd
            elif active:
                if isinstance(cmd, c.BindPipeline):
                    pipeline = self.pipelines.get(cmd.pipeline)
                    require(pipeline is not None, "unknown pipeline")
                elif isinstance(cmd, c.BindVertexBuffer):
                    data = self.buffers.get(cmd.buffer)
                    require(data is not None and 0 <= cmd.offset <= len(data),
                            "missing vertex data")
                    vertex = data[cmd.offset:]
                elif isinstance(cmd, c.BindTexture):
                    require(cmd.texture in self.texture_data,
                            "missing texture data")
                    bound_texture = cmd.texture
                elif isinstance(cmd, c.BindUniformBuffer):
                    data = self.buffers.get(cmd.buffer)
                    require(data is not None and len(data) >= 64,
                            "missing/short uniform buffer")
                    bound_uniform = cmd.buffer
                elif isinstance(cmd, c.BindUniformBufferRange):
                    data = self.buffers.get(cmd.buffer)
                    ok = (data is not None and 0 <= cmd.offset
                          and cmd.offset + 64 <= len(data)
                          and (cmd.range in (0, c.WHOLE_RANGE)
                               or cmd.offset + cmd.range <= len(data)))
                    require(ok, "missing/short uniform buffer range")
                    bound_uniform = cmd.buffer
                elif isinstance(cmd, c.BindIndexBuffer):
                    index_size = cmd.index_type_code
                    require(index_size in (2, 4), "invalid index size")
                    data = self.buffers.get(cmd.buffer)
                    require(data is not None and 0 <= cmd.offset <= len(data),
                            "missing index data")
                    index_data = data[cmd.offset:]
                elif isinstance(cmd, (c.Draw, c.DrawIndexed,
                                      c.DrawIndirectData)):
                    if pipeline is None or vertex is None:
                        raise ProtocolError("missing bindings")
                    flags = getattr(pipeline, "flags", 0)
                    # Unbound descriptor reference (never written, or
                    # the set was never bound): degrade to the null
                    # dummies (magenta texture / zero uniform) like a
                    # null-descriptor read instead of killing the
                    # frame. Renderers apply the same substitution.
                    if flags & c.PIPELINE_TEXTURED and bound_texture is None:
                        self.note_degraded(
                            "textured pipeline without bound texture: "
                            "null-descriptor magenta substitution")
                        bound_texture = c.NULL_TEXTURE_HANDLE
                    if flags & c.PIPELINE_UNIFORM_MVP and bound_uniform is None:
                        self.note_degraded(
                            "uniform pipeline without bound buffer: "
                            "null-descriptor zero substitution")
                        bound_uniform = c.NULL_BUFFER_HANDLE
                    if isinstance(cmd, c.DrawIndirectData):
                        draws = c.expand_indirect(self.buffers, cmd)
                        if draws is None:
                            self.note_degraded(
                                "indirect draw argument buffer missing "
                                "or short; draw skipped")
                            draws = []
                    else:
                        draws = [cmd]
                    for draw in draws:
                        if isinstance(draw, c.DrawIndexed):
                            if index_data is None:
                                raise ProtocolError("missing index binding")
                            end = (draw.first_index + draw.index_count) \
                                * index_size
                            require(end <= len(index_data),
                                    "draw exceeds index buffer")
                        else:
                            end = (draw.first_vertex + draw.vertex_count) \
                                * pipeline.stride
                            require(end <= len(vertex),
                                    "draw exceeds buffer")
                        self.last_draw = draw
                elif isinstance(cmd, c.BindDescriptorSetsGeneric):
                    self._bind_descriptor_sets_generic(cmd)
                elif isinstance(cmd, (c.DispatchCompute,
                                      c.DispatchIndirectCompute,
                                      c.BindComputePipeline)):
                    self.note_degraded(
                        "compute command inside render pass; skipped")
                elif isinstance(cmd, c.SetStencilState):
                    require(cmd.enable in (0, 1), "bad stencil enable")
                    require(0 <= cmd.compare_op <= 7, "bad stencil compare op")
                    require(all(0 <= op <= 7 for op in
                                (cmd.fail_op, cmd.depth_fail_op, cmd.pass_op)),
                            "bad stencil op")
                    require(all(0 <= v <= 0xFF for v in
                                (cmd.reference, cmd.compare_mask,
                                 cmd.write_mask)),
                            "stencil value out of byte range")
                elif isinstance(cmd, c.SetColorAttachmentCount):
                    require(1 <= cmd.count <= 8,
                            "color attachment count out of range 1..8")
                elif isinstance(cmd, c.SetPushConstants):
                    if len(cmd.data) > c.PUSH_CONSTANTS_SIZE:
                        self.note_degraded(
                            f"push constants {len(cmd.data)} bytes exceed "
                            f"{c.PUSH_CONSTANTS_SIZE}; truncated")
                    self.push_constants = cmd.data[:c.PUSH_CONSTANTS_SIZE]
                elif isinstance(cmd, c.EndRenderPass):
                    active, ended = False, True
                else:
                    raise ProtocolError("unexpected command in pass")
            elif isinstance(cmd, c.BindDescriptorSetsGeneric):
                self._bind_descriptor_sets_generic(cmd)
            elif isinstance(cmd, c.BindComputePipeline):
                if cmd.pipeline in self.compute_pipelines:
                    self.bound_compute_pipeline = cmd.pipeline
                else:
                    self.bound_compute_pipeline = None
                    self.note_degraded(
                        f"compute pipeline {cmd.pipeline:#x} never "
                        "transferred; bind degraded")
            elif isinstance(cmd, c.DispatchCompute):
                if cmd.base_x or cmd.base_y or cmd.base_z:
                    self.note_degraded(
                        "DispatchBase base offsets not applied "
                        "(gl_WorkGroupID starts at 0)")
                self._record_dispatch((cmd.x, cmd.y, cmd.z))
            elif isinstance(cmd, c.DispatchIndirectCompute):
                self._record_dispatch((0, 0, 0),
                                      indirect=(cmd.buffer, cmd.offset))
            elif isinstance(cmd, c.CreateComputePipeline):
                spirv = self.shaders.get(cmd.shader)
                if spirv is None or len(spirv) < 20 \
                        or len(spirv) % 4 or spirv[:4] != b"\x03\x02\x23\x07":
                    self.note_degraded(
                        "compute pipeline shader missing/not SPIR-V; "
                        "pipeline not registered")
                else:
                    if len(cmd.layouts) > c.MAX_DESCRIPTOR_SETS:
                        self.note_degraded(
                            f"compute pipeline declares "
                            f"{len(cmd.layouts)} descriptor sets > "
                            f"{c.MAX_DESCRIPTOR_SETS}; extra sets dropped "
                            "at execution")
                    self.compute_pipelines[cmd.handle] = cmd
            elif isinstance(cmd, c.DefinePipelineLayout):
                self.pipeline_layouts[cmd.pipeline] = cmd.layouts
            elif isinstance(cmd, (c.CopyBufferData, c.FillBufferData,
                                  c.WriteBufferData, c.ClearTextureData,
                                  c.CopyTextureData,
                                  c.CopyTextureToBufferData)):
                self._transfer(cmd)
            elif isinstance(cmd, c.SetPushConstants):
                # Push constants set before the pass (root constants
                # are typically set outside BeginRenderPass in DX12).
                if len(cmd.data) > c.PUSH_CONSTANTS_SIZE:
                    self.note_degraded(
                        f"push constants {len(cmd.data)} bytes exceed "
                        f"{c.PUSH_CONSTANTS_SIZE}; truncated")
                self.push_constants = cmd.data[:c.PUSH_CONSTANTS_SIZE]
            elif isinstance(cmd, c.DefineDescriptorSet):
                seen = set()
                for entry in cmd.bindings:
                    require((entry.binding, entry.element) not in seen,
                            "duplicate descriptor binding")
                    seen.add((entry.binding, entry.element))
                    # Unknown/extension descriptor types are stored
                    # inertly; translate skips them. Known types are
                    # validated against uploaded resources below.
                    if not entry.resource:
                        continue  # null / sampler-only entry
                    if entry.resource in (c.NULL_TEXTURE_HANDLE,
                                          c.NULL_BUFFER_HANDLE):
                        continue  # dummy; translate clamps offset/range
                    if entry.descriptor_type in (1, 2, 3, 10):
                        require(entry.resource in self.texture_data,
                                "descriptor image not uploaded")
                    elif entry.descriptor_type in (4, 5, 6, 7, 8, 9):
                        data = self.buffers.get(entry.resource)
                        require(data is not None, "descriptor buffer missing")
                        require(0 <= entry.offset <= len(data),
                                "descriptor offset out of range")
                        require(entry.range in (0, c.WHOLE_RANGE)
                                or entry.offset + entry.range <= len(data),
                                "descriptor range out of bounds")
                    # Sampler-only and unknown types: nothing to check.
                self.descriptor_sets[cmd.handle] = cmd.bindings
            elif isinstance(cmd, c.CreateBuffer):
                self.sizes[cmd.handle] = cmd.size
            elif isinstance(cmd, c.UploadBufferData):
                data = self.uploads.pop(cmd.upload_id, None)
                if data is None or len(data) != self.sizes.get(cmd.buffer):
                    raise ProtocolError("missing or wrong size upload")
                self.buffers[cmd.buffer] = bytes(data)
            elif isinstance(cmd, c.UpdateBufferData):
                data = self.uploads.pop(cmd.upload_id, None)
                old = self.buffers.get(cmd.buffer)
                if data is None or old is None:
                    raise ProtocolError("missing upload or buffer data")
                end = cmd.offset + len(data)
                require(0 <= cmd.offset and end <= len(old), "update exceeds buffer")
                self.buffers[cmd.buffer] = old[:cmd.offset] + data + old[end:]
            elif isinstance(cmd, c.CreateTexture):
                require(cmd.width > 0 and cmd.height > 0, "invalid texture dimensions")
                require(cmd.mip_levels >= 1, "invalid mip count")
                if texture_formats.get(cmd.format_code) is None:
                    self.note_degraded(
                        f"unknown texture format_code {cmd.format_code}: "
                        "checkerboard substitution")
                if cmd.mip_levels > 1:
                    # Only the base level is transferred/rendered.
                    self.note_degraded(
                        f"texture mip_levels={cmd.mip_levels}: "
                        "base level only")
                self.textures[cmd.handle] = cmd
            elif isinstance(cmd, c.UploadTextureData):
                texture = self.textures.get(cmd.texture)
                data = self.uploads.pop(cmd.upload_id, None)
                if texture is None or data is None:
                    raise ProtocolError("missing texture or upload")
                size = texture_formats.upload_size(
                    texture.format_code, texture.width, texture.height)
                if size is not None:
                    require(len(data) == size, "wrong texture upload size")
                # Unknown format: accept whatever arrived; renderers
                # substitute a checkerboard instead of failing.
                self.texture_data[cmd.texture] = bytes(data)
            elif isinstance(cmd, c.DestroyResource):
                require(any(cmd.handle in table for table in resources), "unknown resource")
                for table in (*resources, self.buffers, self.texture_data):
                    table.pop(cmd.handle, None)
                self.descriptor_sets.pop(cmd.handle, None)
                self.pipeline_layouts.pop(cmd.handle, None)
                if self.bound_compute_pipeline == cmd.handle:
                    self.bound_compute_pipeline = None
            elif isinstance(cmd, c.CreateShaderModule):
                self.shaders[cmd.handle] = cmd.spirv
            elif isinstance(cmd, c.CreatePipeline):
                require(cmd.shader in self.shaders and cmd.stride > 0, "bad pipeline")
                self.pipelines[cmd.handle] = cmd
            elif isinstance(cmd, c.CreateGraphicsPipeline):
                require(cmd.stride > 0, "bad pipeline stride")
                require(not cmd.flags & ~c.PIPELINE_FLAGS_ALL,
                        "unknown pipeline flags")
                minimum = 12 if cmd.flags & c.PIPELINE_DEPTH else 8
                if cmd.flags & c.PIPELINE_TEXTURED:
                    minimum += 8
                require(cmd.stride >= minimum, "stride too small for vertex layout")
                for handle in (cmd.vertex_shader, cmd.fragment_shader):
                    spirv = self.shaders.get(handle)
                    require(spirv is not None, "unknown shader module")
                    require(len(spirv) >= 20 and len(spirv) % 4 == 0
                            and spirv[:4] == b"\x03\x02\x23\x07",
                            "shader is not SPIR-V")
                self.pipelines[cmd.handle] = cmd
            else:
                raise ProtocolError("expected setup or begin pass")
        require(not active and ended == presented, "incomplete frame")
        if presented:
            self.frames += 1
        return presented


def serve(link: Transport, renderer: NullRenderer | None = None,
          capabilities: Capabilities = Capabilities()) -> None:
    """Own one connection until shutdown, disconnect, or fatal protocol error."""
    renderer = renderer or NullRenderer()
    seq = 0
    try:
        hello = link.recv_message()
        seq = hello.sequence
        require(hello.kind == Type.HELLO, "expected HELLO")
        caps = capabilities.negotiate(Capabilities.decode(hello.payload))
        link.send_message(Message(Type.HELLO_ACK, seq, caps.encode()))
        while True:
            msg = link.recv_message()
            seq = msg.sequence
            require(len(msg.payload) <= caps.max_payload, "payload exceeds agreement")
            if msg.kind == Type.SHUTDOWN and not msg.payload:
                return
            if msg.kind == Type.PING:
                require(len(msg.payload) >= COUNTER.size, "missing timestamp")
                link.send_message(Message(Type.PONG, seq, msg.payload))
            elif msg.kind in (Type.BUFFER_UPLOAD, Type.TEXTURE_UPLOAD):
                renderer.upload(msg.payload)
            elif msg.kind in (Type.COMMAND_BATCH, Type.VK_SUBMIT):
                if msg.kind == Type.VK_SUBMIT:
                    # The ICD waits once per submit containing a pass end.
                    # A transfer-only submit executes without a reply;
                    # no batches at all means nothing to execute.
                    batches = vk_commands.translate(
                        vk_commands.decode_submit(msg.payload),
                        getattr(renderer, "descriptor_sets", None))
                    if not batches:
                        continue
                else:
                    batches = [c.decode_batch(msg.payload)]
                presented = False
                try:
                    for batch in batches:
                        if renderer.execute(batch):
                            presented = True
                except ProtocolError:
                    raise
                except Exception as error:
                    # GPU/renderer failure: report, do not kill session.
                    link.send_message(Message(
                        Type.ERROR, seq, str(error).encode(errors="replace")[:256]))
                    continue
                if presented:
                    # execute() returns only after GPU completion
                    # (fence wait), so this ack means frame done.
                    link.send_message(Message(Type.PRESENT, seq, COUNTER.pack(renderer.frames)))
                    callback = getattr(renderer, "on_present", None)
                    if callback is not None:
                        try:
                            callback(renderer)
                        except Exception:
                            # PRESENT already sent. Never send a second reply.
                            logging.getLogger(__name__).exception("on_present failed")
                # Only COMMAND_BATCH can carry fences, and it has one batch.
                for cmd in batches[0]:
                    if isinstance(cmd, c.SignalFence):
                        link.send_message(Message(Type.FENCE_SIGNALED, seq,
                                                  COUNTER.pack(cmd.fence_id)))
            else:
                raise ProtocolError(f"unsupported {msg.kind.name}")
    except ProtocolError as error:
        try:
            link.send_message(Message(Type.ERROR, seq, str(error).encode(errors="replace")[:256]))
        except OSError:
            pass
    except (EOFError, OSError):
        pass
    finally:
        close = getattr(renderer, "close", None)
        if close is not None:
            close()
        link.close()
