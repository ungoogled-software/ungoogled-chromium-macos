#!/usr/bin/env python3
"""Build a test version of ungoogled-chromium for macOS on a Linux x86-64 PC.

Does the same steps as build.sh, in stages that can be run one at a time:

    ./build_linux.py arm64 --sdk-tarball ~/macos-sdk-26.5.tar.xz
    ./build_linux.py arm64 build package
    ./build_linux.py --resume

Rerunning `prepare` resets build/src, so `toolchain` must run after it.
See linux-cross/README.md.
"""

import argparse
import json
import os
import plistlib
import re
import shlex
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent
SRC_DIR = ROOT_DIR / "build" / "src"
OUT_DIR = SRC_DIR / "out" / "Default"
MAIN_REPO = ROOT_DIR / "ungoogled-chromium"
LINUX_CROSS = ROOT_DIR / "linux-cross"
LOG_DIR = ROOT_DIR / "build" / "logs"
SDK_ARGS = ROOT_DIR / "build" / "sdk-args.gn"
GN_ARGS = OUT_DIR / "args.gn"
FAST_ARGS = LINUX_CROSS / "args.fast.gn"
LLVM_BIN = SRC_DIR / "third_party" / "llvm-build" / "Release+Asserts" / "bin"
DEVTOOLS = SRC_DIR / "third_party" / "devtools-frontend" / "src"

STAGES = ("prepare", "toolchain", "configure", "build", "package")

# Where linux-cross/setup_tools.py installed esbuild, tsc and mig.
TOOLS_DIR = Path(os.environ.get("UCM_TOOLS", Path.home() / ".local/opt/ucm-tools"))
# Where SDK tarballs get unpacked. Outside the repository: the SDK is Apple's.
SDK_STORE = Path(os.environ.get("UCM_SDK", Path.home() / ".local/share/macos-sdk"))


def run(*cmd, cwd=None, env=None):
    """Run a command, echoing it first; stop the build if it fails."""
    cmd = [str(c) for c in cmd]
    print("+ " + shlex.join(cmd), flush=True)
    full_env = {**os.environ, **env} if env else None
    subprocess.run(cmd, cwd=cwd, env=full_env, check=True)


def replace_symlink(target, link):
    """Like `ln -sfn target link`."""
    if link.is_symlink() or link.is_file():
        link.unlink()
    elif link.is_dir():
        shutil.rmtree(link)
    link.symlink_to(target)


def native_esbuild():
    """Path of the native esbuild binary.

    npm's bin/esbuild is a Node.js wrapper; the build wants the real program,
    like Homebrew's /opt/homebrew/bin/esbuild.
    """
    wrapper = Path(shutil.which("esbuild")).resolve()
    for relative in ("../node_modules/@esbuild/linux-x64/bin/esbuild",
                     "../../@esbuild/linux-x64/bin/esbuild"):
        candidate = wrapper.parent / relative
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return candidate.resolve()
    sys.exit("native esbuild not found; run linux-cross/setup_tools.py")


