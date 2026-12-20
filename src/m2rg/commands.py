"""A batch is a sequence of opcode/length/body records. Handles are uint64."""
from __future__ import annotations

from dataclasses import astuple, dataclass
from struct import Struct
from typing import Iterable

from .protocol import ProtocolError


class Command:
    """Base for the closed wire command set."""


@dataclass(frozen=True)
class CreateBuffer(Command):
    handle: int
    size: int


@dataclass(frozen=True)
class UploadBufferData(Command):
    buffer: int
    upload_id: int


@dataclass(frozen=True)
class CreateShaderModule(Command):
    handle: int
    spirv: bytes


@dataclass(frozen=True)
class CreatePipeline(Command):
    handle: int
    shader: int
    stride: int


@dataclass(frozen=True)
class BeginRenderPass(Command):
    red: float
    green: float
    blue: float
    alpha: float


@dataclass(frozen=True)
class BindPipeline(Command):
    pipeline: int


@dataclass(frozen=True)
class BindVertexBuffer(Command):
    buffer: int
    offset: int = 0


@dataclass(frozen=True)
class Draw(Command):
    vertex_count: int
    first_vertex: int = 0
    instance_count: int = 1
    first_instance: int = 0


@dataclass(frozen=True)
class EndRenderPass(Command):
    pass


@dataclass(frozen=True)
class Present(Command):
    pass


@dataclass(frozen=True)
class CreateTexture(Command):
    handle: int
    width: int
    height: int
    format_code: int
    mip_levels: int


@dataclass(frozen=True)
class UploadTextureData(Command):
    texture: int
    upload_id: int


@dataclass(frozen=True)
class UpdateBufferData(Command):
    buffer: int
    upload_id: int
    offset: int


@dataclass(frozen=True)
class DestroyResource(Command):
    handle: int


@dataclass(frozen=True)
class BindIndexBuffer(Command):
    buffer: int
    index_type_code: int
    offset: int = 0


@dataclass(frozen=True)
class DrawIndexed(Command):
    index_count: int
    first_index: int
    vertex_offset: int
    instance_count: int = 1
    first_instance: int = 0


@dataclass(frozen=True)
class SetViewport(Command):
    x: float
    y: float
    width: float
    height: float


@dataclass(frozen=True)
class SignalFence(Command):
    fence_id: int


# Phase 3: real graphics pipeline with separate vertex/fragment
# SPIR-V modules. flags: PIPELINE_TEXTURED (vertex stride carries
# pos2+uv2, fragment samples BindTexture at set0/binding1) and
# PIPELINE_UNIFORM_MVP (mat4 constant buffer at set0/binding0,
# bound with BindUniformBuffer, updated via UpdateBufferData).
PIPELINE_TEXTURED = 1
PIPELINE_UNIFORM_MVP = 2
PIPELINE_DEPTH = 4  # pos3 (NDC z in [0, 1]), optional uv2 at byte 12
PIPELINE_MSAA4 = 8  # 4x multisampling + resolve to the presented image
# All pipeline flag bits the receiver understands. Unknown bits are a
# protocol error at CreateGraphicsPipeline time (sender/receiver skew),
# unlike unsupported texture formats, which degrade per-texture.
PIPELINE_FLAGS_ALL = (PIPELINE_TEXTURED | PIPELINE_UNIFORM_MVP
                      | PIPELINE_DEPTH | PIPELINE_MSAA4)


@dataclass(frozen=True)
class CreateGraphicsPipeline(Command):
    handle: int
    vertex_shader: int
    fragment_shader: int
    stride: int
    flags: int = 0


@dataclass(frozen=True)
class BindTexture(Command):
    texture: int


@dataclass(frozen=True)
class BindUniformBuffer(Command):
    buffer: int


@dataclass(frozen=True)
class BindUniformBufferRange(Command):
    """Uniform buffer at a byte offset (descriptor offset plus any
    dynamic offset). range is the descriptor range; WHOLE_RANGE means
    to the end of the buffer. Only the first 64 bytes (mat4 MVP) are
    consumed by the current renderers."""
    buffer: int
    offset: int
    range: int = 0


WHOLE_RANGE = (1 << 64) - 1  # VK_WHOLE_SIZE

