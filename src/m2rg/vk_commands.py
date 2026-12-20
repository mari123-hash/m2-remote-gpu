"""Little-endian VK_SUBMIT records inside the network-order M2RG envelope."""
from __future__ import annotations

import logging
import struct
from dataclasses import dataclass, fields
from typing import Iterable

from . import commands as c
from .protocol import ProtocolError

Viewport = tuple[float, float, float, float, float, float]
Scissor = tuple[int, int, int, int]
Region = tuple[int, int, int]
ImageRange = tuple[int, int, int, int, int]


@dataclass(frozen=True)
class Attachment:
    image_view: int
    image_layout: int
    resolve_mode: int
    resolve_image_view: int
    resolve_image_layout: int
    load_op: int
    store_op: int
    clear: tuple[float, float, float, float]


class Record:
    """A Vulkan command recorded by the ICD."""


@dataclass(frozen=True)
class BeginRenderPass(Record):
    clear_r: float
    clear_g: float
    clear_b: float
    clear_a: float
    area_x: int
    area_y: int
    area_w: int
    area_h: int


@dataclass(frozen=True)
class EndRenderPass(Record):
    pass


@dataclass(frozen=True)
class BindPipeline(Record):
    pipeline: int
    bind_point: int


@dataclass(frozen=True)
class BindVertexBuffers(Record):
    first: int
    handles: tuple[int, ...]
    offsets: tuple[int, ...]


@dataclass(frozen=True)
class BindIndexBuffer(Record):
    buffer: int
    offset: int
    index_type: int


@dataclass(frozen=True)
class Draw(Record):
    vertex_count: int
    instance_count: int
    first_vertex: int
    first_instance: int


@dataclass(frozen=True)
class DrawIndexed(Record):
    index_count: int
    instance_count: int
    first_index: int
    vertex_offset: int
    first_instance: int


@dataclass(frozen=True)
class SetViewport(Record):
    first: int
    viewports: tuple[Viewport, ...]


@dataclass(frozen=True)
class SetScissor(Record):
    first: int
    scissors: tuple[Scissor, ...]


@dataclass(frozen=True)
class PushConstants(Record):
    layout: int
    stages: int
    offset: int
    data: bytes


@dataclass(frozen=True)
class BindDescriptorSets(Record):
    bind_point: int
    layout: int
    first: int
    sets: tuple[int, ...]
    dynamic_offsets: tuple[int, ...]


@dataclass(frozen=True)
class PipelineBarrier(Record):
    src_stage: int
    dst_stage: int
    flags: int
    memory_count: int
    buffer_count: int
    image_count: int


@dataclass(frozen=True)
class BeginRendering(Record):
    area_x: int
    area_y: int
    area_w: int
    area_h: int
    layer_count: int
    view_mask: int
    colors: tuple[Attachment, ...]
    depth: Attachment | None
    stencil: Attachment | None


@dataclass(frozen=True)
class EndRendering(Record):
    pass


@dataclass(frozen=True)
class CopyBuffer(Record):
    src: int
    dst: int
    regions: tuple[Region, ...]


@dataclass(frozen=True)
class UpdateBuffer(Record):
    buffer: int
    offset: int
    data: bytes


@dataclass(frozen=True)
class FillBuffer(Record):
    buffer: int
    offset: int
    size: int
    data: int


@dataclass(frozen=True)
class Dispatch(Record):
    x: int
    y: int
    z: int


BufferImageRegion = tuple[int, int, int, int, int, int, int,
                          int, int, int, int, int, int]


@dataclass(frozen=True)
class CopyBufferToImage(Record):
    """Recorded so the ICD can track the image's pixel source at submit
    time; the receiver itself only skips it (setup already uploaded
    the texture). Regions are raw VkBufferImageCopy fields."""
    src: int
    dst: int
    dst_layout: int
    regions: tuple[BufferImageRegion, ...]


@dataclass(frozen=True)
class ClearColorImage(Record):
    image: int
    layout: int
    clear_r: float
    clear_g: float
    clear_b: float
    clear_a: float
    ranges: tuple[ImageRange, ...]