def fix_homebrew_paths():
    """Point DevTools at the Linux esbuild and tsc.

    The macOS patches (fix-esbuild.patch, fix-typescript.patch) hard-code
    Homebrew paths. They stay as they are; this rewrites the patched files.
    """
    esbuild = str(native_esbuild())
    tsc = str(Path(shutil.which("tsc")).resolve())
    esbuild_js = DEVTOOLS / "scripts/build/esbuild.js"
    typescript_vars = DEVTOOLS / "scripts/build/typescript/typescript_vars.gni"
    plain_files = [
        DEVTOOLS / "scripts/build/ninja/bundle.gni",
        DEVTOOLS / "scripts/devtools_paths.py",
        DEVTOOLS / "third_party/typescript/typescript.py",
        typescript_vars,
    ]
    for path in plain_files:
        text = path.read_text()
        text = text.replace("/opt/homebrew/bin/esbuild", esbuild)
        text = text.replace("/opt/homebrew/bin/tsc", tsc)
        path.write_text(text)

    # esbuild.js builds the path with path.join('/', 'opt', 'homebrew', 'bin', binaryName).
    text = esbuild_js.read_text()
    new_text = re.sub(
        r"path\.join\(\s*'/',\s*'opt',\s*'homebrew',\s*'bin',\s*binaryName,\s*\)",
        lambda _: repr(esbuild), text)
    if new_text == text:
        sys.exit("esbuild.js: Homebrew path pattern not found; check fix-esbuild.patch")
    esbuild_js.write_text(new_text)

    # On a Linux host the host_os == "linux" branch is used; it points at a
    # prebuilt tsc that is not in the tree.
    text = typescript_vars.read_text()
    old = 'tsc_binary = "//third_party/typescript/linux-amd64/src/lib/tsc"'
    if text.count(old) != 1:
        sys.exit("typescript_vars.gni: linux tsc_binary line not found")
    typescript_vars.write_text(text.replace(old, f'tsc_binary = "{tsc}"'))

    for path in [esbuild_js, *plain_files]:
        if "/opt/homebrew" in path.read_text():
            sys.exit(f"Homebrew paths left in {path}")


def setup_hermetic_xcode(tarball):
    """Unpack the SDK tarball from export_sdk_from_mac.py and link it to where
    Chromium looks on non-Mac hosts (//build/mac_files/xcode_binaries).

    Returns the GN args that match the SDK.
    """
    tarball = Path(tarball).expanduser().resolve()
    if not tarball.is_file():
        sys.exit(f"SDK tarball not found: {tarball}")
    dest = SDK_STORE / tarball.name.removesuffix(".tar.xz")
    if not (dest / "xcode").is_dir():
        dest.mkdir(parents=True, exist_ok=True)
        run("tar", "-C", dest, "-xJf", tarball)

    developer = dest / "xcode/Contents/Developer"
    sdks = developer / "Platforms/MacOSX.platform/Developer/SDKs"
    with open(sdks / "MacOSX.sdk/System/Library/CoreServices/SystemVersion.plist", "rb") as f:
        system_version = plistlib.load(f)
    version = system_version["ProductVersion"]
    build = system_version["ProductBuildVersion"]

    # mac_sdk.gni looks for MacOSX<version>.sdk.
    replace_symlink("MacOSX.sdk", sdks / f"MacOSX{version}.sdk")
    (developer / "Toolchains/XcodeDefault.xctoolchain/usr/bin").mkdir(parents=True, exist_ok=True)
    (SRC_DIR / "build/mac_files").mkdir(parents=True, exist_ok=True)
    replace_symlink(dest / "xcode", SRC_DIR / "build/mac_files/xcode_binaries")

    return (f"# Hermetic Xcode: //build/mac_files/xcode_binaries -> {dest / 'xcode'}\n"
            f"use_system_xcode = false\n"
            f'mac_sdk_official_version = "{version}"\n'
            f'mac_sdk_official_build_version = "{build}"\n'
            f'mac_sdk_official_universal_version = "{version}"\n'
            f'mac_sdk_official_universal_build_version = "{build}"\n')


def stage_prepare(args):
    """Chromium source, pruning, patches, domain substitution."""
    shutil.rmtree(SRC_DIR / "out", ignore_errors=True)
    (ROOT_DIR / "build/download_cache").mkdir(parents=True, exist_ok=True)
    retrieve = (ROOT_DIR / "retrieve_and_unpack_resource.py", "-g", args.arch)
    try:
        run(*retrieve)
    except subprocess.CalledProcessError:
        # depot_tools installs its CIPD tools on first use, and gclient's
        # parallel downloads can race on that. A second run reuses the checkout.
        print("The source download failed; trying once more", flush=True)
        run(*retrieve)
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    run(sys.executable, MAIN_REPO / "utils/prune_binaries.py", SRC_DIR, MAIN_REPO / "pruning.list")
    run(sys.executable, MAIN_REPO / "utils/patches.py", "apply", SRC_DIR,
        MAIN_REPO / "patches", ROOT_DIR / "patches")
    run(sys.executable, MAIN_REPO / "utils/domain_substitution.py", "apply",
        "-r", MAIN_REPO / "domain_regex.list", "-f", MAIN_REPO / "domain_substitution.list",
        SRC_DIR)
    fix_homebrew_paths()