# Null-descriptor substitution (MoltenVK on M2 reports
# nullDescriptor=False, but DXVK/VKD3D write null descriptors for
# unbound CBV/SRV/UAV slots and descriptor-heap initialization).
# The ICD rewrites a null descriptor write to one of these reserved
# handles and transfers the dummy resource once per connection; the
# receiver also auto-provisions them so an old ICD (resource 0) or a
# reconnect cannot fail validation. The handles cannot collide with
# ICD handles, whose top 16 bits are a small object-kind tag.
# Semantics: sampled texture reads magenta (visible, never silent),
# buffer reads return zeros. Writes to the dummy are discarded by
# construction (nothing reads them back as real data).
NULL_TEXTURE_HANDLE = 0x4E554C4C00000001  # "NULL" + 1
NULL_BUFFER_HANDLE = 0x4E554C4C00000002   # "NULL" + 2
NULL_TEXTURE_RGBA = bytes((255, 0, 255, 255))
NULL_BUFFER_SIZE = 256
# Push-constant block the receiver offers (DXVK requires 256; the
# Mac Vulkan pipeline layout declares exactly this range).
PUSH_CONSTANTS_SIZE = 256


@dataclass(frozen=True)
class DescriptorBinding:
    """One resolved descriptor-set entry. resource is already resolved
    by the sender: image handle for image types (not the image view),
    buffer handle for buffer/texel types, a NULL_*_HANDLE dummy for
    null-descriptor writes, 0 for sampler-only entries (or null
    entries from a sender without substitution).
    descriptor_type is the VkDescriptorType value."""
    binding: int
    descriptor_type: int
    element: int = 0
    # 0 only for sampler-only entries and for null entries from a
    # sender without substitution; translate() maps those to the
    # NULL_*_HANDLE dummies above.
    resource: int = 0
    offset: int = 0
    range: int = 0
    sampler: int = 0


@dataclass(frozen=True)
class DefineDescriptorSet(Command):
    """Replace the receiver's copy of a descriptor set's contents.

    Sent as setup (COMMAND_BATCH) before a VK_SUBMIT that binds the
    set, so vk_commands.translate can turn BindDescriptorSets into
    BindTexture/BindUniformBufferRange. Redefinition replaces the
    previous contents wholesale."""
    handle: int
    bindings: tuple[DescriptorBinding, ...] = ()


@dataclass(frozen=True)
class SetStencilState(Command):
    """Stencil state for subsequent draws in this pass.

    Values are the Vulkan enums: compare_op is VkCompareOp
    (0=never .. 7=always), fail/depth_fail/pass are VkStencilOp
    (0=keep, 1=zero, 2=replace, 3=increment-and-clamp,
    4=decrement-and-clamp, 5=invert, 6=increment-and-wrap,
    7=decrement-and-wrap). Front and back faces share the state.
    Stencil is cleared to 0 at BeginRenderPass. Enabling stencil
    also enables the depth attachment (depth+stencil target) even
    without PIPELINE_DEPTH vertex z.
    """
    enable: int = 0
    compare_op: int = 7
    reference: int = 0
    compare_mask: int = 0xFF
    write_mask: int = 0xFF
    fail_op: int = 0
    depth_fail_op: int = 0
    pass_op: int = 0


@dataclass(frozen=True)
class SetColorAttachmentCount(Command):
    """Multiple render targets: total color attachments (1..8).

    Attachment 0 is the presented/read-back image. Secondary
    attachments are cleared and rendered to on the Vulkan path
    (fragment outputs beyond location 0); the software renderer
    allocates and clears them but cannot evaluate fragment outputs,
    so they stay at clear color there (recorded as a degradation).
    """
    count: int = 1


# Transfer commands (DX12 CopyResource / ClearUnorderedAccessView
# equivalents as VKD3D emits them: vkCmdCopyBuffer, vkCmdFillBuffer,
# vkCmdUpdateBuffer, vkCmdClearColorImage, vkCmdCopyImage,
# vkCmdCopyImageToBuffer). These run outside a render pass, in
# submit order, against the receiver's resource tables; a missing
# or out-of-range resource degrades (recorded) instead of failing
# the session, matching the unknown-format policy.
@dataclass(frozen=True)
class CopyBufferData(Command):
    src: int
    dst: int
    regions: tuple = ()  # (src_offset, dst_offset, size) triples


@dataclass(frozen=True)
class FillBufferData(Command):
    buffer: int
    offset: int
    size: int  # WHOLE_RANGE = to the end of the buffer
    data: int  # u32 pattern, little-endian repeated


