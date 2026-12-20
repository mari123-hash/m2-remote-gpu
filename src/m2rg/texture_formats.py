"""Texture format codes shared by the wire protocol and renderers.

Codes 1-3 are the original protocol formats.  Codes 4-5 add the sRGB
variants of the 8-bit formats and codes 10-25 add the BC1-BC7 block
compressed family (the formats DX11/DX12 games actually ship).  The
numeric code is internal to this protocol; ``vk_format`` is the real
VkFormat the Mac Vulkan renderer creates the image with.

Software decoding covers BC1-BC5 (plus the uncompressed formats).
BC6H/BC7 are passed through to the GPU by the Vulkan renderer
(MoltenVK and KosmicKrisp both report textureCompressionBC on M2-class
hardware; see docs/vulkaninfo-m2-verdict.md and
docs/kosmickrisp-eval.md) and degrade to a magenta checkerboard in the
software renderer instead of failing the frame.  Unknown codes degrade
the same way: a missing/unsupported texture must never kill a session.

sRGB note: the software framebuffer holds display (sRGB-encoded)
bytes, and a sampled sRGB texture rendered to an sRGB target round
trips to the stored bytes, so software decode returns the stored
bytes unchanged.  ``srgb_to_linear``/``linear_to_srgb`` are provided
for callers that do real shading math.  The Vulkan path uses the true
*_SRGB VkFormats, so the GPU does the decode/encode properly.
"""
from __future__ import annotations

import struct
from dataclasses import dataclass


@dataclass(frozen=True)
class TextureFormat:
    code: int
    name: str
    vk_format: int
    block_bytes: int  # bytes per 4x4 block; 0 for uncompressed
    bytes_per_pixel: int  # uncompressed only; 0 for block formats
    srgb: bool = False
    software_decode: bool = True

    def upload_size(self, width: int, height: int) -> int:
        """Bytes of the base mip level."""
        if self.block_bytes:
            blocks_x = (width + 3) // 4
            blocks_y = (height + 3) // 4
            return blocks_x * blocks_y * self.block_bytes
        return width * height * self.bytes_per_pixel


# VkFormat values from vulkan_core.h.
_FORMATS = [
    TextureFormat(1, "RGBA8_UNORM", 37, 0, 4),
    TextureFormat(2, "BGRA8_UNORM", 44, 0, 4),
    TextureFormat(3, "R8_UNORM", 9, 0, 1),
    TextureFormat(4, "RGBA8_SRGB", 43, 0, 4, srgb=True),
    TextureFormat(5, "BGRA8_SRGB", 50, 0, 4, srgb=True),
    TextureFormat(10, "BC1_RGB_UNORM", 131, 8, 0),
    TextureFormat(11, "BC1_RGB_SRGB", 132, 8, 0, srgb=True),
    TextureFormat(12, "BC1_RGBA_UNORM", 133, 8, 0),
    TextureFormat(13, "BC1_RGBA_SRGB", 134, 8, 0, srgb=True),
    TextureFormat(14, "BC2_UNORM", 135, 16, 0),
    TextureFormat(15, "BC2_SRGB", 136, 16, 0, srgb=True),
    TextureFormat(16, "BC3_UNORM", 137, 16, 0),
    TextureFormat(17, "BC3_SRGB", 138, 16, 0, srgb=True),
    TextureFormat(18, "BC4_UNORM", 139, 8, 0),
    TextureFormat(19, "BC4_SNORM", 140, 8, 0),
    TextureFormat(20, "BC5_UNORM", 141, 16, 0),
    TextureFormat(21, "BC5_SNORM", 142, 16, 0),
    # BC6H/BC7: GPU passthrough only; software degrades to checker.
    TextureFormat(22, "BC6H_UFLOAT", 143, 16, 0, software_decode=False),
    TextureFormat(23, "BC6H_SFLOAT", 144, 16, 0, software_decode=False),
    TextureFormat(24, "BC7_UNORM", 145, 16, 0, software_decode=False),
    TextureFormat(25, "BC7_SRGB", 146, 16, 0, srgb=True,
                  software_decode=False),
]

