"""Vulkan ローダー経由で仮想 ICD の物理デバイス列挙を確認する。"""
import argparse
import ctypes as c
import ctypes.util
import json
import ntpath
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
U, P = c.c_uint32, c.c_void_p
VK_INCOMPLETE = 5


class VkApplicationInfo(c.Structure):
    _fields_ = [
        ("sType", U), ("pNext", P), ("pApplicationName", c.c_char_p),
        ("applicationVersion", U), ("pEngineName", c.c_char_p),
        ("engineVersion", U), ("apiVersion", U),
    ]


class VkInstanceCreateInfo(c.Structure):
    _fields_ = [
        ("sType", U), ("pNext", P), ("flags", U),
        ("pApplicationInfo", c.POINTER(VkApplicationInfo)),
        ("enabledLayerCount", U), ("ppEnabledLayerNames", c.POINTER(c.c_char_p)),
        ("enabledExtensionCount", U), ("ppEnabledExtensionNames", c.POINTER(c.c_char_p)),
    ]


class VkPhysicalDeviceProperties(c.Structure):
    _fields_ = [
        ("apiVersion", U), ("driverVersion", U), ("vendorID", U),
        ("deviceID", U), ("deviceType", U), ("deviceName", c.c_char * 256),
        ("pipelineCacheUUID", c.c_ubyte * 16), ("pad", U),
        ("limits", c.c_uint64 * 63), ("sparseProperties", U * 5), ("tail", U),
    ]


RESULTS = {
    0: ("VK_SUCCESS", "成功"),
    5: ("VK_INCOMPLETE", "列挙中に件数が変わりました。再実行してください。"),
    -1: ("VK_ERROR_OUT_OF_HOST_MEMORY", "システムの空きメモリを確認してください。"),
    -2: ("VK_ERROR_OUT_OF_DEVICE_MEMORY", "GPUの空きメモリを確認してください。"),
    -3: ("VK_ERROR_INITIALIZATION_FAILED", "ドライバの初期化ログを確認してください。"),
    -6: ("VK_ERROR_LAYER_NOT_PRESENT", "有効なレイヤーの設定を確認してください。"),
    -7: ("VK_ERROR_EXTENSION_NOT_PRESENT", "必要な拡張の対応状況を確認してください。"),
    -9: ("VK_ERROR_INCOMPATIBLE_DRIVER", "利用できる互換ドライバを確認してください。"),
}


def result_name(value):
    return RESULTS.get(value, ("VK_UNKNOWN", ""))[0]


def format_version(value):
    return f"{(value >> 22) & 127}.{(value >> 12) & 1023}.{value & 4095}"


def device_type_name(value):
    return {0: "other", 1: "integrated", 2: "discrete", 3: "virtual", 4: "cpu"}.get(
        value, f"unknown({value})")


def candidate_loader_paths(platform, environ):
    paths = []
    if platform == "win32":
        roots = [environ.get(key) for key in ("SystemRoot", "WINDIR")]
        dirs = [ntpath.join(root, sub) for sub in ("System32", "SysWOW64")
                for root in roots if root]
        dirs.extend(d.strip('"') for d in environ.get("PATH", "").split(";") if d)
        paths = [ntpath.join(d, "vulkan-1.dll") for d in dirs]
    elif platform.startswith("linux"):
        paths = [d + "/libvulkan.so.1" for d in (
            "/usr/lib/x86_64-linux-gnu", "/usr/lib64", "/usr/lib", "/usr/local/lib")]
        name = ctypes.util.find_library("vulkan")
        if name:
            paths.append(name)
    elif platform == "darwin":
        paths = [d + "/libvulkan.1.dylib" for d in ("/opt/homebrew/lib", "/usr/local/lib")]
    return list(dict.fromkeys(paths))


def find_loader(platform=None, environ=None, exists=None):
    platform = platform or sys.platform
    paths = candidate_loader_paths(platform, os.environ if environ is None else environ)
    for path in paths:
        if exists is not None:
            if exists(path):
                return path
        elif platform.startswith("linux") and "/" not in path:
            # find_library は絶対パスでなく soname を返すことがある。
            return path
        elif Path(path).is_file():
            return path
    return None