@dataclass(frozen=True)
class WriteBufferData(Command):
    buffer: int
    offset: int
    data: bytes = b""


@dataclass(frozen=True)
class ClearTextureData(Command):
    texture: int
    red: float
    green: float
    blue: float
    alpha: float


@dataclass(frozen=True)
class CopyTextureData(Command):
    """Whole-texture copy; only same size/format pairs execute.
    width/height are the copy extent (0 = whole texture); a partial
    extent degrades instead of copying the wrong region."""
    src: int
    dst: int
    width: int = 0
    height: int = 0


@dataclass(frozen=True)
class CopyTextureToBufferData(Command):
    """Whole texture (tightly packed base mip) into a buffer.
    width/height as in CopyTextureData."""
    texture: int
    buffer: int
    offset: int = 0
    width: int = 0
    height: int = 0


@dataclass(frozen=True)
class SetPushConstants(Command):
    """Push-constant block contents (DX12 root constants).

    data is the accumulated block from byte 0; only the first
    PUSH_CONSTANTS_SIZE bytes are offered to shaders."""
    data: bytes = b""


# --- Compute + generic multi-descriptor-set model -------------------
# Descriptor types (VkDescriptorType): 0 sampler, 1 combined image
# sampler, 2 sampled image, 3 storage image, 4 uniform texel buffer,
# 5 storage texel buffer, 6 uniform buffer, 7 storage buffer,
# 8 uniform buffer dynamic, 9 storage buffer dynamic,
# 10 input attachment.
DESCRIPTOR_IMAGE_TYPES = (1, 2, 3, 10)
DESCRIPTOR_BUFFER_TYPES = (4, 5, 6, 7, 8, 9)
DESCRIPTOR_DYNAMIC_TYPES = (8, 9)
DESCRIPTOR_STORAGE_TYPES = (3, 5, 7, 9)
MAX_DESCRIPTOR_SETS = 8  # measured M2/MoltenVK maxBoundDescriptorSets

# CreateComputePipeline flags.
COMPUTE_PIPELINE_SPECIALIZATION = 1  # spec constants present, not transferred


@dataclass(frozen=True)
class DescriptorLayoutBinding:
    """One VkDescriptorSetLayoutBinding as declared by the sender."""
    binding: int
    descriptor_type: int
    count: int = 1
    stage_flags: int = 0


@dataclass(frozen=True)
class CreateComputePipeline(Command):
    """Compute pipeline: SPIR-V module + entry point + the full
    pipeline-layout descriptor set layouts (tuple per set index).
    layouts may be empty (no descriptors)."""
    handle: int
    shader: int
    entry: bytes = b"main"
    layouts: tuple = ()  # tuple[tuple[DescriptorLayoutBinding, ...], ...]
    flags: int = 0


@dataclass(frozen=True)
class DefinePipelineLayout(Command):
    """Descriptor set layouts for a graphics pipeline handle, sent
    before its CreateGraphicsPipeline so the receiver can build a
    matching multi-set pipeline layout. Keyed by pipeline handle;
    redefinition replaces."""
    pipeline: int
    layouts: tuple = ()


@dataclass(frozen=True)
class BindComputePipeline(Command):
    pipeline: int


@dataclass(frozen=True)
class BindDescriptorSetsGeneric(Command):
    """Bind one or more descriptor sets at first..first+len(sets)-1
    for bind_point 0 (graphics) or 1 (compute). The receiver resolves
    each set against its DefineDescriptorSet contents; undefined sets
    degrade (logged, dummy substitution at execution), never fail."""
    bind_point: int
    first: int
    sets: tuple = ()
    dynamic_offsets: tuple = ()


@dataclass(frozen=True)
class DispatchCompute(Command):
    x: int
    y: int
    z: int
    base_x: int = 0
    base_y: int = 0
    base_z: int = 0


@dataclass(frozen=True)
class DispatchIndirectCompute(Command):
    buffer: int
    offset: int = 0


@dataclass(frozen=True)
class ResolvedBinding:
    """A descriptor entry after set resolution: dynamic_offset is
    kept separate from offset (Vulkan dynamic descriptors apply it
    at bind time); resource 0 has already been substituted with a
    NULL_*_HANDLE dummy where applicable."""
    binding: int
    descriptor_type: int
    element: int = 0
    resource: int = 0
    offset: int = 0
    range: int = 0
    sampler: int = 0
    dynamic_offset: int = 0


