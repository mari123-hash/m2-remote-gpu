"""仮想 ICD のビルド、マニフェスト生成、直接 ABI プローブを順に実行する。"""
import argparse
from pathlib import Path
import shlex
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]


def steps(platform, out):
    windows = platform == "win32"
    mac = platform == "darwin"
    if windows:
        candidates = ("cl.exe", "x86_64-w64-mingw32-gcc", "gcc")
        hint = "x64 Native Tools コマンドプロンプトを開くか、MinGW-w64 x64 を PATH に追加してください。"
    else:
        candidates = ("cc", "clang", "gcc")
        hint = ("xcode-select --install を実行してください。" if mac else
                "GCC または Clang と C 開発用ヘッダーをインストールしてください。")
    cc = next((name for name in candidates if shutil.which(name)), candidates[0])
    lib = out / ("m2rg_icd.dll" if windows else "m2rg_icd.dylib" if mac else "m2rg_icd.so")
    source = str(ROOT / "icd/m2rg_icd.c")
    if cc == "cl.exe":
        build = [cc, "/nologo", "/std:c11", "/LD", source, "/Fe:" + str(lib),
                 "/Fo" + str(out / "m2rg_icd.obj"), "/link", "/IMPLIB:" + str(out / "m2rg_icd.lib")]
    else:
        build = [cc, "-std=c11", "-Wall", "-Wextra", "-dynamiclib" if mac else "-shared",
                 "-m64" if windows else "-fPIC", source, "-o", str(lib)]
    yield build, hint
    yield [sys.executable, str(ROOT / "tools/icd_manifest.py"), "--library-path", str(lib),
           "-o", str(out / "m2rg_icd.json")], "icd/icd_capabilities.json と出力先の書き込み権限を確認してください。"
    yield [sys.executable, str(ROOT / "tests/test_icd_stub.py"), str(lib)], (
        "Python とライブラリのアーキテクチャ、およびスタブと能力表の一致を確認してください。")


def cross_steps(out):
    """Windows x64 DLL を clang+lld でクロスビルドする手順。

    M2RG_FREESTANDING で CRT/import ライブラリ依存を排除するので、
    生成 DLL に import DLL は無い（ws2_32 等は実行時動的ロード、
    docs/icd-tcp.md）。DLL はこのマシンでは実行できないため直接
    プローブは行わず、Windows 実機で test_icd_stub.py を実行する。
    """
    lib = out / "m2rg_icd.dll"
    yield ["clang", "--target=x86_64-windows-gnu", "-std=c11", "-O2",
           "-Wall", "-Wextra", "-Werror", "-DM2RG_FREESTANDING", "-nostdlib",
           "-shared", str(ROOT / "icd/m2rg_icd.c"), "-o", str(lib),
           "-fuse-ld=lld"], "clang と ld.lld（lld パッケージ）をインストールしてください。"
    yield [sys.executable, str(ROOT / "tools/icd_manifest.py"),
           "--library-path", r".\m2rg_icd.dll",
           "-o", str(out / "m2rg_icd.json")], "icd/icd_capabilities.json と出力先の書き込み権限を確認してください。"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dry-run", action="store_true", help="コマンド表示のみ")
    parser.add_argument("--cross-windows", action="store_true",
                        help="clang+lld で Windows x64 DLL をクロスビルド（プローブなし）")
    parser.add_argument("--out-dir", type=Path, default=ROOT / "build-icd")
    args = parser.parse_args(argv)
    if not args.dry_run and sys.maxsize <= 2**32:
        print("64 ビット版 Python で再実行してください。", file=sys.stderr)
        return 1
    hint = "出力先を --out-dir で書き込み可能なディレクトリに変更してください。"
    try:
        out = args.out_dir.resolve()
        if not args.dry_run:
            out.mkdir(parents=True, exist_ok=True)
        plan = cross_steps(out) if args.cross_windows else steps(sys.platform, out)
        for command, hint in plan:
            print(subprocess.list2cmdline(command) if sys.platform == "win32"
                  else shlex.join(command), flush=True)
            if not args.dry_run:
                subprocess.run(command, check=True)
    except (OSError, subprocess.CalledProcessError) as exc:
        print(f"失敗 ({exc})\n次の手順　{hint}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
