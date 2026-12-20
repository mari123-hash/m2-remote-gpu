"""Validate the virtual ICD capability manifest (icd/icd_capabilities.json).

Two checks:
1. Internal consistency against DXVK 3.2.1 requirements: every required
   feature/extension is declared present EXCEPT the five measured-missing
   items, which must be declared absent AND listed as DXVK fork
   relaxations. Flipping one to "present" without a new hardware
   measurement (i.e. without also updating KNOWN_MISSING_* and the
   verdict doc) fails validation.
2. Cross-check against a real vulkaninfo JSON dump: anything declared
   present must be measured present. Declaring less than measured is
   allowed (reported as info), declaring more is an error.
"""
from __future__ import annotations

import json
from pathlib import Path

from . import dxvk_requirements as req
from .vulkaninfo import find_devices, get_extensions, get_feature

MANIFEST_PATH = Path(__file__).resolve().parents[2] / "icd" / "icd_capabilities.json"


def load_manifest(path=MANIFEST_PATH):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def declared_feature(manifest, struct, field):
    return manifest["declared"]["features"].get(struct, {}).get(field)


def validate_manifest(manifest):
    """Return a list of error strings; empty means consistent."""
    errors = []
    if manifest.get("schema") != "m2rg-icd-capabilities/1":
        errors.append(f"unknown schema: {manifest.get('schema')!r}")
    declared = manifest.get("declared", {})
    extensions = set(declared.get("extensions", []))

    for struct, field, _label in req.REQUIRED_FEATURES:
        value = declared_feature(manifest, struct, field)
        if field in req.KNOWN_MISSING_FEATURES:
            if value is not False:
                errors.append(
                    f"{field}: measured missing on M2/MoltenVK, must be "
                    f"declared false (got {value!r}); re-measure before "
                    "changing this")
        elif value is not True:
            errors.append(
                f"{field}: DXVK requires it and M2 measured it present, "
                f"must be declared true (got {value!r})")

    for ext in req.REQUIRED_EXTENSIONS:
        if ext in req.KNOWN_MISSING_EXTENSIONS:
            if ext in extensions:
                errors.append(
                    f"{ext}: measured absent on M2/MoltenVK, must not be "
                    "declared; re-measure before changing this")
        elif ext not in extensions:
            errors.append(f"{ext}: DXVK requires it and M2 measured it "
                          "present, must be declared")

    relaxations = {r["item"]: r for r in manifest.get("dxvk_fork_relaxations", [])}
    expected = req.KNOWN_MISSING_FEATURES | req.KNOWN_MISSING_EXTENSIONS
    if set(relaxations) != expected:
        errors.append(
            f"dxvk_fork_relaxations must list exactly the measured-missing "
            f"items {sorted(expected)}, got {sorted(relaxations)}")
    for item, entry in relaxations.items():
        if entry.get("declared") is not False:
            errors.append(f"relaxation {item}: declared must be false")
        if not entry.get("fork_action") or not entry.get("impact"):
            errors.append(f"relaxation {item}: fork_action/impact required")

    limits = declared.get("limits", {})
    push = limits.get("maxPushConstantsSize")
    if not isinstance(push, int) or push < req.MIN_PUSH_CONSTANTS:
        errors.append(f"maxPushConstantsSize must be >= "
                      f"{req.MIN_PUSH_CONSTANTS}, got {push!r}")
    if declared.get("d3d11_feature_level") != "11_0":
        errors.append("d3d11_feature_level must stay 11_0 while logicOp "
                      "is measured false")
    if declared_feature(manifest, "VkPhysicalDeviceFeatures", "logicOp"):
        errors.append("logicOp declared true but measured false on M2")
    return errors


def check_against_vulkaninfo(manifest, data):
    """Cross-check declarations against a vulkaninfo JSON document.

    Returns (errors, infos). Declaring present what the device does not
    measure is an error; declaring absent what it does measure is info
    (conservative declaration is allowed).
    """
    errors, infos = [], []
    devices = find_devices(data)
    if not devices:
        return ["no physical devices found in vulkaninfo JSON"], infos
    device = devices[0]
    measured_exts = get_extensions(device)

    for struct, fields in manifest["declared"]["features"].items():
        for field, declared_value in fields.items():
            measured = get_feature(device, struct, field)
            if declared_value and measured is not True:
                errors.append(
                    f"{field}: declared true but measured {measured!r}")
            elif not declared_value and measured is True:
                infos.append(
                    f"{field}: measured true but declared false "
                    "(conservative, allowed)")
    for ext in manifest["declared"]["extensions"]:
        if ext not in measured_exts:
            errors.append(f"{ext}: declared but not measured present")
    return errors, infos