@dataclass(frozen=True)
class ClearDepthStencilImage(Record):
    image: int
    layout: int
    depth: float
    stencil: int
    ranges: tuple[ImageRange, ...]


@dataclass(frozen=True)
class ClearAttachments(Record):
    attachments: tuple[tuple[int, ...], ...]
    rects: tuple[tuple[int, ...], ...]


@dataclass(frozen=True)
class CopyImage(Record):
    src: int
    src_layout: int
    dst: int
    dst_layout: int
    regions: tuple[bytes, ...]


@dataclass(frozen=True)
class CopyImageToBuffer(Record):
    src: int
    src_layout: int
    dst: int
    regions: tuple[bytes, ...]


@dataclass(frozen=True)
class BlitImage(Record):
    src: int
    src_layout: int
    dst: int
    dst_layout: int
    regions: tuple[bytes, ...]
    filter: int


@dataclass(frozen=True)
class ResolveImage(Record):
    src: int
    src_layout: int
    dst: int
    dst_layout: int
    regions: tuple[bytes, ...]


@dataclass(frozen=True)
class DrawIndirect(Record):
    buffer: int
    offset: int
    count: int
    stride: int


@dataclass(frozen=True)
class DrawIndexedIndirect(Record):
    buffer: int
    offset: int
    count: int
    stride: int


@dataclass(frozen=True)
class DispatchIndirect(Record):
    buffer: int
    offset: int


@dataclass(frozen=True)
class PipelineBarrier2(Record):
    flags: int
    memory_count: int
    buffer_count: int
    image_count: int


@dataclass(frozen=True)
class NextSubpass(Record):
    contents: int


@dataclass(frozen=True)
class DynamicState(Record):
    """Generic dynamic-state change; state is the ICD local opcode,
    values are four raw u32 words (floats bit-cast)."""
    state: int
    values: tuple[int, int, int, int]


@dataclass(frozen=True)
class ResetQueryPool(Record):
    pool: int
    first: int
    count: int


@dataclass(frozen=True)
class WriteTimestamp(Record):
    stages: int
    pool: int
    query: int


@dataclass(frozen=True)
class BeginQuery(Record):
    pool: int
    index: int
    flags: int


@dataclass(frozen=True)
class EndQuery(Record):
    pool: int
    index: int


@dataclass(frozen=True)
class ExecuteCommands(Record):
    count: int


@dataclass(frozen=True)
class PushDescriptorSet(Record):
    bind_point: int
    layout: int
    set_index: int
    count: int


@dataclass(frozen=True)
class DispatchBase(Record):
    base_x: int
    base_y: int
    base_z: int
    x: int
    y: int
    z: int


@dataclass(frozen=True)
class DrawIndirectCount(Record):
    buffer: int
    offset: int
    counts: int
    count_offset: int
    max_count: int
    stride: int


@dataclass(frozen=True)
class DrawIndexedIndirectCount(Record):
    buffer: int
    offset: int
    counts: int
    count_offset: int
    max_count: int
    stride: int


@dataclass(frozen=True)
class CopyBuffer2(Record):
    src: int
    dst: int
    regions: tuple[bytes, ...]


@dataclass(frozen=True)
class CopyImage2(Record):
    src: int
    src_layout: int
    dst: int
    dst_layout: int
    regions: tuple[bytes, ...]


@dataclass(frozen=True)
class CopyImageToBuffer2(Record):
    src: int
    src_layout: int
    dst: int
    regions: tuple[bytes, ...]


@dataclass(frozen=True)
class BlitImage2(Record):
    src: int
    src_layout: int
    dst: int
    dst_layout: int
    regions: tuple[bytes, ...]
    filter: int


@dataclass(frozen=True)
class ResolveImage2(Record):
    src: int
    src_layout: int
    dst: int
    dst_layout: int
    regions: tuple[bytes, ...]


@dataclass(frozen=True)
class CopyQueryPoolResults(Record):
    pool: int
    first: int
    count: int
    buffer: int
    offset: int
    stride: int
    flags: int


@dataclass(frozen=True)
class EventCommand(Record):
    kind: int  # 0 = set, 1 = reset
    event: int
    stages: int