def missing_loader(paths):
    print("Vulkan ローダーが見つからないか読み込めません。探したパス一覧")
    for path in paths:
        note = " (32bit版、64bit Pythonではロード不可)" if "syswow64" in path.lower() else ""
        print(f"  {path}{note}")
    print("""Linux では libvulkan.so.1 の導入を確認してください。
Windows では通常 vulkan-1.dll はGPUドライバに同梱されます。
Quadro 600 世代は Vulkan 非対応のため入っていない可能性が高いです。
GPU が非対応でもローダーは動作し、仮想 ICD の列挙にはローダーだけで足ります。
https://vulkan.lunarg.com/sdk/home から LunarG Vulkan SDK を入手してください。
Runtime 単体配布は終了し SDK に同梱されています。インストール後に Helpers の
VulkanRT.exe を実行すると System32 / SysWOW64 に導入されます。
Vulkan-Loader は Apache-2.0 で、ライセンス表示などの条件を守れば再配布可能です。
同梱時は出所不明のDLLを避け、公式配布物の64bit版であることを確認してください。
System32 へ手動コピーせず、インストーラ経由かアプリの隣に配置してください。""")
    return 2


class VulkanError(Exception):
    def __init__(self, call, result):
        self.call = call
        self.result = result
        hint = RESULTS.get(result, ("", "ローダーのログを確認してください。"))[1]
        super().__init__(f"{call} 失敗 {result_name(result)} ({result}) {hint}")


def check(call, result):
    if result:
        raise VulkanError(call, result)


def physical_devices(enumerate_fn, instance):
    call = "vkEnumeratePhysicalDevices"
    while True:
        count = U()
        result = enumerate_fn(instance, c.byref(count), None)
        if result == VK_INCOMPLETE:
            continue
        check(call, result)
        if not count.value:
            return []
        handles = (P * count.value)()
        result = enumerate_fn(instance, c.byref(count), handles)
        if result != VK_INCOMPLETE:
            check(call, result)
            return handles[:count.value]


def enumerate_devices(loader_path):
    lib = (c.WinDLL if sys.platform == "win32" else c.CDLL)(str(loader_path))

    def bind(name, result, *args):
        fn = getattr(lib, name)
        fn.argtypes, fn.restype = list(args), result
        return fn

    version = None
    if hasattr(lib, "vkEnumerateInstanceVersion"):
        query = bind("vkEnumerateInstanceVersion", c.c_int32, c.POINTER(U))
        value = U()
        check("vkEnumerateInstanceVersion", query(c.byref(value)))
        version = format_version(value.value)

    create = bind("vkCreateInstance", c.c_int32, c.POINTER(VkInstanceCreateInfo),
                  P, c.POINTER(P))
    destroy = bind("vkDestroyInstance", None, P, P)
    devices = bind("vkEnumeratePhysicalDevices", c.c_int32, P, c.POINTER(U), c.POINTER(P))
    properties = bind("vkGetPhysicalDeviceProperties", None, P,
                      c.POINTER(VkPhysicalDeviceProperties))
    app = VkApplicationInfo(sType=0, pApplicationName=b"M2RG probe", apiVersion=1 << 22)
    info = VkInstanceCreateInfo(sType=1, pApplicationInfo=c.pointer(app))
    instance = P()
    result = create(c.byref(info), None, c.byref(instance))
    if result and version:
        print(f"ローダーバージョン {version}")
    check("vkCreateInstance", result)
    try:
        rows = []
        for handle in physical_devices(devices, instance):
            props = VkPhysicalDeviceProperties()
            properties(handle, c.byref(props))
            rows.append(dict(deviceName=props.deviceName.decode("utf-8", errors="replace"),
                             apiVersion=format_version(props.apiVersion),
                             driverVersion=props.driverVersion, vendorID=props.vendorID,
                             deviceID=props.deviceID, deviceType=device_type_name(props.deviceType)))
        return version, rows
    finally:
        destroy(instance, None)


