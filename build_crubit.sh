#!/usr/bin/env bash

set -eux

# Builds Crubit's cc_bindings_from_rs and rs_bindings_from_cc with the Rust and
# LLVM toolchains in the Chromium source tree, and installs them to the bin
# directory of `rust_crubit_root` (see flags.macos.gn).

_root_dir="$(dirname "$($(command -v greadlink || echo readlink) -f "$0")")"
_src_dir="$_root_dir/build/src"
_rust_dir="$_src_dir/third_party/rust-toolchain"
_llvm_dir="$_src_dir/third_party/llvm-build/Release+Asserts"
_crubit_root="$_rust_dir/crubit"
_crubit_src="$_crubit_root/lib/third_party/crubit"
_crubit_target_dir="$_src_dir/out/crubit"

# cc_bindings_from_rs dynamically links librustc_driver and libLLVM, which are
# located in rustc/lib of the Rust toolchain (i.e. ../../rustc/lib relative to
# $_crubit_root/bin).
if [[ "$(uname -s)" == "Darwin" ]]; then
  _rpath='@loader_path/../../rustc/lib'
else
  _rpath='$ORIGIN/../../rustc/lib'
fi
CARGO_HOME="$_crubit_target_dir/cargo_home" \
RUSTC="$_rust_dir/bin/rustc" \
RUSTFLAGS="-Clink-args=-Wl,-rpath,$_rpath" \
  "$_rust_dir/bin/cargo" build --release --locked \
    -p cc_bindings_from_rs --bin cc_bindings_from_rs \
    --manifest-path "$_crubit_src/Cargo.toml" \
    --target-dir "$_crubit_target_dir"

mkdir -p "$_crubit_root/bin"
cp "$_crubit_target_dir/release/cc_bindings_from_rs" "$_crubit_root/bin/"

# Make sure the runtime dependencies can be found
"$_crubit_root/bin/cc_bindings_from_rs" --help > /dev/null

# rs_bindings_from_cc links the static Clang libraries of the LLVM toolchain.
# Crubit follows the Clang API of LLVM's main branch; build_crubit.patch adapts
# it to the LLVM release in use. Crubit's own CMake project then prepares the
# libraries and runs Cargo.
if ! patch -d "$_crubit_src" -p1 -R -s -f --dry-run < "$_root_dir/build_crubit.patch" > /dev/null; then
  patch -d "$_crubit_src" -p1 < "$_root_dir/build_crubit.patch"
fi
_crubit_cmake_dir="$_crubit_target_dir/cmake"
# On macOS, the C++ standard library headers of the LLVM toolchain are newer
# than the system's libc++ that the tool links against, so the headers of the
# SDK are used instead. build_crubit.patch passes these flags on to Cargo.
_crubit_cxx_flags=""
if [[ "$(uname -s)" == "Darwin" ]]; then
  _crubit_cxx_flags="-stdlib++-isystem $(xcrun --show-sdk-path)/usr/include/c++/v1"
fi
CC="$_llvm_dir/bin/clang" \
CXX="$_llvm_dir/bin/clang++" \
  cmake -G Ninja \
    -S "$_crubit_src/cmake/rs_bindings_from_cc" \
    -B "$_crubit_cmake_dir" \
    -DCRUBIT_LLVM_ROOT="$_llvm_dir" \
    -DCRUBIT_CARGO="$_rust_dir/bin/cargo" \
    -DCMAKE_CXX_FLAGS="$_crubit_cxx_flags"
CARGO_HOME="$_crubit_target_dir/cargo_home" \
RUSTC="$_rust_dir/bin/rustc" \
  cmake --build "$_crubit_cmake_dir"

cp "$_crubit_cmake_dir/bin/rs_bindings_from_cc" "$_crubit_root/bin/"
"$_crubit_root/bin/rs_bindings_from_cc" --help > /dev/null