@dataclass(frozen=True)
class UnknownRecord(Record):
    """An opcode this receiver does not know. Skipped by length and
    logged in translate() instead of failing the whole submit, so a
    newer ICD cannot break initialization/clear/present paths."""
    code: int
    payload: bytes


# Fixed prefix, followed by any counted fields handled below.
_LAYOUT = {
    BeginRenderPass: (1, struct.Struct("<4f4I")),
    EndRenderPass: (2, struct.Struct("<")),
    BindPipeline: (3, struct.Struct("<QI")),
    BindVertexBuffers: (4, struct.Struct("<I")),
    BindIndexBuffer: (5, struct.Struct("<QQI")),
    Draw: (6, struct.Struct("<4I")),
    DrawIndexed: (7, struct.Struct("<3IiI")),
    SetViewport: (8, struct.Struct("<I")),
    SetScissor: (9, struct.Struct("<I")),
    PushConstants: (10, struct.Struct("<QII")),
    BindDescriptorSets: (11, struct.Struct("<IQI")),
    PipelineBarrier: (12, struct.Struct("<6I")),
    BeginRendering: (13, struct.Struct("<6I")),
    EndRendering: (14, struct.Struct("<")),
    CopyBuffer: (15, struct.Struct("<QQ")),
    UpdateBuffer: (16, struct.Struct("<QQ")),
    FillBuffer: (17, struct.Struct("<QQQI")),
    Dispatch: (18, struct.Struct("<III")),
    ClearColorImage: (19, struct.Struct("<QI4f")),
    CopyBufferToImage: (20, struct.Struct("<QQI")),
    ClearDepthStencilImage: (21, struct.Struct("<QIfI")),
    ClearAttachments: (22, struct.Struct("<")),
    CopyImage: (23, struct.Struct("<QIQI")),
    CopyImageToBuffer: (24, struct.Struct("<QIQ")),
    BlitImage: (25, struct.Struct("<QIQI")),
    ResolveImage: (26, struct.Struct("<QIQI")),
    DrawIndirect: (27, struct.Struct("<QQII")),
    DrawIndexedIndirect: (28, struct.Struct("<QQII")),
    DispatchIndirect: (29, struct.Struct("<QQ")),
    PipelineBarrier2: (30, struct.Struct("<4I")),
    NextSubpass: (31, struct.Struct("<I")),
    DynamicState: (32, struct.Struct("<5I")),
    ResetQueryPool: (33, struct.Struct("<QII")),
    WriteTimestamp: (34, struct.Struct("<QQI")),
    BeginQuery: (35, struct.Struct("<QII")),
    EndQuery: (36, struct.Struct("<QI")),
    ExecuteCommands: (37, struct.Struct("<I")),
    PushDescriptorSet: (38, struct.Struct("<IQII")),
    DispatchBase: (39, struct.Struct("<6I")),
    DrawIndirectCount: (40, struct.Struct("<QQQQII")),
    DrawIndexedIndirectCount: (41, struct.Struct("<QQQQII")),
    CopyBuffer2: (42, struct.Struct("<QQ")),
    CopyImage2: (43, struct.Struct("<QIQI")),
    CopyImageToBuffer2: (44, struct.Struct("<QIQ")),
    BlitImage2: (45, struct.Struct("<QIQI")),
    ResolveImage2: (46, struct.Struct("<QIQI")),
    CopyQueryPoolResults: (47, struct.Struct("<QIIQQQI")),
    EventCommand: (48, struct.Struct("<IQQ")),
}
_BY_CODE = {code: (cls, fmt) for cls, (code, fmt) in _LAYOUT.items()}
_HEADER = struct.Struct("<II")
_ATTACHMENT = struct.Struct("<QIIQIII4f")


