# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Overview

This repository provides a Python script and GitHub Actions workflow for building Skia static libraries for multiple platforms (macOS, iOS, visionOS, Windows, Linux, WASM). It automates build environment setup, Skia repository cloning, GN argument configuration, and compilation.

## Build Commands

Prerequisites: ninja, python3, cmake. On Windows, LLVM must be installed at `C:\Program Files\LLVM\`. On Linux, install build dependencies: `libfontconfig1-dev libgl1-mesa-dev libglu1-mesa-dev libx11-xcb-dev libwayland-dev`.

```bash
# May need to increase file limit on macOS first
ulimit -n 2048

# Build libraries directly
python3 build-skia.py mac                          # macOS universal (arm64 + x86_64)
python3 build-skia.py ios                          # iOS (arm64 + x86_64 simulator)
python3 build-skia.py visionos                     # visionOS (arm64)
python3 build-skia.py win                          # Windows x64
python3 build-skia.py linux                        # Linux x64
python3 build-skia.py wasm                         # WebAssembly (Ganesh/WebGL)
python3 build-skia.py wasm -variant graphite -branch chrome/m158  # WebAssembly, Graphite on WebGPU
python3 build-skia.py xcframework                  # Apple XCFramework (macOS + iOS)

# Options
python3 build-skia.py <platform> -config Debug    # Debug build (default: Release)
python3 build-skia.py <platform> -branch chrome/m130  # Specific Skia branch
python3 build-skia.py <platform> --shallow        # Shallow clone
python3 build-skia.py <platform> -archs x86_64,arm64  # Specific architectures
python3 build-skia.py win -crt MD                 # Windows dynamic CRT (/MD; default MT)
python3 build-skia.py win -archs arm64             # Windows on ARM (cross-compiled from x64)
python3 build-skia.py mac -mac-min-version 12.0   # Override macOS deployment target (also: -ios-min-version, -visionos-min-version)