def resolve_descriptor_sets(descriptor_sets, first, sets, dynamic_offsets=()):
    """Resolve a BindDescriptorSetsGeneric against defined sets.

    Returns (resolved, missing): resolved maps set index -> tuple of
    ResolvedBinding sorted by (binding, element); missing is the tuple
    of set indices with no DefineDescriptorSet received (caller logs
    and degrades). Dynamic offsets are consumed in Vulkan order:
    sets in bind order, within a set by ascending binding then
    element, dynamic descriptor types only. Null resources (0) are
    substituted with the NULL_*_HANDLE dummies."""
    resolved = {}
    missing = []
    dynamic = iter(dynamic_offsets)
    for i, handle in enumerate(sets):
        entries = descriptor_sets.get(handle)
        if entries is None:
            missing.append(first + i)
            resolved[first + i] = ()
            continue
        out = []
        for entry in sorted(entries, key=lambda e: (e.binding, e.element)):
            dyn = next(dynamic, 0) \
                if entry.descriptor_type in DESCRIPTOR_DYNAMIC_TYPES else 0
            resource = entry.resource
            offset, range_ = entry.offset, entry.range
            if not resource:
                if entry.descriptor_type in DESCRIPTOR_IMAGE_TYPES:
                    resource = NULL_TEXTURE_HANDLE
                elif entry.descriptor_type in DESCRIPTOR_BUFFER_TYPES:
                    resource = NULL_BUFFER_HANDLE
                    offset, range_ = 0, NULL_BUFFER_SIZE
                    dyn = 0
            out.append(ResolvedBinding(
                entry.binding, entry.descriptor_type, entry.element,
                resource, offset, range_, entry.sampler, dyn))
        resolved[first + i] = tuple(out)
    return resolved, tuple(missing)


@dataclass(frozen=True)
class DrawIndirectData(Command):
    """Indirect draw arguments read from a transferred buffer at
    execute time (DX12 ExecuteIndirect). indexed selects
    VkDrawIndexedIndirectCommand (20 bytes) over
    VkDrawIndirectCommand (16 bytes). When counts_buffer is set,
    the draw count is the u32 at counts_offset clamped to
    max_count (vkCmdDraw*IndirectCount; note M2/MoltenVK reports
    drawIndirectCount=False, so this expands on the receiver
    instead of issuing the GPU command)."""
    buffer: int
    offset: int
    count: int
    stride: int
    indexed: int = 0
    counts_buffer: int = 0
    counts_offset: int = 0
    max_count: int = 0


def expand_indirect(buffers, cmd):
    """Expand DrawIndirectData against receiver buffer contents.

    Returns a list of Draw/DrawIndexed, or None when the argument
    (or count) buffer is missing/short -- the caller degrades."""
    import struct as _struct
    data = buffers.get(cmd.buffer)
    if data is None:
        return None
    count = cmd.count
    if cmd.counts_buffer:
        counts = buffers.get(cmd.counts_buffer)
        if counts is None or cmd.counts_offset + 4 > len(counts):
            return None
        count = min(_struct.unpack_from("<I", counts,
                                        cmd.counts_offset)[0],
                    cmd.max_count)
    size = 20 if cmd.indexed else 16
    stride = cmd.stride or size
    draws = []
    for i in range(count):
        at = cmd.offset + i * stride
        if at + size > len(data):
            return None
        if cmd.indexed:
            index_count, instances, first, vertex_offset, first_inst = \
                _struct.unpack_from("<IIIiI", data, at)
            draws.append(DrawIndexed(index_count, first, vertex_offset,
                                     instances, first_inst))
        else:
            vertex_count, instances, first, first_inst = \
                _struct.unpack_from("<IIII", data, at)
            draws.append(Draw(vertex_count, first, instances, first_inst))
    return draws