def stage_toolchain(args):
    """Linux host toolchain and the macOS SDK."""
    if not args.sdk_tarball:
        sys.exit("The toolchain stage needs --sdk-tarball (or UCM_SDK_TARBALL)")
    run(ROOT_DIR / "retrieve_and_unpack_resource.py", "-p", args.arch)
    SDK_ARGS.write_text(setup_hermetic_xcode(args.sdk_tarball))
    print(SDK_ARGS.read_text(), end="", flush=True)


def write_gn_args(args):
    """Write out/Default/args.gn from the flags files.

    The file is left alone when nothing changed, so that ninja does not
    regenerate its build files for nothing.
    """
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    parts = [MAIN_REPO / "flags.gn", ROOT_DIR / "flags.macos.gn",
             LINUX_CROSS / "args.linux-cross.gn", SDK_ARGS]
    if args.fast:
        parts.append(FAST_ARGS)
    target_cpu = "arm64" if args.arch == "arm64" else "x64"
    text = "".join(p.read_text() for p in parts) + f'target_cpu = "{target_cpu}"\n'
    if not GN_ARGS.is_file() or GN_ARGS.read_text() != text:
        GN_ARGS.write_text(text)
        print(f"Wrote {GN_ARGS}", flush=True)


def resume_settings(args):
    """For --resume: take the architecture and the profile from the configured
    build tree, so that a resumed build does not switch either by accident."""
    if not GN_ARGS.is_file() or not (OUT_DIR / "gn").is_file():
        sys.exit("Nothing to resume: build/src/out/Default is not configured yet")
    configured = GN_ARGS.read_text()
    arch = "arm64" if 'target_cpu = "arm64"' in configured else "x86_64"
    if args.arch not in (None, arch):
        sys.exit(f"The build tree is configured for {arch}, not {args.arch}")
    args.arch = arch
    if FAST_ARGS.read_text().splitlines()[0] in configured:
        args.fast = True
    print(f"Resuming the {arch} build ({'fast profile' if args.fast else 'release flags'})",
          flush=True)


def stage_configure(args):
    """GN args, the esbuild module, gn, bindgen, Crubit, gn gen."""
    write_gn_args(args)

    # Same esbuild module step as build.sh, with the Linux esbuild.
    version = subprocess.run(["esbuild", "--version"], check=True, text=True,
                             stdout=subprocess.PIPE).stdout.strip()
    module_prefix = ROOT_DIR / "build/esbuild-node"
    module = module_prefix / "node_modules/esbuild"
    package_json = module / "package.json"
    if not package_json.is_file() or json.loads(package_json.read_text())["version"] != version:
        run("npm", "install", "--prefix", module_prefix, "--no-save", "--package-lock=false",
            "--no-bin-links", "--ignore-scripts", "--omit=optional", "--no-audit", "--no-fund",
            f"esbuild@{version}")
    replace_symlink(module, DEVTOOLS / "node_modules/esbuild")

    # With CXX set, GN does not fetch its own pinned clang through cipd.
    run("./tools/gn/bootstrap/bootstrap.py", "-o", "out/Default/gn", "--skip-generate-buildfiles",
        cwd=SRC_DIR, env={"CC": str(LLVM_BIN / "clang"), "CXX": str(LLVM_BIN / "clang++"),
                          "AR": str(LLVM_BIN / "llvm-ar")})
    # Same as build.sh's ./tools/rust/build_bindgen.py, minus two Linux-only downloads.
    run(sys.executable, LINUX_CROSS / "build_bindgen_no_ncursesw.py", "--skip-test", cwd=SRC_DIR)
    run(ROOT_DIR / "build_crubit.sh")
    run("./out/Default/gn", "gen", "out/Default", "--fail-on-unused-args", cwd=SRC_DIR)


