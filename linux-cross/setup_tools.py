#!/usr/bin/env python3
"""Run once on the Linux PC (no root needed).

Installs into $UCM_TOOLS (default ~/.local/opt/ucm-tools) the tools that the
macOS build takes from Homebrew or Xcode:
  - esbuild and tsc (npm), used to build DevTools
  - Apple's mig, built from Mark Mentovai's cross-platform port, used by crashpad
"""

import os
import subprocess
from pathlib import Path

TOOLS_DIR = Path(os.environ.get("UCM_TOOLS", Path.home() / ".local/opt/ucm-tools"))
MIG_REPO = "https://github.com/markmentovai/bootstrap_cmds"
# From the cross_platform branch.
MIG_REVISION = "f337e600741638896fb6056ce87c6479f74b89a3"


def run(*cmd, cwd=None):
    print("+ " + " ".join(str(c) for c in cmd), flush=True)
    subprocess.run([str(c) for c in cmd], cwd=cwd, check=True)


def main():
    run("npm", "install", "-g", "--prefix", TOOLS_DIR / "npm", "esbuild", "typescript")

    mig_bin = TOOLS_DIR / "mig/bin"
    if not all(os.access(mig_bin / tool, os.X_OK) for tool in ("mig", "migcom")):
        mig_src = TOOLS_DIR / "src/bootstrap_cmds"
        if not mig_src.is_dir():
            run("git", "init", "--quiet", mig_src)
            run("git", "fetch", "--depth", "1", MIG_REPO, MIG_REVISION, cwd=mig_src)
            run("git", "checkout", "--quiet", "FETCH_HEAD", cwd=mig_src)
        run("autoreconf", "--install", cwd=mig_src)
        run("./configure", f"--prefix={TOOLS_DIR / 'mig'}", cwd=mig_src)
        run("make", f"-j{os.cpu_count()}", cwd=mig_src)
        run("make", "install", cwd=mig_src)

    run(TOOLS_DIR / "npm/bin/esbuild", "--version")
    run(TOOLS_DIR / "npm/bin/tsc", "--version")
    print(f"mig: {mig_bin / 'mig'}, {mig_bin / 'migcom'}")


if __name__ == "__main__":
    main()
