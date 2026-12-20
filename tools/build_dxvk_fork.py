#!/usr/bin/env python3
"""DXVK v3.2.1 フォーク (M2 緩和パッチ) の Linux クロスビルド再現スクリプト。

sudo / システム変更なし。ツールチェーンは ~/workspace/tools/ 配下 (git 外)、
DXVK ソース・ビルド・成果物は <repo>/dxvk-fork/ (gitignore 対象) に置く。

使い方:
  python3 tools/build_dxvk_fork.py --dry-run   # 手順表示のみ
  python3 tools/build_dxvk_fork.py             # 取得→パッチ→ビルド→成果物確認
  python3 tools/build_dxvk_fork.py --skip-download --jobs 4

固定入力 (2026-12-19 実測取得):
  DXVK        https://github.com/doitsujin/dxvk.git tag v3.2.1
              commit 83247ae03db742faee609d31619a86dcdbfe0a3e (zlib LICENSE 保持)
  llvm-mingw  https://github.com/mstorsjo/llvm-mingw/releases/download/20261215/
              llvm-mingw-20261215-ucrt-ubuntu-22.04-x86_64.tar.xz
              sha256 7f4e94c4c3a22644d55d161c15c3c0cb4aae2373a83af87e460bb8c0af7058be
  glslang     https://github.com/KhronosGroup/glslang/releases/download/16.7.0/
              glslang-16.7.0-linux-x86_64-release.tar.gz
              sha256 d0b5b4e5c49555481787cbe609dc1852e5b3c2c077d2ff2c1c1286f2d8697b9c
  meson/ninja pip (venv: ~/workspace/tools/dxvk-build-venv)
"""
import argparse
import hashlib
import os
import shutil
import struct
import subprocess
import sys
import urllib.request
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
TOOLS = Path.home() / "workspace" / "tools"
TOOLCHAIN = TOOLS / "dxvk-toolchain"
VENV = TOOLS / "dxvk-build-venv"
FORK = REPO / "dxvk-fork"
SRC = FORK / "dxvk-3.2.1"
BUILD = FORK / "build64"
ARTIFACTS = FORK / "artifacts"
PATCH = REPO / "dxvk-patches" / "0001-relax-required-features-m2.patch"

DXVK_URL = "https://github.com/doitsujin/dxvk.git"
DXVK_TAG = "v3.2.1"
DXVK_COMMIT = "83247ae03db742faee609d31619a86dcdbfe0a3e"

LLVM_MINGW_NAME = "llvm-mingw-20261215-ucrt-ubuntu-22.04-x86_64"
LLVM_MINGW_URL = ("https://github.com/mstorsjo/llvm-mingw/releases/download/"
                  f"20261215/{LLVM_MINGW_NAME}.tar.xz")
LLVM_MINGW_SHA256 = "7f4e94c4c3a22644d55d161c15c3c0cb4aae2373a83af87e460bb8c0af7058be"

GLSLANG_NAME = "glslang-16.7.0"
GLSLANG_URL = ("https://github.com/KhronosGroup/glslang/releases/download/"
               "16.7.0/glslang-16.7.0-linux-x86_64-release.tar.gz")
GLSLANG_SHA256 = "d0b5b4e5c49555481787cbe609dc1852e5b3c2c077d2ff2c1c1286f2d8697b9c"

MESON_OPTIONS = [
    "-Denable_dxgi=true", "-Denable_d3d11=true",
    "-Denable_d3d10=false", "-Denable_d3d9=false", "-Denable_d3d8=false",
]

DRY = False


def run(cmd, cwd=None, env=None):
    print("+", " ".join(str(c) for c in cmd), flush=True)
    if DRY:
        return
    r = subprocess.run([str(c) for c in cmd], cwd=cwd, env=env)
    if r.returncode != 0:
        sys.exit(f"FAILED ({r.returncode}): {' '.join(str(c) for c in cmd)}")