def stage_build(args):
    """ninja, with the output also written to build/logs/."""
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    log_path = LOG_DIR / f"ninja-{args.arch}-{time.strftime('%Y%m%d-%H%M')}.log"
    cmd = ["ninja", f"-j{args.jobs}", "-C", "out/Default", "chrome", "chromedriver"]
    print("+ " + shlex.join(cmd) + f"  (log: {log_path})", flush=True)
    with open(log_path, "wb") as log, subprocess.Popen(
            cmd, cwd=SRC_DIR, stdout=subprocess.PIPE, stderr=subprocess.STDOUT) as ninja:
        while chunk := ninja.stdout.read1(65536):
            sys.stdout.buffer.write(chunk)
            sys.stdout.buffer.flush()
            log.write(chunk)
    if ninja.returncode != 0:
        sys.exit(f"ninja failed with exit code {ninja.returncode}; see {log_path}")


def stage_package(args):
    """Chromium.app as a tarball (tar keeps the framework symlinks)."""
    tarball = ROOT_DIR / "build" / f"Chromium-{args.arch}-linux-cross.tar.gz"
    run("tar", "-C", OUT_DIR, "-I", "pigz", "-cf", tarball, "Chromium.app")
    print(f"Wrote {tarball} ({tarball.stat().st_size / 1e6:.0f} MB)", flush=True)


def main():
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("arch", nargs="?", choices=("arm64", "x86_64"),
                        help="target architecture (default: arm64)")
    parser.add_argument("stages", nargs="*", metavar="stage",
                        help=f"stages to run, in the order given (default: all): {' '.join(STAGES)}")
    parser.add_argument("--sdk-tarball", default=os.environ.get("UCM_SDK_TARBALL"),
                        help="tarball made by linux-cross/export_sdk_from_mac.py; "
                             "needed by the toolchain stage (env: UCM_SDK_TARBALL)")
    parser.add_argument("-j", "--jobs", type=int, default=int(os.environ.get("UCM_JOBS", "8")),
                        help="ninja jobs; Chromium needs about 2 GB RAM per job at peaks "
                             "(default: 8, env: UCM_JOBS)")
    parser.add_argument("--fast", action="store_true", default=os.environ.get("UCM_FAST") == "1",
                        help="configure without ThinLTO, PGO and symbols, see "
                             "linux-cross/args.fast.gn (env: UCM_FAST=1)")
    parser.add_argument("--resume", action="store_true",
                        help="continue a failed build: apply changes in the flags files, "
                             "then run the build and package stages; the architecture and "
                             "--fast are taken from the configured build tree")
    args = parser.parse_args()
    for stage in args.stages:
        if stage not in STAGES:
            parser.error(f"unknown stage: {stage}")
    if sys.platform != "linux":
        parser.error("this script is for Linux hosts; use build.sh on macOS")

    os.environ["UCM_TOOLS"] = str(TOOLS_DIR)
    os.environ["PATH"] = f"{TOOLS_DIR / 'npm/bin'}{os.pathsep}{os.environ['PATH']}"

    stages = args.stages or STAGES
    if args.resume:
        if args.stages:
            parser.error("--resume cannot be combined with stages")
        resume_settings(args)
        write_gn_args(args)
        stages = ("build", "package")
    args.arch = args.arch or "arm64"

    for stage in stages:
        print(f"=== {stage} ===", flush=True)
        globals()[f"stage_{stage}"](args)


if __name__ == "__main__":
    main()