# Windows (use py -3 or the build-win.sh helper)
py -3 build-skia.py win -config Release -branch chrome/m130
```

**Makefile shortcuts (from macOS):**
```bash
make skia-mac           # Build macOS libraries
make skia-ios           # Build iOS libraries
make skia-wasm          # Build WASM libraries
make skia-wasm-graphite # Build WASM Graphite/WebGPU libraries (chrome/m158)
make example-wasm-graphite  # Build Graphite/WebGPU browser example (example/wasm-graphite)
make serve-wasm-graphite    # Serve it on localhost:8080 (needs a WebGPU browser)
make skia-xcframework   # Build XCFramework
make example-mac        # Build and run example (./example/build-mac/example)
make example-wasm       # Build WASM example
make serve-wasm         # Serve WASM example on localhost:8080
make clean              # Remove build directory
```

## Architecture

**build-skia.py** - Main build script containing:
- `SkiaBuildScript` class orchestrating the entire build process
- GN argument constants (`RELEASE_GN_ARGS`, `PLATFORM_GN_ARGS`) defining Skia build configuration
- `LIBS` dict specifying which libraries to build per platform
- `PACKAGE_DIRS` defining which headers to copy to output

**Build output structure:**
```
build/
├── src/skia/          # Cloned Skia source
├── tmp/               # depot_tools, intermediate builds
├── include/           # Packaged headers
├── mac/lib/           # macOS libraries
├── ios/lib/           # iOS libraries (per-arch)
├── visionos/lib/      # visionOS libraries (arm64)
├── win-gpu/lib/       # Windows libraries (/MT static CRT; incl. ANGLE DLLs + import libs)
├── win-gpu-md/lib/    # Windows libraries (/MD dynamic CRT, built with -crt MD)
├── linux/lib/         # Linux libraries
├── wasm/lib/          # WASM libraries
├── wasm-graphite/     # WASM Graphite: lib/, emdawnwebgpu/, metadata.json
└── xcframework/       # XCFramework output
```

**Key configuration:**
- `USE_LIBGRAPHEME` constant (line 81) toggles between libgrapheme and ICU for Unicode
- `MAC_MIN_VERSION` / `IOS_MIN_VERSION` / `VISIONOS_MIN_VERSION` are the default deployment targets, overridable with `-mac-min-version` etc. They are applied to the GN build via `-target` flags and to Dawn's CMake sub-build via `MACOSX_DEPLOYMENT_TARGET` / `SKIA_IOS_MIN_VERSION` / `SKIA_VISIONOS_MIN_VERSION` env vars (the latter two read by code that `patches/apply_dawn_ios_visionos.py` injects) — Dawn otherwise inherits the build host's OS as its minimum (gh issue #13)
- `EXCLUDE_DEPS` lists Skia dependencies to skip during sync
- `-crt {MT,MD}` selects the Windows CRT linkage (default MT). MD outputs to `win-gpu-md/` dirs and CI publishes them as `skia-build-win-x64-gpu-md-*.zip`. `patch_dawn_crt_runtime()` rewrites Skia's `third_party/dawn/cmake_utils.py` (MultiThreaded vs MultiThreadedDLL) to match, bidirectionally, since the checkout is shared between MT/MD builds
- Windows arm64 (`-archs arm64`) is cross-compiled from an x64 host (needs the VS ARM64 build tools), into `win-gpu[-md]/lib/<config>/arm64/`. Skia's GN adds `--target=arm64-windows` itself, but its Dawn CMake sub-build doesn't, so `patch_dawn_windows_arm64_target()` injects `--target=arm64-pc-windows-msvc` into `cmake_utils.py` for arm64, and points CMake at the host's (not the target's) SDK `rc.exe`/`mt.exe`, since arm64 binaries can't run on x64. A Dawn CMake dir configured before that patch caches the old rc.exe: delete `build/tmp/skia/win_*_arm64_*/cmake_dawn`. CI runs it on `windows-2022` as `skia-build-win-arm64-gpu[-md]-*.zip`
- Windows GPU builds enable ANGLE (`skia_use_angle=true`, except arm64 where GL is off). `libEGL.dll`/`libGLESv2.dll` + import libs are copied next to the Skia libs; ANGLE headers are packaged to `build/include/angle/`

## WASM Graphite (WebGPU)

`-variant graphite` (wasm only) builds Graphite's Dawn backend against **emdawnwebgpu**, Dawn's Emscripten bindings, instead of Dawn native: the browser provides WebGPU. Approach and patches come from React Native Skia (MIT); see `patches/wasm-graphite/README.md`.
- `apply_wasm_graphite_patches()` applies `patches/wasm-graphite/*.patch` in sorted order and fails if one does not apply. They target `chrome/m158`.
- `build_emdawnwebgpu_package()` generates `build/wasm-graphite/emdawnwebgpu/` from Skia's pinned Dawn before `gn gen`; GN's `skia_emdawnwebgpu_dir` points at it.
- `WASM_GRAPHITE_GN_ARGS` is appended last (GN keeps the last value of a repeated arg): Ganesh/WebGL off, Dawn on, no pthreads, `-sSUPPORT_LONGJMP=wasm`, libgrapheme instead of ICU (`uses_libgrapheme()`/`libs()` swap in `libskunicode_libgrapheme.a` and skip `icudtl.dat`).
- On wasm Graphite never blocks (`fTick` is null), so the `Context` must outlive submitted GPU work; destroying it early is a fatal error.
- `example/wasm-graphite/` draws an animated scene into a `<canvas>` WebGPU surface. Its CMake reads flags/defines/libraries from `metadata.json` and requires the matching Emscripten; the Makefile uses Skia's bundled emsdk.
- `metadata.json` records the Emscripten version, cflags, defines and ldflags a consumer must match. Link with `--use-port=emdawnwebgpu/emdawnwebgpu.port.py`.
- The default `-variant gpu` wasm build is Ganesh/WebGL; it compiles Graphite core but no Graphite GPU backend.
- In CI it is an `experimental` matrix job (`continue-on-error`), so on branches its patches don't fit it fails without blocking the release.

## visionOS Support

visionOS builds use a workaround because **GN (Google's build tool) doesn't recognize visionOS/xros as a valid target OS**. This causes assertion failures in Skia's GN files (e.g., `third_party/zlib/BUILD.gn`).

**Our approach:** Use `target_os = "ios"` with explicit visionOS SDK and compiler flags:
- `-target arm64-apple-xros1.0` tells clang to use the visionOS target triple
- `-isysroot <path>` explicitly points to the visionOS SDK (obtained via `xcrun --sdk xros --show-sdk-path`)

The explicit sysroot is critical because `target_os = "ios"` causes GN to use the iOS SDK, but the iOS SDK's libc++ marks many functions as unavailable for visionOS (e.g., `__libcpp_verbose_abort`, `pthread_mutexattr_init`).

This approach was informed by research into:
- [react-native-skia #2280](https://github.com/Shopify/react-native-skia/issues/2280) - visionOS support blocked by GN limitations
- [react-native-webgpu #90](https://github.com/wcandillon/react-native-webgpu/pull/90) - successfully supports visionOS using CMake instead of GN

**Alternative approach (not used):** Build with CMake instead of GN, like react-native-webgpu does for Dawn. This would require significant changes to the build script.

## CI

The GitHub Actions workflow (`.github/workflows/build-skia.yml`) builds all platforms in parallel and creates releases tagged with the Skia branch name.

**Workflow inputs:**
- `skia_branch` - Skia branch to build (default: `chrome/m158`)
- `platforms` - Platforms to build, comma-separated or `all` (default: `all`)
- `skip_release` - Skip creating release, useful for testing (default: `false`)
- `test_mode` - Skip actual build, create dummy files (default: `false`)

```bash
# Build all platforms and create release
gh workflow run build-skia.yml

# Build specific platform(s) without release
gh workflow run build-skia.yml -f platforms=visionos -f skip_release=true
gh workflow run build-skia.yml -f platforms=mac,ios -f skip_release=true

# Build with different Skia branch
gh workflow run build-skia.yml -f skia_branch=chrome/m159

# Check CI status
gh run list
gh run view <run-id> --log-failed

# Create XCFramework from existing release (without rebuilding)
gh workflow run create-xcframework.yml -f release_tag=chrome/m158
```