class _Reader:
    def __init__(self, data):
        self.data = memoryview(data)

    def take(self, size):
        if size > len(self.data):
            raise ProtocolError("truncated VK_SUBMIT record")
        part, self.data = self.data[:size], self.data[size:]
        return part

    def read(self, fmt):
        return fmt.unpack(self.take(fmt.size))

    def count(self):
        return self.read(struct.Struct("<I"))[0]

    def array(self, layout, count=None):
        if count is None:
            count = self.count()
        fmt = struct.Struct("<" + layout)
        rows = fmt.iter_unpack(self.take(count * fmt.size))
        if layout in ("I", "Q"):
            return tuple(value for value, in rows)
        return tuple(rows)

    def attachment(self):
        values = self.read(_ATTACHMENT)
        return Attachment(*values[:-4], values[-4:])

    def raw_regions(self, size):
        return tuple(bytes(self.take(size)) for _ in range(self.count()))

    def record(self, cls, fmt):
        if cls is ClearAttachments:
            attachments = tuple(self.read(struct.Struct("<6I"))
                                for _ in range(self.count()))
            rects = tuple(self.read(struct.Struct("<6I"))
                          for _ in range(self.count()))
            args = (attachments, rects)
            if self.data:
                raise ProtocolError("trailing VK_SUBMIT record bytes")
            return cls(*args)
        args = self.read(fmt)
        if cls is DynamicState:
            args = (args[0], args[1:])
        elif cls in _RAW_REGIONS:
            args += (self.raw_regions(_RAW_REGIONS[cls]),)
            if cls in (BlitImage, BlitImage2):
                args += (self.count(),)
        if cls is BindVertexBuffers:
            n = self.count()
            args += (self.array("Q", n), self.array("Q", n))
        elif cls is BindDescriptorSets:
            args += (self.array("Q"), self.array("I"))
        elif cls in _ARRAYS:
            args += (self.array(_ARRAYS[cls]),)
        elif cls in (PushConstants, UpdateBuffer):
            size = self.count() if cls is PushConstants else self.read(struct.Struct("<Q"))[0]
            args += (bytes(self.take(size)),)
        elif cls is BeginRendering:
            colors = tuple(self.attachment() for _ in range(self.count()))
            flags = self.take(2)
            if any(flag > 1 for flag in flags):
                raise ProtocolError("invalid attachment presence flag")
            args += (colors, *(self.attachment() if flag else None for flag in flags))
        if self.data:
            raise ProtocolError("trailing VK_SUBMIT record bytes")
        return cls(*args)


_ARRAYS = {SetViewport: "6f", SetScissor: "iiII", CopyBuffer: "3Q",
           ClearColorImage: "5I", CopyBufferToImage: "Q6I3i3I",
           ClearDepthStencilImage: "5I"}
# Region payloads kept as raw bytes: the receiver does not execute
# these transfers yet, it only needs them framed and countable.
_RAW_REGIONS = {CopyImage: 68, CopyImageToBuffer: 56, BlitImage: 80,
                ResolveImage: 68, CopyBuffer2: 40, CopyImage2: 88,
                CopyImageToBuffer2: 72, BlitImage2: 96, ResolveImage2: 88}


def decode_submit(payload: bytes) -> list[Record]:
    stream = _Reader(payload)
    records = []
    while stream.data:
        code, size = stream.read(_HEADER)
        payload = stream.take(size)
        if code not in _BY_CODE:
            logging.getLogger(__name__).info(
                "VK_SUBMIT unknown opcode %d (%d bytes) skipped", code, size)
            records.append(UnknownRecord(code, bytes(payload)))
            continue
        records.append(_Reader(payload).record(*_BY_CODE[code]))
    return records


def _attachment(a):
    return _ATTACHMENT.pack(a.image_view, a.image_layout, a.resolve_mode,
                            a.resolve_image_view, a.resolve_image_layout,
                            a.load_op, a.store_op, *a.clear)