def check_manifest(path):
    if not path.is_file():
        print(f"マニフェスト不在 {path}\nzip の展開漏れを確認するか tools/build_icd.py を実行してください。")
        return False
    try:
        name = json.loads(path.read_text(encoding="utf-8-sig"))["ICD"]["library_path"]
        if not isinstance(name, str) or not name:
            raise ValueError("library_path が空または文字列以外です")
    except (OSError, ValueError, KeyError, TypeError) as exc:
        print(f"マニフェストを確認してください {path} ({exc})")
        return False
    library = path.parent / name.replace("\\", "/")
    if not library.is_file():
        print(f"警告 library_path のファイルがありません {library}")
    elif sys.platform.startswith("linux") and library.suffix.lower() == ".dll":
        print("警告 Windows DLL 用です。Linux では --icd-json で .so 用を指定してください。")
    return True


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--plain", action="store_true", help="ICD の指定を外して列挙")
    modes.add_argument("--icd-json", type=Path, default=ROOT / "build-icd/m2rg_icd.json",
                       help="ICD マニフェストのパス")
    parser.add_argument("--loader", type=Path, help="ローダーのパス")
    parser.add_argument("--loader-debug", action="store_true", help="詳細ログを有効化")
    args = parser.parse_args(argv)
    if args.plain:
        for key in ("VK_DRIVER_FILES", "VK_ICD_FILENAMES"):
            os.environ.pop(key, None)
        print("VK_DRIVER_FILES と VK_ICD_FILENAMES を外しました。")
    else:
        manifest = args.icd_json.resolve()
        if not check_manifest(manifest):
            return 1
        os.environ["VK_DRIVER_FILES"] = os.environ["VK_ICD_FILENAMES"] = str(manifest)
        print(f"VK_DRIVER_FILES={manifest} (旧ローダー互換で VK_ICD_FILENAMES にも同じ値を設定)")
    if args.loader_debug:
        os.environ["VK_LOADER_DEBUG"] = "all"

    if args.loader:
        loader = str(args.loader.resolve())
        if not args.loader.is_file():
            return missing_loader([loader])
    else:
        loader = find_loader()
        if not loader:
            return missing_loader(candidate_loader_paths(sys.platform, os.environ))
    print(f"ローダー {loader}", flush=True)
    if c.sizeof(P) != 8:
        print("64bit Python と64bit版ローダーを使用してください。")
        return 1
    try:
        version, rows = enumerate_devices(loader)
    except OSError as exc:
        print(f"{exc}\n64bit版か確認してください。SysWOW64 は32bit版です。")
        return missing_loader([loader] if args.loader else candidate_loader_paths(sys.platform, os.environ))
    except AttributeError as exc:
        print(f"ローダーの必須関数がありません {exc}")
        return 1
    except VulkanError as exc:
        print(exc)
        if exc.result == -9:
            if args.plain:
                print("ドライバなしの可能性があります (対象機では想定内)。")
            else:
                print("""マニフェストの library_path、DLLのパスと64bit版かどうかを確認してください。
既知問題 vkGetPhysicalDeviceSparseImageFormatProperties 未実装・未登録の場合、
Failed to find required entrypoints で ICD が除外されます。
API 1.4.357 に対するインターフェース版3の Interface version 5 or newer required は警告のみです。""")
        print("--loader-debug で詳細ログを確認してください。")
        if args.plain and exc.call == "vkEnumeratePhysicalDevices":
            print("vkCreateInstance は成功しました。")
            return 0
        return 1

    if version:
        print(f"ローダーバージョン {version}")
    print(f"物理デバイス {len(rows)} 件")
    for row in rows:
        print(("{deviceName} apiVersion={apiVersion} driverVersion={driverVersion} "
               "vendorID=0x{vendorID:04x} deviceID=0x{deviceID:04x} deviceType={deviceType}").format(**row))
    if args.plain:
        if not rows:
            print("ローダーは動くが使えるドライバなし (対象機では想定内)")
        return 0
    if any("M2RG" in row["deviceName"] for row in rows):
        print("LOADER ENUMERATION PASSED")
        return 0
    print("M2RG デバイスが見つかりません。環境変数とローダーの版を確認してください。")
    return 1


if __name__ == "__main__":
    sys.exit(main())
