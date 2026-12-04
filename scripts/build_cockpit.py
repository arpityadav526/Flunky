"""Build a local macOS Flunky Cockpit review app without replacing an installed app."""

import argparse
import json
import os
import plistlib
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path


def build(output: Path) -> None:
    if sys.platform != "darwin":
        raise SystemExit("Flunky Cockpit is a native macOS app. Build it on macOS.")
    output = output.expanduser().absolute()
    if output.suffix != ".app" or output.exists() or output.is_symlink():
        raise SystemExit("Choose a new output path ending in .app.")
    repo = Path(__file__).resolve().parents[1]
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent, prefix=".flunky-cockpit-") as tmp:
        app = Path(tmp) / output.name
        binary = app / "Contents" / "MacOS" / "FlunkyCockpit"
        resources = app / "Contents" / "Resources"
        binary.parent.mkdir(parents=True)
        resources.mkdir()
        target = subprocess.check_output(["/usr/bin/uname", "-m"], text=True).strip()
        subprocess.run(
            [
                "/usr/bin/xcrun",
                "swiftc",
                "-parse-as-library",
                "-target",
                f"{target}-apple-macos13.0",
                str(repo / "desktop" / "macos" / "FlunkyCockpit.swift"),
                "-o",
                str(binary),
            ],
            check=True,
        )
        with (app / "Contents" / "Info.plist").open("wb") as stream:
            plistlib.dump(
                {
                    "CFBundleName": "Flunky Cockpit",
                    "CFBundleDisplayName": "Flunky Cockpit",
                    "CFBundleIdentifier": "com.flunky.cockpit",
                    "CFBundleExecutable": binary.name,
                    "CFBundlePackageType": "APPL",
                    "CFBundleVersion": "1",
                    "CFBundleShortVersionString": "0.1.0",
                    "LSMinimumSystemVersion": "13.0",
                    "NSHighResolutionCapable": True,
                },
                stream,
            )
        # Finder does not load shell startup files. Preserve the tool lookup path
        # used to build this particular app; do not run login scripts at launch.
        (resources / "runtime.json").write_text(
            json.dumps(
                {
                    "python": sys.executable,
                    "path": os.environ.get("PATH", os.defpath),
                    "folder": str(repo),
                }
            ),
            encoding="utf-8",
        )
        subprocess.run(["/usr/bin/codesign", "--sign", "-", str(app)], check=True)
        shutil.move(app, output)
    print(output)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path("build/Flunky Cockpit.app"))
    build(parser.parse_args().output)


if __name__ == "__main__":
    main()