_RECORD = Struct("!BI")
_LAYOUT = {
    CreateBuffer: (1, Struct("!QQ")),
    UploadBufferData: (2, Struct("!QQ")),
    CreateShaderModule: (3, Struct("!Q")),
    CreatePipeline: (4, Struct("!QQI")),
    BeginRenderPass: (5, Struct("!4d")),
    BindPipeline: (6, Struct("!Q")),
    BindVertexBuffer: (7, Struct("!QQ")),
    Draw: (8, Struct("!IIII")),
    EndRenderPass: (9, Struct("!")),
    Present: (10, Struct("!")),
    CreateTexture: (11, Struct("!QIIII")),
    UploadTextureData: (12, Struct("!QQ")),
    UpdateBufferData: (13, Struct("!QQQ")),
    DestroyResource: (14, Struct("!Q")),
    BindIndexBuffer: (15, Struct("!QIQ")),
    DrawIndexed: (16, Struct("!IIiII")),
    SetViewport: (17, Struct("!4d")),
    SignalFence: (18, Struct("!Q")),
    CreateGraphicsPipeline: (19, Struct("!QQQII")),
    BindTexture: (20, Struct("!Q")),
    BindUniformBuffer: (21, Struct("!Q")),
    DefineDescriptorSet: (22, Struct("!QI")),
    BindUniformBufferRange: (23, Struct("!QQQ")),
    SetStencilState: (24, Struct("!8I")),
    SetColorAttachmentCount: (25, Struct("!I")),
    CopyBufferData: (26, Struct("!QQI")),
    FillBufferData: (27, Struct("!QQQI")),
    WriteBufferData: (28, Struct("!QQ")),
    ClearTextureData: (29, Struct("!Q4d")),
    CopyTextureData: (30, Struct("!QQII")),
    CopyTextureToBufferData: (31, Struct("!QQQII")),
    SetPushConstants: (32, Struct("!")),
    DrawIndirectData: (33, Struct("!QQIIIQQI")),
    CreateComputePipeline: (34, Struct("!QQI")),
    DefinePipelineLayout: (35, Struct("!Q")),
    BindComputePipeline: (36, Struct("!Q")),
    BindDescriptorSetsGeneric: (37, Struct("!II")),
    DispatchCompute: (38, Struct("!IIIIII")),
    DispatchIndirectCompute: (39, Struct("!QQ")),
}
_BINDING = Struct("!IIIQQQQ")  # binding, type, element, resource, offset, range, sampler
_REGION = Struct("!QQQ")  # CopyBufferData src/dst offset + size
_LAYOUT_BINDING = Struct("!IIII")  # binding, type, count, stage_flags
_VARIABLE = (CreateShaderModule, DefineDescriptorSet, CopyBufferData,
             WriteBufferData, SetPushConstants, CreateComputePipeline,
             DefinePipelineLayout, BindDescriptorSetsGeneric)


def _encode_layouts(layouts) -> bytes:
    out = bytearray(Struct("!I").pack(len(layouts)))
    for bindings in layouts:
        out += Struct("!I").pack(len(bindings))
        for b in bindings:
            out += _LAYOUT_BINDING.pack(*astuple(b))
    return bytes(out)


def _decode_layouts(data, pos, end):
    """Returns (layouts, new_pos); raises ProtocolError on truncation."""
    def take(fmt):
        nonlocal pos
        if pos + fmt.size > end:
            raise ProtocolError("truncated pipeline layout")
        values = fmt.unpack_from(data, pos)
        pos += fmt.size
        return values
    count = take(Struct("!I"))[0]
    if count > 64:
        raise ProtocolError("implausible descriptor set count")
    layouts = []
    for _ in range(count):
        n = take(Struct("!I"))[0]
        if n > 4096:
            raise ProtocolError("implausible layout binding count")
        layouts.append(tuple(
            DescriptorLayoutBinding(*take(_LAYOUT_BINDING))
            for _ in range(n)))
    return tuple(layouts), pos
_BY_CODE = {code: (cls, fmt) for cls, (code, fmt) in _LAYOUT.items()}


