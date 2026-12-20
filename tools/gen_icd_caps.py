#!/usr/bin/env python3
"""Generate icd/icd_caps_tables.h (and refresh the capability manifest)
from the measured M2/MoltenVK vulkaninfo profile + the Vulkan registry.

Principle: declare exactly what was measured, never more. The profile
JSON is the measurement (悠雅's Mac, MoltenVK 1.4.2, 2026-12-19);
vk.xml only supplies ABI facts (sType values, struct member order,
enum values, format codes). Feature/property field values are looked
up by field name across all profile structs, so promoted-extension
structs (e.g. VkPhysicalDeviceDescriptorIndexingFeaturesEXT) get the
same measured values as the Vulkan 1.2 aggregate. Fields absent from
the profile are answered false/zero and reported on stderr; they are
never invented.

Excluded measured extensions (documented in docs/icd-extensions.md):
VK_EXT_external_memory_metal and VK_EXT_metal_objects expose Metal
object handles, which cannot exist on the Windows client side of this
virtual ICD. VK_KHR_portability_subset is in the profile's
macos-specific section, not the device extension list, and the
virtual device is not a portability-subset device.

Usage:
  python3 tools/gen_icd_caps.py \
      --profile ~/workspace/user/files/VP_VULKANINFO_Apple_M2_0_2_2210.json \
      --vk-xml /path/to/vulkan/registry/vk.xml
"""
from __future__ import annotations

import argparse
import json
import struct
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EXCLUDED = {
    "VK_EXT_external_memory_metal": "Metal handles cannot exist on the Windows client",
    "VK_EXT_metal_objects": "Metal handles cannot exist on the Windows client",
}
# Property structs whose pointer fields are filled by hand-written code
# in m2rg_icd.c; the generated template still covers the plain fields.
MANUAL_POINTER_STRUCTS = {
    "VkPhysicalDeviceVulkan14Properties",
    "VkPhysicalDeviceHostImageCopyPropertiesEXT",
    "VkPhysicalDeviceLayeredApiPropertiesListKHR",
}
# Structs answered elsewhere (memory properties chain, tool properties).
SKIP_PROPERTY_STRUCTS = {
    "VkPhysicalDeviceMemoryBudgetPropertiesEXT",
    "VkPhysicalDeviceToolPropertiesEXT",
    "VkPhysicalDeviceProperties",  # core, hand-written with limits
}


def enum_values(root):
    """name -> int for every enum value in the registry."""
    values = {}
    ext_numbers = {}
    for ext in root.find("extensions"):
        if ext.get("number"):
            ext_numbers[ext.get("name")] = int(ext.get("number"))

    def parse_int(text):
        try:
            return int(text, 0)
        except ValueError:
            return None  # float constants such as VK_LOD_CLAMP_NONE

    def add(name, value):
        if value is None:
            return
        if name in values and values[name] != value:
            raise ValueError(f"enum {name}: {values[name]} vs {value}")
        values[name] = value

    for enums in root.findall("enums"):
        for e in enums.findall("enum"):
            name = e.get("name")
            if e.get("value") is not None:
                add(name, parse_int(e.get("value")))
            elif e.get("bitpos") is not None:
                add(name, 1 << int(e.get("bitpos")))
            elif e.get("alias"):
                pass  # resolved below
    # Extension enums: offset form, possibly in <require> blocks.
    pending_alias = []

    def scan(parent, extnumber):
        for e in parent.iter("enum"):
            name = e.get("name")
            if e.get("offset") is not None:
                number = int(e.get("extnumber") or extnumber)
                value = 1_000_000_000 + (number - 1) * 1000 + int(e.get("offset"))
                if e.get("dir") == "-":
                    value = -value
                add(name, value)
            elif e.get("bitpos") is not None:
                add(name, 1 << int(e.get("bitpos")))
            elif e.get("value") is not None:
                add(name, parse_int(e.get("value")))
            elif e.get("alias"):
                pending_alias.append((name, e.get("alias")))

    for ext in root.find("extensions"):
        scan(ext, ext_numbers.get(ext.get("name")))
    for feature in root.findall("feature"):
        scan(feature, None)
    for name, alias in pending_alias:
        if alias in values:
            add(name, values[alias])
    return values


