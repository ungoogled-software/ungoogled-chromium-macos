#!/usr/bin/env python3
"""Run Chromium's tools/rust/build_bindgen.py on a Linux host without ncursesw
or the Debian sysroot.

On Linux hosts build_bindgen.py downloads a static ncursesw from CIPD
(chrome-infra-packages), whose domain ungoogled-chromium's domain
substitution has rewritten. ncursesw is not needed with the LLVM this build uses:
it does not link terminfo (`llvm-config --system-libs --link-static` lists no
tinfo/ncurses), and build_bindgen.py only adds -I/-L search paths for it,
which it skips when the fetch returns None. So skip the fetch; nothing else
changes and no request is made.

Usage (from the Chromium src dir): build_bindgen_no_ncursesw.py [build_bindgen args...]
"""

import os
import sys

src_dir = os.getcwd()
script = os.path.join(src_dir, "tools", "rust", "build_bindgen.py")
if not os.path.isfile(script):
    sys.exit(f"Run from the Chromium src dir: {script} not found")
sys.path.insert(0, os.path.dirname(script))
sys.argv[0] = script

import build_bindgen  # pylint: disable=wrong-import-position
import host_tools  # pylint: disable=wrong-import-position

if not hasattr(build_bindgen, "FetchNcurseswLibrary"):
    sys.exit("build_bindgen.FetchNcurseswLibrary is gone; review this wrapper")
build_bindgen.FetchNcurseswLibrary = lambda: None

# host_tools builds Linux host tools against Chromium's Debian bullseye
# sysroot (downloaded by build_rust.py, which this build does not run) so that
# toolchain packages run on old distros. bindgen only runs on this machine, so
# build against the host system instead, like use_sysroot = false does for
# Chromium's own host tools.
if not hasattr(host_tools, "GetHostDebianSysroot"):
    sys.exit("host_tools.GetHostDebianSysroot is gone; review this wrapper")
host_tools.GetHostDebianSysroot = lambda: "/"
sys.exit(build_bindgen.main())
