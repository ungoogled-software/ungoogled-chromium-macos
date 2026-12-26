#!/usr/bin/env python3
"""Run on the Mac, once per SDK version.

Packs the macOS SDK and Xcode's version.plist into macos-sdk-<version>.tar.xz
for build_linux.py. Keep the tarball private: Apple's SDK license applies.

    export_sdk_from_mac.py [out_dir] [sdk_path]

sdk_path defaults to xcrun's macosx SDK; pass the same path as build.sh -s
(e.g. /Library/Developer/CommandLineTools/SDKs/MacOSX26.5.sdk) to match it.
"""

import argparse
import os
import plistlib
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path


def output_of(*cmd):
    return subprocess.run(cmd, check=True, text=True, stdout=subprocess.PIPE).stdout.strip()


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("out_dir", nargs="?", default=".", type=Path)
    parser.add_argument("sdk_path", nargs="?", type=Path)
    args = parser.parse_args()
    if sys.platform != "darwin":
        parser.error("this script must run on macOS")

    developer_dir = Path(output_of("xcode-select", "-p"))
    if args.sdk_path:
        settings = args.sdk_path / "SDKSettings.plist"
        if not settings.is_file():
            parser.error(f"not a macOS SDK: {args.sdk_path}")
        with open(settings, "rb") as f:
            sdk_version = plistlib.load(f)["Version"]
        sdk_path = args.sdk_path
    else:
        sdk_path = Path(output_of("xcrun", "--sdk", "macosx", "--show-sdk-path"))
        sdk_version = output_of("xcrun", "--sdk", "macosx", "--show-sdk-version")

    tarball = args.out_dir.resolve() / f"macos-sdk-{sdk_version}.tar.xz"
    with tempfile.TemporaryDirectory() as staging:
        contents = Path(staging) / "xcode/Contents"
        sdks = contents / "Developer/Platforms/MacOSX.platform/Developer/SDKs"
        sdks.mkdir(parents=True)

        version_plist = developer_dir.parent / "version.plist"  # Xcode.app/Contents/version.plist
        if version_plist.is_file():
            shutil.copy(version_plist, contents / "version.plist")
        else:
            # Command Line Tools only: Chromium needs an Xcode version; use the SDK's.
            print(f"No Xcode found; writing a version.plist that reports {sdk_version}",
                  file=sys.stderr)
            with open(contents / "version.plist", "wb") as f:
                plistlib.dump({"CFBundleShortVersionString": sdk_version,
                               "ProductBuildVersion": "CLT"}, f)

        subprocess.run(["cp", "-a", str(sdk_path.resolve()), str(sdks / "MacOSX.sdk")], check=True)
        # COPYFILE_DISABLE keeps ._* AppleDouble files out of the tarball.
        subprocess.run(["tar", "-C", staging, "-cJf", str(tarball), "xcode"], check=True,
                       env={**os.environ, "COPYFILE_DISABLE": "1"})

    print(f"Wrote {tarball}")
    print(f"Copy it to the Linux PC, e.g.: scp '{tarball}' linuxpc:")


if __name__ == "__main__":
    main()
