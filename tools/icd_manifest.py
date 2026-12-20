"""Generate a loader manifest for the x64 enumeration stub."""
import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from m2rg.icd_caps import MANIFEST_PATH, load_manifest, validate_manifest

DEFAULT_LIBRARY = r".\m2rg_icd.dll"


def build_manifest(capabilities, library_path=DEFAULT_LIBRARY):
    errors = validate_manifest(capabilities)
    if errors:
        raise ValueError("\n".join(errors))
    version = capabilities["declared"]["api_version"]
    if version != "1.4.357" or version != capabilities["source_measurement"]["api_version"]:
        raise ValueError("API version must match the stub and M2 measurement")
    if not library_path.strip() or "\0" in library_path:
        raise ValueError("invalid library path")
    return {"file_format_version": "1.0.0",
            "ICD": {"library_path": library_path, "api_version": version}}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--capabilities", type=Path, default=MANIFEST_PATH)
    parser.add_argument("--library-path", default=DEFAULT_LIBRARY)
    parser.add_argument("-o", "--output", type=Path)
    args = parser.parse_args(argv)
    try:
        data = build_manifest(load_manifest(args.capabilities), args.library_path)
        content = json.dumps(data, indent=2) + "\n"
        if args.output:
            args.output.write_text(content, encoding="utf-8")
        else:
            sys.stdout.write(content)
    except (ValueError, OSError, KeyError, TypeError, AttributeError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