def _body(record, fmt):
    if isinstance(record, UnknownRecord):
        return record.payload
    if isinstance(record, ClearAttachments):
        body = struct.pack("<I", len(record.attachments))
        body += b"".join(struct.pack("<6I", *a) for a in record.attachments)
        body += struct.pack("<I", len(record.rects))
        body += b"".join(struct.pack("<6I", *r) for r in record.rects)
        return body
    if isinstance(record, DynamicState):
        return fmt.pack(record.state, *record.values)
    if type(record) in _RAW_REGIONS:
        values = [getattr(record, f.name) for f in fields(record)]
        regions = values.pop(-2 if isinstance(record, (BlitImage, BlitImage2))
                             else -1)
        tail = values.pop() if isinstance(record, (BlitImage, BlitImage2)) else None
        body = fmt.pack(*values) + struct.pack("<I", len(regions))
        body += b"".join(regions)
        if tail is not None:
            body += struct.pack("<I", tail)
        return body
    values = [getattr(record, f.name) for f in fields(record)]
    if isinstance(record, BindVertexBuffers):
        n = len(record.handles)
        if n != len(record.offsets):
            raise ValueError("vertex handle and offset counts differ")
        return struct.pack(f"<II{2*n}Q", record.first, n, *record.handles, *record.offsets)
    if isinstance(record, BindDescriptorSets):
        sets, offsets = record.sets, record.dynamic_offsets
        return (fmt.pack(*values[:-2]) + struct.pack(f"<I{len(sets)}Q", len(sets), *sets)
                + struct.pack(f"<I{len(offsets)}I", len(offsets), *offsets))
    if type(record) in _ARRAYS:
        rows = values.pop()
        row = struct.Struct("<" + _ARRAYS[type(record)])
        return (fmt.pack(*values) + struct.pack("<I", len(rows))
                + b"".join(row.pack(*item) for item in rows))
    if isinstance(record, (PushConstants, UpdateBuffer)):
        data = values.pop()
        layout = "<I" if isinstance(record, PushConstants) else "<Q"
        return fmt.pack(*values) + struct.pack(layout, len(data)) + data
    if isinstance(record, BeginRendering):
        optional = (record.depth, record.stencil)
        return (fmt.pack(*values[:-3]) + struct.pack("<I", len(record.colors))
                + b"".join(map(_attachment, record.colors))
                + bytes(a is not None for a in optional)
                + b"".join(_attachment(a) for a in optional if a is not None))
    return fmt.pack(*values)


def encode_submit(records: Iterable[Record]) -> bytes:
    result = bytearray()
    for record in records:
        if isinstance(record, UnknownRecord):
            result.extend(_HEADER.pack(record.code, len(record.payload)))
            result.extend(record.payload)
            continue
        code, fmt = _LAYOUT[type(record)]
        body = _body(record, fmt)
        result.extend(_HEADER.pack(code, len(body)))
        result.extend(body)
    return bytes(result)


# VkDescriptorType values the fixed Phase 3 layout can consume:
# set 0 binding 0 = uniform buffer (MVP), binding 1 = sampled image.
_DESCRIPTOR_UNIFORM = (6, 8)   # UNIFORM_BUFFER, UNIFORM_BUFFER_DYNAMIC
_DESCRIPTOR_TEXTURE = (1, 2)   # COMBINED_IMAGE_SAMPLER, SAMPLED_IMAGE
_DESCRIPTOR_DYNAMIC = (8, 9)   # dynamic types consume dynamic offsets