class Registry:
    def __init__(self, path):
        self.root = ET.parse(path).getroot()
        self.enums = enum_values(self.root)
        self.structs = {}       # name -> (members, structextends, sType)
        self.aliases = {}       # alias name -> canonical name
        self.type_alias = {}    # typedef name -> base type name
        for t in self.root.find("types"):
            name = t.get("name")
            if name is None:
                name_el = t.find("name")
                name = name_el.text if name_el is not None else None
            if t.get("alias"):
                self.aliases[name] = t.get("alias")
                continue
            if t.get("category") == "struct":
                members = []
                for m in t.findall("member"):
                    mtype = m.find("type").text
                    mname = m.find("name").text
                    text = "".join(m.itertext())
                    pointer = "*" in text.split(mname)[0]
                    array = None
                    if "[" in text:
                        inside = text[text.index("[") + 1:text.index("]")]
                        array = self.enums.get(inside) or (int(inside) if inside.isdigit() else 0)
                    members.append((mtype, mname, pointer, array))
                stype = None
                if members and members[0][1] == "sType":
                    first = t.find("member")
                    if first.get("values"):
                        stype = self.enums[first.get("values")]
                self.structs[name] = (members, t.get("structextends") or "", stype)
            elif t.get("category") in ("basetype", "bitmask", "handle"):
                base = t.find("type")
                if base is not None and base.text:
                    self.type_alias[name] = base.text
        # extension -> required type names
        self.ext_types = {}
        for ext in self.root.find("extensions"):
            names = [t.get("name") for req in ext.findall("require")
                     for t in req.findall("type")]
            self.ext_types[ext.get("name")] = names

    def canonical(self, name):
        while name in self.aliases:
            name = self.aliases[name]
        return name

    def layout(self, name):
        """(size, [(member, offset), ...]) for a struct, 64-bit ABI."""
        members, _, _ = self.structs[self.canonical(name)]
        offset, align, out = 0, 1, []
        for mtype, mname, pointer, array in members:
            size, mal = self.type_size(mtype, pointer, array)
            offset = (offset + mal - 1) // mal * mal
            out.append(((mtype, mname, pointer, array), offset))
            offset += size
            align = max(align, mal)
        return (offset + align - 1) // align * align, out

    def type_size(self, mtype, pointer, array):
        if pointer:
            size, align = 8, 8
        else:
            base = mtype
            while base in self.type_alias:
                base = self.type_alias[base]
            if base in self.structs or self.canonical(base) in self.structs:
                size, _ = self.layout(base)
                align = 8 if size % 8 == 0 and self._has_wide(base) else \
                    4 if self._has_word(base) else 1
                # recompute alignment properly from members
                align = self.struct_align(base)
            elif base in ("uint8_t", "int8_t", "char"):
                size, align = 1, 1
            elif base in ("uint16_t", "int16_t"):
                size, align = 2, 2
            elif base in ("uint64_t", "int64_t", "double"):
                size, align = 8, 8
            else:  # uint32_t, int32_t, float, VkBool32, enums, flags
                size, align = 4, 4
        if array:
            size *= array
        return size, align

    def _has_wide(self, name):
        return self.struct_align(name) == 8

    def _has_word(self, name):
        return self.struct_align(name) >= 4

    def struct_align(self, name):
        members, _, _ = self.structs[self.canonical(name)]
        align = 1
        for mtype, _, pointer, array in members:
            _, mal = self.type_size(mtype, pointer, array)
            align = max(align, mal)
        return align


def flatten_fields(structs):
    """field name -> measured value, across profile structs."""
    fields, conflicts = {}, []
    for struct_name, members in structs.items():
        if not isinstance(members, dict):
            continue
        for field, value in members.items():
            if field in fields and fields[field] != value:
                conflicts.append((field, struct_name, fields[field], value))
            fields.setdefault(field, value)
    return fields, conflicts


