#!/usr/bin/env python3
"""Verify generated icd_caps_tables.h struct sizes against real headers.

Compiles a tiny program against a Vulkan-Headers include tree and
compares sizeof() for every feature/property struct in the generated
tables. This catches registry-layout mistakes in gen_icd_caps.py
(alignment, array sizes, nested structs) before they reach clients.

Usage:
  python3 tools/check_icd_caps_abi.py --include /path/to/vulkan/include
"""
from __future__ import annotations

import argparse
import re
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--include", type=Path, required=True,
                        help="directory containing vulkan/vulkan_core.h")
    parser.add_argument("--tables", type=Path,
                        default=ROOT / "icd/icd_caps_tables.h")
    args = parser.parse_args()

    text = args.tables.read_text()
    expected = {}
    for stype, count, name in re.findall(
            r"\{(\d+)u, (\d+), feat_\d+\},  /\* (\w+) \*/", text):
        expected[name] = (16 + 4 * int(count) + 7) // 8 * 8  # pNext alignment
    for stype, size, name in re.findall(
            r"\{(\d+)u, (\d+), prop_\d+\},  /\* (\w+) \*/", text):
        expected[name] = int(size)
    if not expected:
        print("no structs found in tables", file=sys.stderr)
        return 1

    lines = ["#include <stdio.h>", "#include <vulkan/vulkan_core.h>",
             "int main(void) {"]
    for name in sorted(expected):
        lines.append(f'    printf("{name} %zu\\n", sizeof({name}));')
    lines.append("    return 0;\n}")
    with tempfile.TemporaryDirectory() as tmp:
        src = Path(tmp) / "check.c"
        exe = Path(tmp) / "check"
        src.write_text("\n".join(lines))
        subprocess.run(["cc", "-std=c11", f"-I{args.include}", str(src),
                        "-o", str(exe)], check=True)
        out = subprocess.run([str(exe)], check=True, capture_output=True,
                             text=True).stdout
    actual = {name: int(size) for name, size in
              (line.split() for line in out.splitlines())}
    bad = [(name, expected[name], actual.get(name)) for name in expected
           if actual.get(name) != expected[name]]
    for name, want, got in bad:
        print(f"MISMATCH {name}: tables {want}, header {got}")
    print(f"{len(expected) - len(bad)}/{len(expected)} struct sizes match")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