def _descriptor_commands(record, descriptor_sets):
    """Convert one BindDescriptorSets into renderer binds.

    Returns (commands, skipped_count). Always emits a
    BindDescriptorSetsGeneric carrying every set (any bind point,
    any first set, multiple sets) for the receiver's generic
    resolution (commands.resolve_descriptor_sets); sets with no
    DefineDescriptorSet received are counted as skipped here and
    degrade to dummy substitution at execution, never fail the
    submit. For graphics set 0 it additionally emits the legacy
    fixed-layout binds (binding 0 uniform, binding 1 texture) so
    the existing renderers keep working unchanged; dynamic offsets
    are consumed in Vulkan order (sets in bind order, then binding,
    then element) for that legacy offset computation.

    Null descriptors (resource 0 from an old sender, or the reserved
    NULL_*_HANDLE dummies the ICD substitutes) bind the dummy
    resources instead of being skipped: magenta texture / zero
    uniform, so an unbound CBV/SRV read degrades visibly and never
    fails the frame."""
    if record.bind_point not in (0, 1) or not record.sets:
        return [], 1
    commands = [c.BindDescriptorSetsGeneric(
        record.bind_point, record.first, tuple(record.sets),
        tuple(record.dynamic_offsets))]
    skipped = 0
    dynamic = iter(record.dynamic_offsets)
    for i, handle in enumerate(record.sets):
        entries = descriptor_sets.get(handle)
        if entries is None:
            logging.getLogger(__name__).info(
                "VK_SUBMIT descriptor set %#x (index %d) not defined, "
                "degrades to dummy substitution", handle, record.first + i)
            skipped += 1
            continue
        for entry in sorted(entries, key=lambda e: (e.binding, e.element)):
            offset = entry.offset
            if entry.descriptor_type in _DESCRIPTOR_DYNAMIC:
                offset += next(dynamic, 0)
            if record.bind_point or record.first + i or entry.element:
                continue  # generic resolution covers it; no legacy bind
            if entry.binding == 0 and \
                    entry.descriptor_type in _DESCRIPTOR_UNIFORM:
                if entry.resource in (0, c.NULL_BUFFER_HANDLE):
                    commands.append(c.BindUniformBufferRange(
                        c.NULL_BUFFER_HANDLE, 0, c.NULL_BUFFER_SIZE))
                else:
                    commands.append(c.BindUniformBufferRange(
                        entry.resource, offset, entry.range))
            elif entry.binding == 1 and \
                    entry.descriptor_type in _DESCRIPTOR_TEXTURE:
                commands.append(c.BindTexture(
                    entry.resource or c.NULL_TEXTURE_HANDLE))
    return commands, skipped


def _u32(raw, at):
    return struct.unpack_from("<I", raw, at)[0]


def _i32(raw, at):
    return struct.unpack_from("<i", raw, at)[0]


def _u64(raw, at):
    return struct.unpack_from("<Q", raw, at)[0]


def _transfer_command(record):
    """Map a transfer record to a renderer transfer command.

    Returns (command or None, skipped_count). Only whole-resource /
    tightly-packed forms execute; partial image regions, blits and
    resolves are skipped and counted (see
    docs/dx12-command-path-audit.md). CopyBufferToImage is the
    exception: the ICD tracks its staging source and uploads the
    texture at setup time, so the record itself is a no-op here."""
    if isinstance(record, CopyBuffer):
        return c.CopyBufferData(record.src, record.dst, record.regions), 0
    if isinstance(record, CopyBuffer2):
        # VkBufferCopy2: header(16), srcOffset, dstOffset, size.
        regions = tuple((_u64(r, 16), _u64(r, 24), _u64(r, 32))
                        for r in record.regions)
        return c.CopyBufferData(record.src, record.dst, regions), 0
    if isinstance(record, FillBuffer):
        return c.FillBufferData(record.buffer, record.offset,
                                record.size, record.data), 0
    if isinstance(record, UpdateBuffer):
        return c.WriteBufferData(record.buffer, record.offset,
                                 record.data), 0
    if isinstance(record, ClearColorImage):
        # Ranges are (aspect, base_mip, level_count, base_layer,
        # layer_count); only a base-mip/base-layer clear maps to the
        # transferred texture. Anything else would clear too much.
        if any(base_mip or base_layer
               for _aspect, base_mip, _levels, base_layer, _layers
               in record.ranges):
            return None, 1
        return c.ClearTextureData(record.image, record.clear_r,
                                  record.clear_g, record.clear_b,
                                  record.clear_a), 0
    if isinstance(record, CopyBufferToImage):
        return None, 0  # executed by ICD setup upload, see docstring
    if isinstance(record, (CopyImage, CopyImage2)):
        if len(record.regions) != 1:
            return None, 1
        raw = record.regions[0]
        # VkImageCopy: sub(16) off(12) sub(16) off(12) extent(12).
        # VkImageCopy2: header(16) then the same fields.
        base = 16 if isinstance(record, CopyImage2) else 0
        offsets = [_i32(raw, base + at) for at in (16, 20, 24, 44, 48, 52)]
        mips = (_u32(raw, base + 4), _u32(raw, base + 32))
        if any(offsets) or any(mips):
            return None, 1  # partial / mip copy: not executed
        width, height = _u32(raw, base + 56), _u32(raw, base + 60)
        return c.CopyTextureData(record.src, record.dst, width, height), 0
    if isinstance(record, (CopyImageToBuffer, CopyImageToBuffer2)):
        if len(record.regions) != 1:
            return None, 1
        raw = record.regions[0]
        # VkBufferImageCopy: bufferOffset(8) rowLength(4)
        # imageHeight(4) sub(16) offset(12) extent(12); the *2 form
        # prefixes a 16-byte header.
        base = 16 if isinstance(record, CopyImageToBuffer2) else 0
        width, height = _u32(raw, base + 44), _u32(raw, base + 48)
        row, rows = _u32(raw, base + 8), _u32(raw, base + 12)
        offsets = [_i32(raw, base + at) for at in (32, 36, 40)]
        if any(offsets) or _u32(raw, base + 20) \
                or (row and row != width) or (rows and rows != height):
            return None, 1  # strided / partial readback: not executed
        return c.CopyTextureToBufferData(
            record.src, record.dst, _u64(raw, base), width, height), 0
    return None, 1