def sha256_of(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def download(url, dest, expected_sha256):
    if dest.exists():
        print(f"exists: {dest}")
    elif DRY:
        print(f"+ download {url} -> {dest}")
        return
    else:
        dest.parent.mkdir(parents=True, exist_ok=True)
        print(f"download {url} -> {dest}", flush=True)
        urllib.request.urlretrieve(url, dest)
    if not DRY:
        actual = sha256_of(dest)
        print(f"sha256 {dest.name}: {actual}")
        if actual != expected_sha256:
            sys.exit(f"sha256 mismatch for {dest}: {actual} != {expected_sha256}")


def pe_machine(path):
    """PE ヘッダから machine type を読む (0x8664 = x86-64)。"""
    data = Path(path).read_bytes()[:4096]
    if data[:2] != b"MZ":
        return None
    pe_off = struct.unpack_from("<I", data, 0x3C)[0]
    if data[pe_off:pe_off + 4] != b"PE\0\0":
        return None
    return struct.unpack_from("<H", data, pe_off + 4)[0]


def main():
    global DRY
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--dry-run", action="store_true", help="手順表示のみ")
    ap.add_argument("--skip-download", action="store_true",
                    help="ツールチェーン取得を省略 (取得済み前提)")
    ap.add_argument("--jobs", type=int, default=os.cpu_count() or 4)
    args = ap.parse_args()
    DRY = args.dry_run

    mingw = TOOLCHAIN / LLVM_MINGW_NAME
    glslang_bin = TOOLCHAIN / GLSLANG_NAME / "bin"
    dl = TOOLCHAIN / "dl"

    if not args.skip_download:
        download(LLVM_MINGW_URL, dl / f"{LLVM_MINGW_NAME}.tar.xz", LLVM_MINGW_SHA256)
        if not mingw.exists():
            run(["tar", "--no-same-owner", "-xJf",
                 dl / f"{LLVM_MINGW_NAME}.tar.xz", "-C", TOOLCHAIN])
        download(GLSLANG_URL, dl / "glslang-16.7.0-linux-x86_64-release.tar.gz",
                 GLSLANG_SHA256)
        if not (glslang_bin / "glslangValidator").exists():
            (TOOLCHAIN / GLSLANG_NAME).mkdir(parents=True, exist_ok=True)
            run(["tar", "--no-same-owner", "-xzf",
                 dl / "glslang-16.7.0-linux-x86_64-release.tar.gz",
                 "-C", TOOLCHAIN / GLSLANG_NAME])
        if not (VENV / "bin" / "meson").exists():
            run([sys.executable, "-m", "venv", VENV])
            run([VENV / "bin" / "pip", "install", "meson", "ninja"])

    # DXVK ソース取得 (submodule 込み) と固定コミット確認
    if not (SRC / ".git").exists():
        FORK.mkdir(parents=True, exist_ok=True)
        run(["git", "clone", "--branch", DXVK_TAG, "--recurse-submodules",
             DXVK_URL, SRC])
    if not DRY:
        head = subprocess.run(["git", "-C", str(SRC), "rev-parse", "HEAD"],
                              capture_output=True, text=True).stdout.strip()
        print(f"DXVK HEAD: {head}")
        if head != DXVK_COMMIT:
            sys.exit(f"DXVK commit mismatch: {head} != {DXVK_COMMIT}")
        subs = subprocess.run(["git", "-C", str(SRC), "submodule", "status",
                               "--recursive"], capture_output=True, text=True)
        print(subs.stdout, end="")

    # 緩和パッチ適用 (適用済みならスキップ)
    if DRY:
        print(f"+ git -C {SRC} apply {PATCH}  (適用済みならスキップ)")
    else:
        rev = subprocess.run(["git", "-C", str(SRC), "apply", "--reverse",
                              "--check", str(PATCH)], capture_output=True)
        if rev.returncode == 0:
            print("patch already applied")
        else:
            run(["git", "-C", SRC, "apply", PATCH])

    # Meson クロスファイル (llvm-mingw clang + glslangValidator)
    cross = FORK / "cross-llvm-mingw64.txt"
    b = mingw / "bin"
    cross_text = f"""[binaries]
c = '{b}/x86_64-w64-mingw32-clang'
cpp = '{b}/x86_64-w64-mingw32-clang++'
ar = '{b}/x86_64-w64-mingw32-ar'
strip = '{b}/x86_64-w64-mingw32-strip'
windres = '{b}/x86_64-w64-mingw32-windres'
widl = '{b}/x86_64-w64-mingw32-widl'
glslangValidator = '{glslang_bin}/glslangValidator'

[properties]
needs_exe_wrapper = true

[host_machine]
system = 'windows'
cpu_family = 'x86_64'
cpu = 'x86_64'
endian = 'little'
"""
    if DRY:
        print(f"+ write {cross}:\n{cross_text}")
    else:
        FORK.mkdir(parents=True, exist_ok=True)
        cross.write_text(cross_text)

    env = dict(os.environ)
    env["PATH"] = f"{VENV}/bin:{b}:{glslang_bin}:{env['PATH']}"
    if not (BUILD / "build.ninja").exists():
        run([VENV / "bin" / "meson", "setup", BUILD, SRC,
             "--cross-file", cross, "--buildtype", "release",
             *MESON_OPTIONS], env=env)
    run([VENV / "bin" / "meson", "compile", "-C", BUILD, "-j", str(args.jobs)],
        env=env)

    # 成果物収集 + PE / サイズ / sha256 確認 (LICENSE 同梱、改変版明記は docs 参照)
    if DRY:
        print(f"+ copy d3d11.dll/dxgi.dll + LICENSE -> {ARTIFACTS} (PE 0x8664 確認)")
        return
    ARTIFACTS.mkdir(parents=True, exist_ok=True)
    for name in ("d3d11.dll", "dxgi.dll"):
        found = list(BUILD.rglob(name))
        if not found:
            sys.exit(f"artifact not found in build dir: {name}")
        dest = ARTIFACTS / name
        shutil.copy2(found[0], dest)
        machine = pe_machine(dest)
        print(f"{dest}: {dest.stat().st_size} bytes, "
              f"PE machine=0x{machine:04x}, sha256={sha256_of(dest)}")
        if machine != 0x8664:
            sys.exit(f"{name}: not x86-64 PE (machine=0x{machine:04x})")
    shutil.copy2(SRC / "LICENSE", ARTIFACTS / "LICENSE")
    print("OK: fork DLLs in", ARTIFACTS)


if __name__ == "__main__":
    main()
