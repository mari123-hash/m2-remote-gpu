#!/usr/bin/env python3
"""Check a `vulkaninfo --json` dump against DXVK's hard requirements.

Usage: python3 tools/vulkaninfo_check.py ~/vulkaninfo.json
Requirements distilled from docs/dxvk-requirements.md (DXVK 3.2.1 source
getFeatureList require=true items that are checkable from vulkaninfo JSON).
This is a screening tool only; passing does not prove DXVK will run.
Verified against the real M2 profile export on 2026-12-19 (MoltenVK 1.4.2, api 1.4.357): missing geometryShader, shaderCullDistance, robustBufferAccess2, nullDescriptor, VK_EXT_depth_clip_enable. See docs/vulkaninfo-m2-verdict.md.

Requirement lists and JSON parsing live in src/m2rg/dxvk_requirements.py
and src/m2rg/vulkaninfo.py, shared with the ICD manifest validator
(src/m2rg/icd_caps.py) so screening and declaration can never drift.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from m2rg.dxvk_requirements import REQUIRED_EXTENSIONS, REQUIRED_FEATURES
from m2rg.vulkaninfo import find_devices, get_extensions, get_feature

OPTIONAL_INTEREST = [
    ("VkPhysicalDeviceFeatures", "tessellationShader", "tessellationShader (absent => FL10_1 cap)"),
    ("VkPhysicalDeviceFeatures", "shaderFloat64", "shaderFloat64"),
]
OPTIONAL_EXTENSIONS = [
    "VK_EXT_transform_feedback",
    "VK_EXT_graphics_pipeline_library",
    "VK_EXT_descriptor_buffer",
    "VK_EXT_mesh_shader",
    "VK_KHR_fragment_shader_barycentric",
]


def main(path):
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    devices = find_devices(data)
    if not devices:
        print("No physical devices found in JSON (unexpected layout). "
              "Share the file for manual inspection.")
        return 2
    overall_ok = True
    for i, dev in enumerate(devices):
        props = dev.get("VkPhysicalDeviceProperties") or {}
        if not props and isinstance(dev.get("properties"), dict):
            props = dev["properties"].get("VkPhysicalDeviceProperties") or {}
        name = dev.get("_device_name") or props.get("deviceName", f"device {i}")
        api = dev.get("_profile_api_version") or props.get("apiVersion", "?")
        print(f"== {name} (apiVersion raw: {api}) ==")
        exts = get_extensions(dev)
        for struct, field, label in REQUIRED_FEATURES:
            val = get_feature(dev, struct, field)
            mark = "OK " if val else ("NG " if val is False else "?? ")
            if val is not True:
                overall_ok = False
            print(f"  [{mark}] {label}")
        for ext in REQUIRED_EXTENSIONS:
            ok = ext in exts
            if not ok:
                overall_ok = False
            print(f"  [{'OK ' if ok else 'NG '}] extension {ext}")
        print("  -- optional / informational --")
        for struct, field, label in OPTIONAL_INTEREST:
            val = get_feature(dev, struct, field)
            print(f"  [{'yes' if val else 'no '}] {label}")
        for ext in OPTIONAL_EXTENSIONS:
            print(f"  [{'yes' if ext in exts else 'no '}] extension {ext}")
        limits = props.get("limits", {})
        if limits:
            print(f"  maxPushConstantsSize: {limits.get('maxPushConstantsSize', '?')} (DXVK wants >=256)")
            print(f"  maxDescriptorSetSampledImages: {limits.get('maxDescriptorSetSampledImages', '?')}")
    print("\nVERDICT:", "all hard requirements present (screening only, not proof DXVK runs)"
          if overall_ok else "missing hard requirements -> see NG/?? above; DXVK 3.x likely refuses this device")
    return 0 if overall_ok else 1


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print(__doc__)
        sys.exit(2)
    sys.exit(main(sys.argv[1]))