# Records that are correct no-ops in the receiver's single-queue,
# in-order execution model: a barrier (DX12 UAV/state transition)
# only orders work that has already executed sequentially here, and
# image layouts are not modeled. Events likewise. They are not
# counted as skipped, so the skip count stays a real gap signal.
_NOOP_RECORDS = (PipelineBarrier, PipelineBarrier2, EventCommand)


def translate(records: Iterable[Record],
              descriptor_sets=None) -> list[list[c.Command]]:
    """Build renderer batches in submit order.

    One batch per completed render pass (ending in Present), plus
    one batch per run of outside-pass commands (transfers, compute
    binds/dispatches, push constants) preserving submit order
    relative to passes. Graphics state bound before a pass
    (pipeline, buffers, descriptor binds, push constants) carries
    into the pass; compute binding state persists in the receiver
    across batches.

    descriptor_sets maps set handle -> tuple of commands.DescriptorBinding
    as last sent with DefineDescriptorSet; undefined sets degrade to
    dummy substitution in the receiver instead of failing."""
    descriptor_sets = descriptor_sets or {}
    batches = []
    state = {}
    batch = None
    outside = []  # transfers + compute, in submit order
    push = bytearray(c.PUSH_CONSTANTS_SIZE)
    push_used = 0
    skipped = 0

    def flush_outside():
        if outside:
            batches.append(list(outside))
            outside.clear()

    for r in records:
        if isinstance(r, (BeginRenderPass, BeginRendering)):
            if batch is not None:
                raise ProtocolError("nested VK_SUBMIT pass")
            flush_outside()
            if isinstance(r, BeginRenderPass):
                clear = (r.clear_r, r.clear_g, r.clear_b, r.clear_a)
            else:
                clear = r.colors[0].clear if r.colors else (0., 0., 0., 1.)
            batch = [c.BeginRenderPass(*clear), *state.values()]
            continue
        if isinstance(r, (EndRenderPass, EndRendering)):
            if batch is None:
                raise ProtocolError("VK_SUBMIT end outside pass")
            batch.extend((c.EndRenderPass(), c.Present()))
            batches.append(batch)
            batch = None
            continue
        if isinstance(r, _NOOP_RECORDS):
            continue
        if isinstance(r, PushConstants):
            # DX12 root constants. Accumulate into the offered block;
            # bytes past PUSH_CONSTANTS_SIZE are dropped (the Mac
            # pipeline layout declares exactly that range).
            end = min(r.offset + len(r.data), c.PUSH_CONSTANTS_SIZE)
            if r.offset < end:
                push[r.offset:end] = r.data[:end - r.offset]
                push_used = max(push_used, end)
            cmd = c.SetPushConstants(bytes(push[:push_used]))
            state[type(cmd)] = cmd
            if batch is not None:
                batch.append(cmd)
            else:
                # Compute dispatches and transfers outside a pass
                # must see root constants in submit order.
                outside.append(cmd)
            continue
        if batch is None and isinstance(
                r, (CopyBuffer, CopyBuffer2, FillBuffer, UpdateBuffer,
                    ClearColorImage, CopyBufferToImage, CopyImage,
                    CopyImage2, CopyImageToBuffer, CopyImageToBuffer2)):
            cmd, count = _transfer_command(r)
            skipped += count
            if cmd is not None:
                outside.append(cmd)
            continue
        if isinstance(r, (Dispatch, DispatchIndirect, DispatchBase)):
            if batch is not None:
                # Dispatch inside a render pass is invalid Vulkan;
                # degrade instead of failing the submit.
                logging.getLogger(__name__).info(
                    "VK_SUBMIT compute dispatch inside render pass, "
                    "skipped: %r", r)
                skipped += 1
                continue
            if isinstance(r, DispatchIndirect):
                outside.append(c.DispatchIndirectCompute(r.buffer, r.offset))
            elif isinstance(r, DispatchBase):
                outside.append(c.DispatchCompute(
                    r.x, r.y, r.z, r.base_x, r.base_y, r.base_z))
            else:
                outside.append(c.DispatchCompute(r.x, r.y, r.z))
            continue
        if isinstance(r, BindPipeline) and r.bind_point == 1:
            if batch is not None:
                logging.getLogger(__name__).info(
                    "VK_SUBMIT compute pipeline bind inside render "
                    "pass, skipped: %r", r)
                skipped += 1
                continue
            outside.append(c.BindComputePipeline(r.pipeline))
            continue

        if isinstance(r, BindDescriptorSets):
            if batch is not None and r.bind_point == 1:
                logging.getLogger(__name__).info(
                    "VK_SUBMIT compute descriptor bind inside render "
                    "pass, skipped: %r", r)
                skipped += 1
                continue
            commands, count = _descriptor_commands(r, descriptor_sets)
            skipped += count
            for cmd in commands:
                if isinstance(cmd, c.BindDescriptorSetsGeneric) \
                        and cmd.bind_point == 1:
                    outside.append(cmd)
                    continue
                key = (type(cmd), cmd.first) if isinstance(
                    cmd, c.BindDescriptorSetsGeneric) else type(cmd)
                state[key] = cmd
                if batch is not None:
                    batch.append(cmd)
            continue
        if isinstance(r, BindPipeline) and r.bind_point == 0:
            cmd = c.BindPipeline(r.pipeline)
        elif isinstance(r, BindVertexBuffers) and r.first == 0 and r.handles:
            cmd = c.BindVertexBuffer(r.handles[0], r.offsets[0])
        elif isinstance(r, BindIndexBuffer) and r.index_type in (0, 1):
            cmd = c.BindIndexBuffer(r.buffer, (2, 4)[r.index_type], r.offset)
        elif isinstance(r, SetViewport) and r.viewports:
            cmd = c.SetViewport(*r.viewports[0][:4])
        elif isinstance(r, Draw) and batch is not None:
            batch.append(c.Draw(r.vertex_count, r.first_vertex,
                                r.instance_count, r.first_instance))
            continue
        elif isinstance(r, DrawIndexed) and batch is not None:
            batch.append(c.DrawIndexed(r.index_count, r.first_index,
                                       r.vertex_offset, r.instance_count,
                                       r.first_instance))
            continue
        elif isinstance(r, (DrawIndirect, DrawIndexedIndirect)) \
                and batch is not None:
            batch.append(c.DrawIndirectData(
                r.buffer, r.offset, r.count, r.stride,
                1 if isinstance(r, DrawIndexedIndirect) else 0))
            continue
        elif isinstance(r, (DrawIndirectCount,
                            DrawIndexedIndirectCount)) and batch is not None:
            # M2/MoltenVK drawIndirectCount=False: expand receiver-side.
            batch.append(c.DrawIndirectData(
                r.buffer, r.offset, 0, r.stride,
                1 if isinstance(r, DrawIndexedIndirectCount) else 0,
                r.counts, r.count_offset, r.max_count))
            continue
        else:
            skipped += 1
            continue
        state[type(cmd)] = cmd
        if batch is not None:
            batch.append(cmd)
    if batch is not None:
        raise ProtocolError("incomplete VK_SUBMIT pass")
    flush_outside()
    if skipped:
        logging.getLogger(__name__).info("VK_SUBMIT skipped %d unsupported records", skipped)
    return batches