def encode_value(reg, mtype, pointer, array, value, field, unresolved):
    """Encode one measured value to little-endian bytes (or None)."""
    if pointer:
        return None  # hand-written fill; template leaves zero
    base = mtype
    while base in reg.type_alias:
        base = reg.type_alias[base]
    if array:
        if base == "char":
            raw = value.encode() if isinstance(value, str) else b""
            return raw[:array].ljust(array, b"\0")
        if isinstance(value, list):
            items = value + [0] * (array - len(value))
            return b"".join(
                encode_value(reg, mtype, False, None, v, field, unresolved)
                for v in items[:array])
        unresolved.append(field)
        return None
    if base in reg.structs or reg.canonical(base) in reg.structs:
        # nested plain struct (extent, conformance version, ...)
        size, members = reg.layout(base)
        buf = bytearray(size)
        if isinstance(value, dict):
            for (t, n, p, a), off in members:
                if n in value:
                    enc = encode_value(reg, t, p, a, value[n], field, unresolved)
                    if enc:
                        buf[off:off + len(enc)] = enc
            return bytes(buf)
        unresolved.append(field)
        return None
    if isinstance(value, bool):
        return struct.pack("<I", int(value))
    if isinstance(value, list):  # bitmask of enum names
        bits = 0
        for item in value:
            bits |= reg.enums[item]
        return struct.pack("<Q" if base in ("uint64_t", "VkFlags64") else "<I",
                           bits)
    if isinstance(value, str):  # enum name
        if value in reg.enums:
            return struct.pack("<i", reg.enums[value])
        unresolved.append(field)
        return None
    if isinstance(value, float):
        return struct.pack("<f", value)
    if isinstance(value, int):
        if base in ("uint64_t", "int64_t", "VkDeviceSize"):
            return struct.pack("<Q", value & (1 << 64) - 1)
        if base in ("uint8_t", "int8_t", "char"):
            return struct.pack("<B", value & 0xFF)
        if base in ("uint16_t", "int16_t"):
            return struct.pack("<H", value & 0xFFFF)
        return struct.pack("<I", value & 0xFFFFFFFF)
    unresolved.append(field)
    return None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", type=Path, required=True)
    parser.add_argument("--vk-xml", type=Path, required=True)
    parser.add_argument("--out", type=Path, default=ROOT / "icd/icd_caps_tables.h")
    parser.add_argument("--manifest", type=Path,
                        default=ROOT / "icd/icd_capabilities.json")
    args = parser.parse_args()

    profile = json.loads(args.profile.read_text())["capabilities"]["device"]
    reg = Registry(args.vk_xml)
    measured_exts = profile["extensions"]
    declared = {k: v for k, v in measured_exts.items() if k not in EXCLUDED}
    feature_fields, fconf = flatten_fields(profile["features"])
    property_fields, pconf = flatten_fields(profile["properties"])
    for field, where, a, b in fconf + pconf:
        print(f"conflict {field} in {where}: {a!r} vs {b!r}", file=sys.stderr)

    # Structs owned by declared extensions, plus core aggregates and
    # every struct the profile itself reports.
    owned = set(profile["features"]) | set(profile["properties"])
    for ext in declared:
        owned.update(reg.ext_types.get(ext, []))
    owned.update({
        "VkPhysicalDeviceVulkan11Features", "VkPhysicalDeviceVulkan12Features",
        "VkPhysicalDeviceVulkan13Features", "VkPhysicalDeviceVulkan14Features",
        "VkPhysicalDeviceVulkan11Properties", "VkPhysicalDeviceVulkan12Properties",
        "VkPhysicalDeviceVulkan13Properties", "VkPhysicalDeviceVulkan14Properties",
        "VkPhysicalDeviceFeatures",
    })

    unresolved = []
    feature_rows = []   # (sType, struct name, [bits])
    property_rows = []  # (sType, struct name, size, template bytes from +16)
    seen_stypes = {}
    for name in sorted(owned):
        canon = reg.canonical(name)
        if canon not in reg.structs:
            continue
        members, extends, stype = reg.structs[canon]
        if stype is None or stype in seen_stypes:
            continue
        if "VkPhysicalDeviceFeatures2" in extends:
            bits = []
            for mtype, mname, pointer, array in members[2:]:
                value = feature_fields.get(mname)
                if value is None:
                    unresolved.append(f"{name}.{mname}")
                    value = False
                bits.append(1 if value else 0)
            feature_rows.append((stype, name, bits))
            seen_stypes[stype] = name
        elif "VkPhysicalDeviceProperties2" in extends:
            if name in SKIP_PROPERTY_STRUCTS:
                continue
            size, layout = reg.layout(canon)
            buf = bytearray(size)
            for (mtype, mname, pointer, array), off in layout[2:]:
                if pointer:
                    continue
                value = property_fields.get(mname)
                if value is None:
                    unresolved.append(f"{name}.{mname}")
                    continue
                enc = encode_value(reg, mtype, pointer, array, value,
                                   f"{name}.{mname}", unresolved)
                if enc:
                    buf[off:off + len(enc)] = enc
            property_rows.append((stype, name, size, bytes(buf[16:])))
            seen_stypes[stype] = name

    # Core features (no sType) in registry member order.
    core_members = reg.structs["VkPhysicalDeviceFeatures"][0]
    core_bits = [1 if feature_fields.get(m[1]) else 0 for m in core_members]

    # Format properties, measured per format.
    format_rows = []
    for fmt_name, data in profile["formats"].items():
        props = data["VkFormatProperties"]
        row = [reg.enums[fmt_name]]
        for key in ("linearTilingFeatures", "optimalTilingFeatures",
                    "bufferFeatures"):
            bits = 0
            for item in props.get(key, []):
                bits |= reg.enums[item]
            row.append(bits)
        format_rows.append(tuple(row))
    format_rows.sort()

    # Host-image-copy layout lists from the Vulkan 1.4 properties.
    vk14 = profile["properties"]["VkPhysicalDeviceVulkan14Properties"]
    copy_src = [reg.enums[x] for x in vk14["pCopySrcLayouts"]]
    copy_dst = [reg.enums[x] for x in vk14["pCopyDstLayouts"]]
    layered = profile["properties"]["VkPhysicalDeviceLayeredApiPropertiesListKHR"]

    lines = []
    w = lines.append
    w("/* GENERATED by tools/gen_icd_caps.py from the measured M2/MoltenVK")
    w("   vulkaninfo profile (2026-12-19) + Vulkan registry vk.xml.")
    w("   Do not edit by hand; regenerate after a new measurement.")
    w("   Declaration principle: exactly what was measured, never more.")
    w("   Excluded measured extensions (Metal handles cannot exist on the")
    w("   Windows client): VK_EXT_external_memory_metal,")
    w("   VK_EXT_metal_objects. See docs/icd-extensions.md. */")
    w("")
    w("static const VkExtensionProperties extensions[] = {")
    for name in sorted(declared):
        w(f'    {{"{name}", {declared[name]}}},')
    w("};")
    w("#define EXT_COUNT (sizeof extensions / sizeof extensions[0])")
    w("")
    w("/* VkPhysicalDeviceFeatures bits in registry member order. */")
    w(f"static const uint32_t core_feature_bits[{len(core_bits)}] = {{")
    w("    " + ", ".join(str(b) for b in core_bits) + "};")
    w("")
    w("typedef struct { uint32_t sType; uint32_t count; const uint32_t *bits; }")
    w("    FeatureTable;")
    for stype, name, bits in feature_rows:
        w(f"static const uint32_t feat_{stype}[] = "
          f"{{{', '.join(str(b) for b in bits)}}};  /* {name} */")
    w("static const FeatureTable feature_tables[] = {")
    for stype, name, bits in feature_rows:
        w(f"    {{{stype}u, {len(bits)}, feat_{stype}}},  /* {name} */")
    w("};")
    w("")
    w("/* Property templates: bytes for offsets >= 16 (past sType/pNext).")
    w("   Pointer fields stay zero here and are filled by hand-written")
    w("   code in m2rg_icd.c (copy layouts, layered API list). */")
    w("typedef struct { uint32_t sType; uint32_t size; const unsigned char *bytes; }")
    w("    PropertyTable;")
    for stype, name, size, template in property_rows:
        body = ", ".join(str(b) for b in template)
        w(f"static const unsigned char prop_{stype}[] = {{{body}}};  /* {name} */")
    w("static const PropertyTable property_tables[] = {")
    for stype, name, size, _ in property_rows:
        w(f"    {{{stype}u, {size}, prop_{stype}}},  /* {name} */")
    w("};")
    w("")
    w("/* Measured VkFormatProperties per format (linear, optimal, buffer). */")
    w("typedef struct { uint32_t format, linear, optimal, buffer; } FormatTable;")
    w("static const FormatTable format_tables[] = {")
    for fmt, linear, optimal, buffer in format_rows:
        w(f"    {{{fmt}u, {linear}u, {optimal}u, {buffer}u}},")
    w("};")
    w("")
    w("/* VkPhysicalDeviceVulkan14Properties / host-image-copy layouts. */")
    w("static const uint32_t copy_src_layouts[] = {"
      + ", ".join(str(x) for x in copy_src) + "};")
    w("static const uint32_t copy_dst_layouts[] = {"
      + ", ".join(str(x) for x in copy_dst) + "};")
    api = layered["pLayeredApis"][0]
    w("/* VkPhysicalDeviceLayeredApiPropertiesListKHR measured entry. */")
    w(f"#define LAYERED_API_VENDOR_ID {api['vendorID']}u")
    w(f"#define LAYERED_API_DEVICE_ID {api['deviceID']}u")
    w(f"#define LAYERED_API_KIND {reg.enums[api['layeredAPI']]}u")
    w(f'#define LAYERED_API_DEVICE_NAME "{api["deviceName"]}"')
    w("")
    args.out.write_text("\n".join(lines))

    # Refresh the manifest declaration from the same measurement.
    manifest = json.loads(args.manifest.read_text())
    decl = manifest["declared"]
    decl["extensions"] = sorted(declared)
    decl["extension_spec_versions"] = {k: declared[k] for k in sorted(declared)}
    decl["extensions_note"] = (
        "All 129 measured device extensions are declared at their "
        "measured specVersion except VK_EXT_external_memory_metal and "
        "VK_EXT_metal_objects (Metal handles cannot exist on the "
        "Windows client). VK_KHR_portability_subset is macos-specific "
        "in the profile and is not declared. Generated by "
        "tools/gen_icd_caps.py; see docs/icd-extensions.md.")
    decl["features"] = profile["features"]
    decl["excluded_measured_extensions"] = [
        {"item": k, "reason": v} for k, v in sorted(EXCLUDED.items())]
    manifest["not_declared_optional"] = [
        {"item": "VK_EXT_transform_feedback",
         "note": "Absent measured. DXVK/VKD3D treat it as optional; "
                 "stream-output creation fails honestly."},
        {"item": "VK_EXT_graphics_pipeline_library",
         "note": "Absent measured. Optional; shader-compile stutter only."},
        {"item": "VK_EXT_descriptor_buffer",
         "note": "Absent measured. Optional binding model; legacy "
                 "descriptor sets are used."},
        {"item": "VK_EXT_descriptor_heap",
         "note": "Absent measured (VKD3D 3.2 default when present); "
                 "legacy path is used."},
        {"item": "VK_EXT_mesh_shader",
         "note": "Absent measured. Mesh tier NOT_SUPPORTED."},
        {"item": "sparseBinding family",
         "note": "Measured false. Would advertise FL12_0 tiled "
                 "resources; not declared."},
        {"item": "VK_EXT_conservative_rasterization",
         "note": "Absent measured. Blocks FL12_1 ROV tier."},
    ]
    args.manifest.write_text(json.dumps(manifest, ensure_ascii=False,
                                        indent=1, sort_keys=True) + "\n")

    print(f"extensions declared: {len(declared)} of {len(measured_exts)} measured")
    print(f"feature structs: {len(feature_rows)}, "
          f"property structs: {len(property_rows)}, formats: {len(format_rows)}")
    if unresolved:
        print("unresolved fields (answered false/zero):", file=sys.stderr)
        for item in sorted(set(unresolved)):
            print(f"  {item}", file=sys.stderr)


if __name__ == "__main__":
    main()