def encode_batch(commands: Iterable[Command]) -> bytes:
    out = bytearray()
    for cmd in commands:
        code, fmt = _LAYOUT[type(cmd)]
        if isinstance(cmd, CreateShaderModule):
            body = fmt.pack(cmd.handle) + cmd.spirv
        elif isinstance(cmd, DefineDescriptorSet):
            body = fmt.pack(cmd.handle, len(cmd.bindings)) + b"".join(
                _BINDING.pack(*astuple(entry)) for entry in cmd.bindings)
        elif isinstance(cmd, CopyBufferData):
            body = fmt.pack(cmd.src, cmd.dst, len(cmd.regions)) + b"".join(
                _REGION.pack(*region) for region in cmd.regions)
        elif isinstance(cmd, WriteBufferData):
            body = fmt.pack(cmd.buffer, cmd.offset) + cmd.data
        elif isinstance(cmd, SetPushConstants):
            body = cmd.data
        elif isinstance(cmd, CreateComputePipeline):
            body = (fmt.pack(cmd.handle, cmd.shader, cmd.flags)
                    + Struct("!I").pack(len(cmd.entry)) + cmd.entry
                    + _encode_layouts(cmd.layouts))
        elif isinstance(cmd, DefinePipelineLayout):
            body = fmt.pack(cmd.pipeline) + _encode_layouts(cmd.layouts)
        elif isinstance(cmd, BindDescriptorSetsGeneric):
            body = (fmt.pack(cmd.bind_point, cmd.first)
                    + Struct("!I").pack(len(cmd.sets))
                    + b"".join(Struct("!Q").pack(s) for s in cmd.sets)
                    + Struct("!I").pack(len(cmd.dynamic_offsets))
                    + b"".join(Struct("!I").pack(o)
                               for o in cmd.dynamic_offsets))
        else:
            body = fmt.pack(*astuple(cmd))
        out.extend(_RECORD.pack(code, len(body)))
        out.extend(body)
    return bytes(out)


def decode_batch(data: bytes) -> list[Command]:
    result: list[Command] = []
    pos = 0
    while pos < len(data):
        if len(data) - pos < _RECORD.size:
            raise ProtocolError("short command header")
        code, size = _RECORD.unpack_from(data, pos)
        pos += _RECORD.size
        if code not in _BY_CODE or pos + size > len(data):
            raise ProtocolError("unknown or truncated command")
        cls, fmt = _BY_CODE[code]
        if size < fmt.size or (cls not in _VARIABLE and size != fmt.size):
            raise ProtocolError("invalid command size")
        args = fmt.unpack_from(data, pos)
        if cls is CreateShaderModule:
            args += (data[pos + fmt.size:pos + size],)
        elif cls is DefineDescriptorSet:
            handle, count = args
            if size != fmt.size + count * _BINDING.size:
                raise ProtocolError("invalid descriptor set size")
            entries = tuple(
                DescriptorBinding(*_BINDING.unpack_from(
                    data, pos + fmt.size + i * _BINDING.size))
                for i in range(count))
            args = (handle, entries)
        elif cls is CopyBufferData:
            src, dst, count = args
            if size != fmt.size + count * _REGION.size:
                raise ProtocolError("invalid copy region size")
            regions = tuple(
                _REGION.unpack_from(data, pos + fmt.size + i * _REGION.size)
                for i in range(count))
            args = (src, dst, regions)
        elif cls is WriteBufferData:
            args += (data[pos + fmt.size:pos + size],)
        elif cls is SetPushConstants:
            args = (data[pos:pos + size],)
        elif cls is CreateComputePipeline:
            handle, shader, flags = args
            at = pos + fmt.size
            if at + 4 > pos + size:
                raise ProtocolError("truncated compute pipeline")
            entry_len = Struct("!I").unpack_from(data, at)[0]
            at += 4
            if at + entry_len > pos + size:
                raise ProtocolError("truncated compute entry point")
            entry = data[at:at + entry_len]
            layouts, at = _decode_layouts(data, at + entry_len, pos + size)
            if at != pos + size:
                raise ProtocolError("trailing compute pipeline bytes")
            args = (handle, shader, entry, layouts, flags)
        elif cls is DefinePipelineLayout:
            layouts, at = _decode_layouts(data, pos + fmt.size, pos + size)
            if at != pos + size:
                raise ProtocolError("trailing pipeline layout bytes")
            args = (args[0], layouts)
        elif cls is BindDescriptorSetsGeneric:
            bind_point, first = args
            at = pos + fmt.size

            def take(fmt_):
                nonlocal at
                if at + fmt_.size > pos + size:
                    raise ProtocolError("truncated descriptor bind")
                values = fmt_.unpack_from(data, at)
                at += fmt_.size
                return values
            sets = tuple(take(Struct("!Q"))[0]
                         for _ in range(take(Struct("!I"))[0]))
            offsets = tuple(take(Struct("!I"))[0]
                            for _ in range(take(Struct("!I"))[0]))
            if at != pos + size:
                raise ProtocolError("trailing descriptor bind bytes")
            args = (bind_point, first, sets, offsets)
        result.append(cls(*args))
        pos += size
    return result
