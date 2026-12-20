"""Parse vulkaninfo JSON dumps (classic and Vulkan Profiles formats).

Extracted from tools/vulkaninfo_check.py so the ICD manifest validator
(m2rg.icd_caps) cross-checks declarations with exactly the same parsing
that screened the real M2 device on 2026-12-19.
"""
from __future__ import annotations



def find_devices(data):
    """Collect device dicts from a vulkaninfo JSON document.

    Handles the Vulkan Profiles export format
    (capabilities.device / capabilities.macos-specific), which is what
    `vulkaninfo` on macOS produced for the M2 on 2026-12-19
    (VP_VULKANINFO_Apple_M2_0_2_2210.json). The macos-specific block
    (portability subset) is merged into the device block.
    """
    if isinstance(data, dict) and isinstance(data.get("capabilities"), dict):
        caps = data["capabilities"]
        dev = caps.get("device")
        if isinstance(dev, dict):
            merged = dict(dev)
            extra = caps.get("macos-specific") or {}
            if isinstance(extra, dict):
                exts = dict(merged.get("extensions") or {})
                exts.update(extra.get("extensions") or {})
                merged["extensions"] = exts
                feats = dict(merged.get("features") or {})
                feats.update(extra.get("features") or {})
                merged["features"] = feats
            props = (merged.get("properties") or {}).get(
                "VkPhysicalDeviceProperties") or {}
            merged["_profile_api_version"] = (
                next(iter((data.get("profiles") or {}).values()), {})
                .get("api-version"))
            merged["_device_name"] = props.get("deviceName")
            return [merged]
    devices = []

    def walk(node):
        if isinstance(node, dict):
            if "VkPhysicalDeviceProperties" in node or \
                    "properties" in node and "features" in node:
                devices.append(node)
            for v in node.values():
                walk(v)
        elif isinstance(node, list):
            for v in node:
                walk(v)

    walk(data)
    return devices


def get_feature(device, struct, field):
    """True/False if the feature is present in the dump, else None."""
    for container in (device.get("features", {}), device):
        if isinstance(container, dict):
            s = container.get(struct)
            if isinstance(s, dict) and field in s:
                return bool(s[field])
    return None


def get_extensions(device):
    exts = device.get("extensions") or device.get("VkPhysicalDeviceExtensions") or {}
    if isinstance(exts, dict):
        return set(exts.keys())
    if isinstance(exts, list):
        names = set()
        for e in exts:
            if isinstance(e, str):
                names.add(e)
            elif isinstance(e, dict):
                names.add(e.get("extensionName", ""))
        return names
    return set()
