#!/usr/bin/env python3
"""Run on the Mac: unpack, ad-hoc sign and launch a Linux-built Chromium.app.

    test_on_mac.py Chromium-arm64-linux-cross.tar.gz [dest_dir]

The app is unpacked into the current directory unless dest_dir is given. It
starts with a new, temporary profile and a mock keychain, so the existing
profile and keychain are not touched.
The script then waits: Enter quits the app and deletes the app and the
profile, Ctrl-C leaves everything in place.
"""

import argparse
import shlex
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path


def run(*cmd, check=True):
    print("+ " + " ".join(str(c) for c in cmd), flush=True)
    return subprocess.run([str(c) for c in cmd], check=check)


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("tarball", type=Path)
    parser.add_argument("dest_dir", nargs="?", type=Path, default=Path.cwd())
    args = parser.parse_args()
    if sys.platform != "darwin":
        parser.error("this script must run on macOS")

    dest_dir = args.dest_dir.resolve()
    app = dest_dir / "Chromium.app"
    dest_dir.mkdir(parents=True, exist_ok=True)
    if app.exists():
        shutil.rmtree(app)
    run("tar", "-xzf", args.tarball, "-C", dest_dir)

    # Only set if the tarball came through a browser or AirDrop.
    subprocess.run(["xattr", "-dr", "com.apple.quarantine", str(app)],
                   check=False, stderr=subprocess.DEVNULL)
    run("codesign", "--force", "--deep", "--sign", "-", app)
    run("codesign", "--verify", "--deep", "--strict", "--verbose=2", app)
    binary = app / "Contents/MacOS/Chromium"
    run(binary, "--version")

    profile = Path(tempfile.mkdtemp(prefix="ucm-profile-"))
    # The mock keychain keeps test builds away from the "Chromium Safe Storage"
    # key of the real profile, and avoids a keychain prompt for every new build.
    command = [str(binary), f"--user-data-dir={profile}", "--use-mock-keychain"]
    print("+ " + " ".join(command), flush=True)
    # Its own session, so that Ctrl-C here does not also stop the browser.
    browser = subprocess.Popen(command, stdin=subprocess.DEVNULL,
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                               start_new_session=True)

    print()
    print("Chromium is running.")
    print("  Enter:  quit it and delete the app and the test profile")
    print("  Ctrl-C: stop here and leave everything in place")
    try:
        input()
    except (KeyboardInterrupt, EOFError):
        print()
        print("Left in place. To clean up after quitting Chromium:")
        print(f"  rm -rf {shlex.quote(str(app))}")
        print(f"  rm -rf {shlex.quote(str(profile))}")
        return

    if browser.poll() is None:
        browser.terminate()
        try:
            browser.wait(timeout=20)
        except subprocess.TimeoutExpired:
            browser.kill()
            browser.wait()
    shutil.rmtree(app, ignore_errors=True)
    shutil.rmtree(profile, ignore_errors=True)
    print(f"Removed {app} and {profile}")


if __name__ == "__main__":
    main()
