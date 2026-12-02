"""Build/install the local macOS menu-bar app and an optional login launcher."""

import argparse
import json
import os
import plistlib
import shutil
import subprocess
import tempfile
from pathlib import Path


def build_icon(source: Path, destination: Path) -> None:
    with tempfile.TemporaryDirectory(prefix="flunky-icon-") as directory:
        iconset = Path(directory) / "FlunkyVoice.iconset"
        iconset.mkdir()
        for size in (16, 32, 128, 256, 512):
            for scale in (1, 2):
                pixels = str(size * scale)
                suffix = "@2x" if scale == 2 else ""
                subprocess.run(
                    [
                        "/usr/bin/sips",
                        "-z",
                        pixels,
                        pixels,
                        str(source),
                        "--out",
                        str(iconset / f"icon_{size}x{size}{suffix}.png"),
                    ],
                    check=True,
                    stdout=subprocess.DEVNULL,
                )
        subprocess.run(
            ["/usr/bin/iconutil", "-c", "icns", "-o", str(destination), str(iconset)],
            check=True,
        )


def create_desktop_shortcut(app: Path) -> Path:
    shortcut = Path.home() / "Desktop" / app.name
    if shortcut.is_symlink() and shortcut.resolve() == app:
        return shortcut
    shortcut.symlink_to(app, target_is_directory=True)
    return shortcut


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", type=Path, default=Path.cwd())
    parser.add_argument("--login", action="store_true", help="Open Flunky automatically at login")
    parser.add_argument(
        "--desktop-shortcut", action="store_true", help="Add an app shortcut to your Desktop"
    )
    args = parser.parse_args()
    if os.uname().sysname != "Darwin":
        raise SystemExit("This desktop app currently requires macOS.")
    repo = Path(__file__).resolve().parents[1]
    uv = shutil.which("uv")
    codex = shutil.which("codex")
    if not uv or not codex:
        raise SystemExit("Install uv and sign in to Codex CLI before installing the app.")
    app = Path.home() / "Applications" / "Flunky Voice.app"
    support = Path.home() / "Library" / "Application Support" / "Flunky" / "desktop"
    support.mkdir(parents=True, exist_ok=True, mode=0o700)
    subprocess.run([uv, "build", "--wheel"], cwd=repo, check=True)
    wheel = repo / "dist" / "flunky-0.1.0-py3-none-any.whl"
    runtime = support / "venv"
    if not runtime.exists():
        subprocess.run([uv, "venv", "--python", "3.13", str(runtime)], check=True)
    python = runtime / "bin" / "python"
    subprocess.run(
        [
            uv,
            "pip",
            "install",
            "--python",
            str(python),
            "--reinstall-package",
            "flunky",
            f"{wheel}[voice]",
        ],
        check=True,
    )
    subprocess.run([str(python), "-m", "cli.entry", "ai", "voice-setup"], check=True)
    macos = app / "Contents" / "MacOS"
    resources = app / "Contents" / "Resources"
    macos.mkdir(parents=True, exist_ok=True)
    resources.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [
            "swiftc",
            str(repo / "desktop" / "macos" / "FlunkyVoice.swift"),
            "-o",
            str(macos / "FlunkyVoice"),
            "-framework",
            "AppKit",
            "-framework",
            "AVFoundation",
            "-framework",
            "Carbon",
        ],
        check=True,
    )
    build_icon(repo / "desktop" / "macos" / "FlunkyVoice.png", resources / "FlunkyVoice.icns")
    info = {
        "CFBundleName": "Flunky Voice",
        "CFBundleDisplayName": "Flunky Voice",
        "CFBundleIdentifier": "com.flunky.voice",
        "CFBundleExecutable": "FlunkyVoice",
        "CFBundleIconFile": "FlunkyVoice.icns",
        "CFBundlePackageType": "APPL",
        "CFBundleVersion": "1",
        "CFBundleShortVersionString": "0.1.0",
        "LSUIElement": True,
        "LSMinimumSystemVersion": "13.0",
        "NSMicrophoneUsageDescription": "Flunky records your request only when you activate its keyboard shortcut.",
    }
    with (app / "Contents" / "Info.plist").open("wb") as stream:
        plistlib.dump(info, stream)
    (resources / "runtime.json").write_text(
        json.dumps(
            {
                "python": str(python),
                "codex": codex,
                "folder": str(args.project.expanduser().resolve()),
            }
        ),
        encoding="utf-8",
    )
    subprocess.run(["codesign", "--force", "--deep", "--sign", "-", str(app)], check=True)
    if args.login:
        launcher = Path.home() / "Library" / "LaunchAgents" / "com.flunky.voice.plist"
        launcher.parent.mkdir(parents=True, exist_ok=True)
        with launcher.open("wb") as stream:
            plistlib.dump(
                {
                    "Label": "com.flunky.voice",
                    "ProgramArguments": ["/usr/bin/open", "-g", str(app)],
                    "RunAtLoad": True,
                },
                stream,
            )
        target = f"gui/{os.getuid()}"
        subprocess.run(["launchctl", "bootout", f"{target}/com.flunky.voice"], capture_output=True)
        subprocess.run(["launchctl", "bootstrap", target, str(launcher)], check=True)
    else:
        subprocess.run(["open", str(app)], check=True)
    if args.desktop_shortcut:
        print(f"Desktop shortcut: {create_desktop_shortcut(app)}")
    print(f"Installed {app}. Shortcut: Control+A, then S.")


if __name__ == "__main__":
    main()