FORMATS = {fmt.code: fmt for fmt in _FORMATS}
# VkFormat -> protocol code, for senders translating real Vulkan
# formats (e.g. the ICD) into CreateTexture codes.
CODE_BY_VK_FORMAT = {fmt.vk_format: fmt.code for fmt in _FORMATS}

# Backwards-compatible name used by older code/tests.
BYTES_PER_PIXEL = {fmt.code: fmt.bytes_per_pixel for fmt in _FORMATS
                   if fmt.bytes_per_pixel}


def get(code: int) -> TextureFormat | None:
    return FORMATS.get(code)


def upload_size(code: int, width: int, height: int) -> int | None:
    """Base-level upload size, or None for an unknown code."""
    fmt = FORMATS.get(code)
    return None if fmt is None else fmt.upload_size(width, height)


def srgb_to_linear(value: float) -> float:
    if value <= 0.04045:
        return value / 12.92
    return ((value + 0.055) / 1.055) ** 2.4


def linear_to_srgb(value: float) -> float:
    if value <= 0.0031308:
        return value * 12.92
    return 1.055 * value ** (1.0 / 2.4) - 0.055


def checkerboard_rgba8(width: int, height: int) -> bytes:
    """Magenta/black checker used when a texture cannot be decoded.

    Visibly wrong on purpose (missing-texture convention) but the
    frame still presents, so one bad texture cannot stall a session.
    """
    out = bytearray(width * height * 4)
    for y in range(height):
        for x in range(width):
            magenta = ((x // 4) + (y // 4)) % 2 == 0
            offset = (y * width + x) * 4
            out[offset:offset + 4] = (b"\xff\x00\xff\xff" if magenta
                                      else b"\x00\x00\x00\xff")
    return bytes(out)


def _expand565(value: int) -> tuple[int, int, int]:
    r = (value >> 11) & 0x1F
    g = (value >> 5) & 0x3F
    b = value & 0x1F
    return (r << 3) | (r >> 2), (g << 2) | (g >> 4), (b << 3) | (b >> 2)


def _bc_color_block(block: bytes, punch_through_alpha: bool):
    """Decode one BC1-style color block to 16 (r, g, b, a) tuples."""
    c0, c1, bits = struct.unpack_from("<HHI", block)
    rgb0 = _expand565(c0)
    rgb1 = _expand565(c1)
    if c0 > c1 or not punch_through_alpha:
        palette = [
            rgb0 + (255,),
            rgb1 + (255,),
            tuple((2 * a + b) // 3 for a, b in zip(rgb0, rgb1)) + (255,),
            tuple((a + 2 * b) // 3 for a, b in zip(rgb0, rgb1)) + (255,),
        ]
    else:
        palette = [
            rgb0 + (255,),
            rgb1 + (255,),
            tuple((a + b) // 2 for a, b in zip(rgb0, rgb1)) + (255,),
            (0, 0, 0, 0),
        ]
    return [palette[(bits >> (2 * i)) & 3] for i in range(16)]


def _bc_alpha_block(block: bytes, signed: bool = False) -> list[int]:
    """Decode one BC4-style 8-byte block to 16 values in 0..255."""
    a0, a1 = block[0], block[1]
    bits = int.from_bytes(block[2:8], "little")
    if signed:
        # SNORM endpoints are signed bytes in -127..127.
        s0 = a0 - 256 if a0 >= 128 else a0
        s1 = a1 - 256 if a1 >= 128 else a1
        if s0 > s1:
            values = [s0, s1] + [(s0 * (7 - i) + s1 * i) // 7
                                  for i in range(1, 7)]
        else:
            values = [s0, s1] + [(s0 * (5 - i) + s1 * i) // 5
                                  for i in range(1, 5)] + [-127, 127]
        # Map -127..127 onto 0..255 for display purposes.
        palette = [max(0, min(255, round((v + 127) * 255 / 254)))
                   for v in values]
    elif a0 > a1:
        palette = [a0, a1] + [(a0 * (7 - i) + a1 * i) // 7
                              for i in range(1, 7)]
    else:
        palette = [a0, a1] + [(a0 * (5 - i) + a1 * i) // 5
                              for i in range(1, 5)] + [0, 255]
    return [palette[(bits >> (3 * i)) & 7] for i in range(16)]


def _decode_blocks(fmt: TextureFormat, width: int, height: int,
                   data: bytes) -> bytes:
    out = bytearray(width * height * 4)
    blocks_x = (width + 3) // 4
    blocks_y = (height + 3) // 4
    for by in range(blocks_y):
        for bx in range(blocks_x):
            offset = (by * blocks_x + bx) * fmt.block_bytes
            block = data[offset:offset + fmt.block_bytes]
            if fmt.code in (10, 11):  # BC1 RGB: no punch-through
                pixels = _bc_color_block(block, punch_through_alpha=False)
            elif fmt.code in (12, 13):  # BC1 RGBA: 1-bit alpha
                pixels = _bc_color_block(block, punch_through_alpha=True)
            elif fmt.code in (14, 15):  # BC2: explicit 4-bit alpha
                colors = _bc_color_block(block[8:16],
                                         punch_through_alpha=False)
                pixels = []
                for i, (r, g, b, _a) in enumerate(colors):
                    nibble = (block[i // 2] >> (4 * (i % 2))) & 0xF
                    pixels.append((r, g, b, nibble * 17))
            elif fmt.code in (16, 17):  # BC3: interpolated alpha
                alphas = _bc_alpha_block(block[0:8])
                colors = _bc_color_block(block[8:16],
                                         punch_through_alpha=False)
                pixels = [(r, g, b, alphas[i])
                          for i, (r, g, b, _a) in enumerate(colors)]
            elif fmt.code in (18, 19):  # BC4: single channel -> gray
                values = _bc_alpha_block(block, signed=fmt.code == 19)
                pixels = [(v, v, v, 255) for v in values]
            elif fmt.code in (20, 21):  # BC5: two channels, blue = 0
                reds = _bc_alpha_block(block[0:8], signed=fmt.code == 21)
                greens = _bc_alpha_block(block[8:16],
                                         signed=fmt.code == 21)
                pixels = [(reds[i], greens[i], 0, 255) for i in range(16)]
            else:  # pragma: no cover - guarded by software_decode
                raise ValueError(f"no software decoder for {fmt.name}")
            for i, pixel in enumerate(pixels):
                x = bx * 4 + (i % 4)
                y = by * 4 + (i // 4)
                if x < width and y < height:
                    dst = (y * width + x) * 4
                    out[dst:dst + 4] = bytes(pixel)
    return bytes(out)


def decode_to_rgba8(code: int, width: int, height: int,
                    data: bytes) -> bytes | None:
    """Decode a base mip level to RGBA8, or None if unsupported.

    None (unknown code, BC6H/BC7, truncated data) is a degradation
    signal, not an error: callers substitute checkerboard_rgba8.
    """
    fmt = FORMATS.get(code)
    if fmt is None or not fmt.software_decode:
        return None
    if len(data) < fmt.upload_size(width, height):
        return None
    if fmt.block_bytes:
        return _decode_blocks(fmt, width, height, data)
    if fmt.bytes_per_pixel == 4:
        if code in (2, 5):  # BGRA -> RGBA
            out = bytearray(len(data))
            out[0::4] = data[2::4]
            out[1::4] = data[1::4]
            out[2::4] = data[0::4]
            out[3::4] = data[3::4]
            return bytes(out)
        return bytes(data[:width * height * 4])
    # R8 -> gray, opaque.
    out = bytearray(width * height * 4)
    out[0::4] = data[:width * height]
    out[1::4] = data[:width * height]
    out[2::4] = data[:width * height]
    out[3::4] = b"\xff" * (width * height)
    return bytes(out)
