#!/usr/bin/env python3

"""
build-skia.py

This script automates the process of building Skia libraries for various platforms
(macOS, iOS, visionOS, Windows, Linux, and WebAssembly). It handles the setup of the build environment, cloning
of the Skia repository, configuration of build parameters, and compilation of the
libraries. The script also includes functionality for creating universal binaries
for macOS and a Swift Package and XCFramework for iOS.

Usage:
    python3 build-skia.py <platform> [options]

For detailed usage instructions, run:
    python3 build-skia.py --help

Copyright (c) 2024-2026 Oli Larkin

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
"""

import argparse
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

# Define ANSI color codes
class Colors:
    HEADER = '\033[95m'
    OKBLUE = '\033[94m'
    OKCYAN = '\033[96m'
    OKGREEN = '\033[92m'
    WARNING = '\033[93m'
    FAIL = '\033[91m'
    ENDC = '\033[0m'
    BOLD = '\033[1m'
    UNDERLINE = '\033[4m'

def colored_print(message, color):
    print(f"{color}{message}{Colors.ENDC}")

# Shared constants
BASE_DIR = Path(__file__).resolve().parent / "build"
DEPOT_TOOLS_PATH = BASE_DIR / "tmp" / "depot_tools"
DEPOT_TOOLS_URL = "https://chromium.googlesource.com/chromium/tools/depot_tools.git"
SKIA_GIT_URL = "https://github.com/google/skia.git"
SKIA_SRC_DIR = BASE_DIR / "src" / "skia"
TMP_DIR = BASE_DIR / "tmp" / "skia"
ACTIVATE_EMSDK_PATH = SKIA_SRC_DIR / "bin" / "activate-emsdk"

# Platform-specific library directories
MAC_LIB_DIR = BASE_DIR / "mac" / "lib"
IOS_LIB_DIR = BASE_DIR / "ios" / "lib"
WASM_LIB_DIR = BASE_DIR / "wasm" / "lib"
WIN_LIB_DIR = BASE_DIR / "win" / "lib"
LINUX_LIB_DIR = BASE_DIR / "linux" / "lib"

# Default minimum OS versions (overridable with -mac-min-version etc.)
MAC_MIN_VERSION = "11.0"  # Dawn requires macOS 11.0+ for C++ atomic wait/notify
IOS_MIN_VERSION = "14.0"  # Dawn requires iOS 14.0+ for C++ atomic wait/notify
VISIONOS_MIN_VERSION = "1.0"

# Unicode backend configuration
USE_LIBGRAPHEME = False  # Set to True to use libgrapheme instead of ICU

# Shared libraries
LIBS = {
    "mac": [
        "libskia.a", "libskottie.a", "libskshaper.a", "libsksg.a",
        "libskparagraph.a", "libsvg.a", "libskunicode_core.a",
        "libskunicode_libgrapheme.a" if USE_LIBGRAPHEME else "libskunicode_icu.a"
    ],
    "ios": [
        "libskia.a", "libskottie.a", "libsksg.a", "libskshaper.a",
        "libskparagraph.a", "libsvg.a", "libskunicode_core.a",
        "libskunicode_libgrapheme.a" if USE_LIBGRAPHEME else "libskunicode_icu.a"
    ],
    "visionos": [
        "libskia.a", "libskottie.a", "libsksg.a", "libskshaper.a",
        "libskparagraph.a", "libsvg.a", "libskunicode_core.a",
        "libskunicode_libgrapheme.a" if USE_LIBGRAPHEME else "libskunicode_icu.a"
    ],
    "win": [
        "skia.lib", "skottie.lib", "sksg.lib", "skshaper.lib",
        "skparagraph.lib", "svg.lib", "skunicode_core.lib",
        "skunicode_libgrapheme.lib" if USE_LIBGRAPHEME else "skunicode_icu.lib"
    ],
    "wasm": [
        "libskia.a", "libskottie.a", "libskshaper.a", "libsksg.a",
        "libskparagraph.a", "libsvg.a", "libskunicode_core.a",
        "libskunicode_libgrapheme.a" if USE_LIBGRAPHEME else "libskunicode_icu.a"
    ],
    "linux": [
        "libskia.a", "libskottie.a", "libskshaper.a", "libsksg.a",
        "libskparagraph.a", "libsvg.a", "libskunicode_core.a",
        "libskunicode_libgrapheme.a" if USE_LIBGRAPHEME else "libskunicode_icu.a"
    ]
}

# Additional libraries for GPU variant (Dawn)
GPU_LIBS = {
    "mac": ["libdawn_combined.a"],
    "ios": ["libdawn_combined.a"],  # Dawn for WebGPU support
    "visionos": ["libdawn_combined.a"],  # Dawn for WebGPU support
    "win": ["dawn_combined.lib"],
    "wasm": [],  # WASM uses browser WebGPU
    "linux": ["libdawn_combined.a"],
}

# ANGLE shared libraries (Windows gpu variant, GL-capable archs only).
# angle_libs is a group appended to Skia's BUILD.gn by patch_angle_build_gn() —
# Skia only references //third_party/angle2 from test tools, so without it GN
# never generates the libEGL/libGLESv2 targets in official builds.
ANGLE_NINJA_TARGETS = ["angle_libs"]
ANGLE_FILES_WIN = ["libEGL.dll", "libEGL.dll.lib", "libGLESv2.dll", "libGLESv2.dll.lib"]

# Directories to package
PACKAGE_DIRS = [
    "include",
    "modules/skottie",
    "modules/skparagraph",
    "modules/skshaper",
    "modules/skresources",
    "modules/sksg",
    "modules/skunicode",
    "modules/skcms",
    "modules/svg",
    "src/core",
    "src/base",
    "src/utils",
    "src/xml",
    # Dawn headers for Graphite WebGPU backend
    "third_party/externals/dawn/include",
    # "third_party/externals/icu/source/common/unicode"
]

EXCLUDE_DEPS = [
    "third_party/externals/emsdk",
    "third_party/externals/v8",
    "third_party/externals/oboe",
    "third_party/externals/imgui",
    "third_party/externals/dng_sdk",
    "third_party/externals/microhttpd",
]

DONT_PACKAGE = [
    "android"
]

BASIC_GN_ARGS = """
cc = "clang"
cxx = "clang++"
"""

# Shared GN args
RELEASE_GN_ARGS = f"""
skia_use_system_libjpeg_turbo = false
skia_use_system_libpng = false
skia_use_system_zlib = false
skia_use_system_expat = false
skia_use_system_icu = false
skia_use_system_harfbuzz = false
skia_use_system_libwebp = false

skia_use_libwebp_decode = true
skia_use_libwebp_encode = false
skia_use_xps = false
skia_use_dng_sdk = false
skia_use_expat = true
skia_use_gl = true
skia_use_icu = {"false" if USE_LIBGRAPHEME else "true"}
skia_use_libgrapheme = {"true" if USE_LIBGRAPHEME else "false"}

# m152+ enables PartitionAlloc for clang. The archives don't ship its runtime,
# so consumers would see undefined raw_ptr / PartitionAddressSpace symbols.
skia_use_partition_alloc = false

skia_enable_graphite = true
skia_enable_svg = true
skia_enable_skottie = true
skia_enable_pdf = false
skia_enable_skparagraph = true
"""

# wasm "graphite" variant: Graphite on WebGPU through emdawnwebgpu (no Ganesh,
# no WebGL, no Dawn native). Appended after PLATFORM_GN_ARGS["wasm"] and
# RELEASE_GN_ARGS: when GN args repeat, the last assignment wins.
# skia_emdawnwebgpu_dir is added at runtime. Needs patches/wasm-graphite/.
WASM_GRAPHITE_GN_ARGS = """
skia_enable_ganesh = false
skia_enable_graphite = true
skia_use_dawn = true
skia_use_webgl = false
skia_use_webgpu = true
# Threads need SharedArrayBuffer, which only cross-origin isolated pages get.
skia_wasm_enable_pthreads = false
# FreeType/libpng/libjpeg use setjmp: compile SjLj as wasm exceptions.
extra_cflags = ["-sSUPPORT_LONGJMP=wasm"]
# The patched Dawn backend is not built with -Werror upstream.
werror = false
# libgrapheme instead of ICU: no ~8 MB library or icudtl.dat to ship to browsers.
skia_use_icu = false
skia_use_client_icu = false
skia_use_libgrapheme = true
"""

# Platform-specific GN args
PLATFORM_GN_ARGS = {
    "mac": """
    skia_use_metal = true
    skia_use_dawn = true
    target_os = "mac"
    extra_cflags_c = ["-Wno-error"]
    """,

    "ios": f"""
    skia_use_metal = true
    skia_use_dawn = true
    target_os = "ios"
    skia_ios_use_signing = false
    extra_cflags_c = ["-Wno-error"]
    """,

    # visionOS: Use target_os="ios" because GN doesn't recognize "xros".
    # We must override the sysroot to use XROS SDK instead of iPhoneOS SDK.
    # The sysroot path is computed dynamically in generate_gn_args().
    # dawn_target_platform tells Dawn to use visionOS SDK for its CMake build.
    # See: https://github.com/Shopify/react-native-skia/issues/2280
    "visionos": f"""
    skia_use_metal = true
    skia_use_dawn = true
    target_os = "ios"
    skia_ios_use_signing = false
    dawn_target_platform = "visionos"
    extra_cflags_c = ["-Wno-error"]
    """,

    "win": """
    skia_use_dawn = true
    # Keep Direct3D enabled. M149 makes GrBackendFormatData::equal unconditionally
    # pure virtual while GrD3DBackendFormatData's override is gated by GPU_TEST_UTILS,
    # leaving the subclass abstract in Release builds. patches/fix_m149_d3d_backend_surface.patch
    # ungates the override so D3D Release builds compile. Re-enable plain once Skia fixes upstream.
    skia_use_direct3d = true
    is_trivial_abi = false
    """,

    "wasm": """
    target_os = "wasm"
    is_component_build = false
    is_trivial_abi = true
    werror = true
    skia_use_angle = false
    skia_use_dng_sdk = false
    skia_use_webgl = true
    skia_use_webgpu = true
    skia_use_expat = false
    skia_use_fontconfig = false
    skia_use_freetype = true
    skia_use_libheif = false
    skia_use_libjpeg_turbo_decode = true
    skia_use_libjpeg_turbo_encode = false
    skia_use_no_jpeg_encode = true
    skia_use_libpng_decode = true
    skia_use_libpng_encode = true
    skia_use_no_png_encode = false
    skia_use_libwebp_decode = true
    skia_use_libwebp_encode = false
    skia_use_no_webp_encode = true
    skia_use_lua = false
    skia_use_piex = false
    skia_use_system_freetype2 = false
    skia_use_system_libwebp = false
    skia_use_vulkan = false
    skia_use_wuffs = true
    skia_use_zlib = true
    skia_enable_ganesh = true
    skia_enable_graphite = false
    skia_build_for_debugger = false
    skia_enable_skottie = false
    skia_use_client_icu = false
    skia_use_icu4x = false
    skia_use_harfbuzz = true
    skia_use_system_harfbuzz = false
    skia_enable_fontmgr_custom_directory = false
    skia_enable_fontmgr_custom_embedded = true
    skia_enable_fontmgr_custom_empty = true
    skia_use_freetype_woff2 = true
    skia_enable_skshaper = true
    """,

    "linux": """
    skia_use_vulkan = true
    skia_use_dawn = true
    skia_use_x11 = true
    skia_use_fontconfig = true
    skia_use_freetype = true
    skia_use_system_freetype2 = false
    extra_cflags_c = ["-Wno-error"]
    """
}

# CPU-only GN args (disable all GPU backends)
CPU_ONLY_GN_ARGS = """
skia_enable_graphite = false
skia_use_gl = false
skia_use_vulkan = false
"""

# Platform-specific CPU-only GN args
PLATFORM_GN_ARGS_CPU = {
    "mac": """
    skia_use_metal = false
    skia_use_dawn = false
    target_os = "mac"
    extra_cflags_c = ["-Wno-error"]
    """,

    # extra_cflags (target/sysroot/min version) are appended in generate_gn_args().
    "ios": """
    skia_use_metal = false
    target_os = "ios"
    skia_ios_use_signing = false
    extra_cflags_c = ["-Wno-error"]
    """,

    # visionOS: Use target_os="ios" because GN doesn't recognize "xros".
    # Sysroot and target flags are added dynamically in generate_gn_args().
    "visionos": f"""
    skia_use_metal = false
    target_os = "ios"
    skia_ios_use_signing = false
    extra_cflags_c = ["-Wno-error"]
    """,

    "win": """
    skia_use_dawn = false
    skia_use_direct3d = false
    is_trivial_abi = false
    """,

    "wasm": """
    target_os = "wasm"
    is_component_build = false
    is_trivial_abi = true
    werror = true
    skia_use_angle = false
    skia_use_dng_sdk = false
    skia_use_webgl = false
    skia_use_webgpu = false
    skia_use_expat = false
    skia_use_fontconfig = false
    skia_use_freetype = true
    skia_use_libheif = false
    skia_use_libjpeg_turbo_decode = true
    skia_use_libjpeg_turbo_encode = false
    skia_use_no_jpeg_encode = true
    skia_use_libpng_decode = true
    skia_use_libpng_encode = true
    skia_use_no_png_encode = false
    skia_use_libwebp_decode = true
    skia_use_libwebp_encode = false
    skia_use_no_webp_encode = true
    skia_use_lua = false
    skia_use_piex = false
    skia_use_system_freetype2 = false
    skia_use_system_libwebp = false
    skia_use_vulkan = false
    skia_use_wuffs = true
    skia_use_zlib = true
    skia_enable_ganesh = false
    skia_enable_graphite = false
    skia_build_for_debugger = false
    skia_enable_skottie = false
    skia_use_client_icu = false
    skia_use_icu4x = false
    skia_use_harfbuzz = true
    skia_use_system_harfbuzz = false
    skia_enable_fontmgr_custom_directory = false
    skia_enable_fontmgr_custom_embedded = true
    skia_enable_fontmgr_custom_empty = true
    skia_use_freetype_woff2 = true
    skia_enable_skshaper = true
    """,

    "linux": """
    skia_use_vulkan = false
    skia_use_dawn = false
    skia_use_x11 = true
    skia_use_fontconfig = true
    skia_use_freetype = true
    skia_use_system_freetype2 = false
    extra_cflags_c = ["-Wno-error"]
    """
}

class SkiaBuildScript:
    def __init__(self):
        self.platform = None
        self.config = "Release"
        self.archs = []
        self.xcframework = False
        self.branch = None
        self.variant = "gpu"
        self.target = "all"  # device, simulator, or all
        self.crt = "MT"  # Windows CRT linkage: MT (static) or MD (dynamic)
        self.mac_min_version = MAC_MIN_VERSION
        self.ios_min_version = IOS_MIN_VERSION
        self.visionos_min_version = VISIONOS_MIN_VERSION

    def parse_arguments(self):
        parser = argparse.ArgumentParser(description="Build Skia for macOS, iOS, visionOS, Windows, Linux and WebAssembly")
        parser.add_argument("platform", choices=["mac", "ios", "visionos", "win", "linux", "wasm", "xcframework"],
                           help="Target platform or xcframework")
        parser.add_argument("-config", choices=["Debug", "Release"], default="Release", help="Build configuration")
        parser.add_argument("-archs", help="Target architectures (comma-separated)")
        parser.add_argument("-branch", help="Skia Git branch to checkout", default="main")
        parser.add_argument("-variant", choices=["cpu", "gpu", "graphite"], default="gpu",
                           help="Build variant: cpu (no GPU), gpu (Graphite/Dawn; Ganesh/WebGL on wasm) "
                                "or graphite (wasm only: Graphite on WebGPU via emdawnwebgpu)")
        parser.add_argument("-target", choices=["device", "simulator", "all"], default="all",
                           help="Build target for iOS/visionOS: device, simulator, or all")
        parser.add_argument("-crt", choices=["MT", "MD"], default="MT",
                           help="Windows CRT linkage: MT (static, default) or MD (dynamic). No effect on other platforms")
        parser.add_argument("-mac-min-version", default=MAC_MIN_VERSION,
                           help=f"Minimum macOS deployment target (default: {MAC_MIN_VERSION})")
        parser.add_argument("-ios-min-version", default=IOS_MIN_VERSION,
                           help=f"Minimum iOS deployment target (default: {IOS_MIN_VERSION})")
        parser.add_argument("-visionos-min-version", default=VISIONOS_MIN_VERSION,
                           help=f"Minimum visionOS deployment target (default: {VISIONOS_MIN_VERSION})")
        parser.add_argument("--shallow", action="store_true", help="Perform a shallow clone of the Skia repository")
        parser.add_argument("--zip-all", action="store_true",
                           help="Create a zip archive containing all platform libraries")
        parser.add_argument("--strip-arm64e", action="store_true",
                           help="Strip arm64e slice from iOS/visionOS libraries (reduces size)")
        args = parser.parse_args()

        if args.platform == "xcframework":
            self.xcframework = True
            self.platform = "mac"  # We'll handle iOS separately
            self.config = "Release"
            self.archs = ["universal"]
        else:
            self.platform = args.platform
            self.config = args.config
            if args.archs:
                self.archs = args.archs.split(',')
            else:
                self.archs = self.get_default_archs()

        self.branch = args.branch
        self.variant = args.variant
        if self.variant == "graphite" and self.platform != "wasm":
            colored_print("Error: -variant graphite is only supported for wasm.", Colors.FAIL)
            sys.exit(1)
        self.target = args.target
        self.crt = args.crt
        self.mac_min_version = args.mac_min_version
        self.ios_min_version = args.ios_min_version
        self.visionos_min_version = args.visionos_min_version
        if self.crt == "MD" and self.platform != "win":
            colored_print("Warning: -crt MD only affects Windows; ignoring.", Colors.WARNING)
            self.crt = "MT"
        self.shallow_clone = args.shallow
        self.create_zip_all = args.zip_all
        self.strip_arm64e = args.strip_arm64e
        self.validate_archs()

    def get_default_archs(self):
        if self.platform == "mac":
            return ["universal"]
        elif self.platform == "ios":
            return ["x86_64", "arm64"]
        elif self.platform == "visionos":
            return ["arm64"]  # visionOS is ARM-only (device and simulator)
        elif self.platform == "win":
            return ["x64"]
        elif self.platform == "linux":
            return ["x64"]
        elif self.platform == "wasm":
            return ["wasm32"]  # WebAssembly has only one architecture

    def validate_archs(self):
        valid_archs = {
            "mac": ["x86_64", "arm64", "universal"],
            "ios": ["x86_64", "arm64"],
            "visionos": ["arm64"],
            "win": ["x64", "arm64", "Win32"],
            "linux": ["x64", "arm64"],
            "wasm": ["wasm32"],
        }
        for arch in self.archs:
            if arch not in valid_archs[self.platform]:
                colored_print(f"Invalid architecture for {self.platform}: {arch}", Colors.FAIL)
                sys.exit(1)

    def uses_libgrapheme(self):
        """wasm graphite always uses libgrapheme; other builds follow USE_LIBGRAPHEME."""
        return USE_LIBGRAPHEME or self.variant == "graphite"

    def libs(self):
        """Skia libraries to build and package for the current platform/variant."""
        libs = LIBS[self.platform]
        if self.uses_libgrapheme():
            libs = [lib.replace("skunicode_icu", "skunicode_libgrapheme") for lib in libs]
        return libs

    def build_tmp_dir(self, arch):
        """Get the intermediate ninja/GN output directory for an arch."""
        name = f"{self.platform}_{self.config}_{arch}_{self.variant}"
        if self.platform == "win" and self.crt == "MD":
            name += "_md"
        return TMP_DIR / name

    def win_angle_enabled(self, arch):
        """ANGLE is built on Windows GPU builds, except arm64 (no GL there)."""
        return self.platform == "win" and self.variant == "gpu" and arch != "arm64"

    def get_lib_dir(self, platform):
        """Get the library directory for a platform, including variant suffix."""
        variant_suffix = f"-{self.variant}"
        if platform == "win" and self.crt == "MD":
            variant_suffix += "-md"
        if platform == "mac":
            return BASE_DIR / f"mac{variant_suffix}" / "lib"
        elif platform == "ios":
            return BASE_DIR / f"ios{variant_suffix}" / "lib"
        elif platform == "visionos":
            return BASE_DIR / f"visionos{variant_suffix}" / "lib"
        elif platform == "wasm":
            return BASE_DIR / f"wasm{variant_suffix}" / "lib"
        elif platform == "linux":
            return BASE_DIR / f"linux{variant_suffix}" / "lib"
        else:  # Windows
            return BASE_DIR / f"win{variant_suffix}" / "lib"

    def setup_depot_tools(self):
        if not DEPOT_TOOLS_PATH.exists():
            subprocess.run(["git", "clone", DEPOT_TOOLS_URL, str(DEPOT_TOOLS_PATH)], check=True)
        # Append (not prepend) so a system ninja wins over depot_tools' ninja
        # wrapper, which needs depot_tools to be bootstrapped (python-bin/python3)
        # and otherwise fails silently with "python3_bin_reldir.txt not found".
        os.environ["PATH"] = f"{os.environ['PATH']}{os.pathsep}{DEPOT_TOOLS_PATH}"

    def sync_deps(self):
        os.chdir(SKIA_SRC_DIR)
        colored_print("Syncing Deps...", Colors.OKBLUE)
        subprocess.run([sys.executable, "tools/git-sync-deps"], check=True)

    def variant_gn_args(self):
        """Platform, variant and shared release GN args (before config/arch args)."""
        if self.variant == "cpu":
            gn_args = PLATFORM_GN_ARGS_CPU[self.platform] + CPU_ONLY_GN_ARGS
        else:
            gn_args = PLATFORM_GN_ARGS[self.platform]
        gn_args += RELEASE_GN_ARGS
        if self.variant == "graphite":
            gn_args += WASM_GRAPHITE_GN_ARGS
        return gn_args

    def generate_gn_args(self, arch: str):
        output_dir = self.build_tmp_dir(arch)
        gn_args = BASIC_GN_ARGS + self.variant_gn_args()
        if self.variant == "graphite":
            gn_args += f'skia_emdawnwebgpu_dir = "{self.emdawnwebgpu_dir().as_posix()}"\n'

        if self.config == 'Debug':
            gn_args += "is_debug = true\n"
            gn_args += "is_official_build = false\n"
        else:
            gn_args += "is_debug = false\n"
            gn_args += "is_official_build = true\n"

        if self.platform == "mac":
            gn_args += f'target_cpu = "{arch}"\n'
            # Pin the deployment target explicitly. Skia's GN files pin their own
            # macOS minimum, but Dawn and other sub-builds inherit the build
            # host's OS without this (gh issue #13). extra_cflags come after
            # Skia's own flags, so this -target wins.
            gn_args += f'''extra_cflags = [ "-target", "{arch}-apple-macos{self.mac_min_version}" ]
    extra_asmflags = [ "-target", "{arch}-apple-macos{self.mac_min_version}" ]
'''
        elif self.platform == "ios":
            cpu = "arm64" if arch == "arm64" else "x64"
            gn_args += f'target_cpu = "{cpu}"\n'

            # Determine if this is a simulator build
            # x86_64 is always simulator, arm64 depends on target setting
            is_simulator = (arch == "x86_64") or (self.target == "simulator")

            # Pass simulator flag to Dawn build (needed for arm64 simulator on Apple Silicon)
            gn_args += f'ios_use_simulator = {"true" if is_simulator else "false"}\n'

            if is_simulator:
                # iOS Simulator build - need explicit SDK and target
                sdk_result = subprocess.run(
                    ["xcrun", "--sdk", "iphonesimulator", "--show-sdk-path"],
                    capture_output=True, text=True, check=True
                )
                sdk_path = sdk_result.stdout.strip()
                colored_print(f"Using iOS Simulator SDK: {sdk_path}", Colors.OKBLUE)
                gn_args += f'''extra_cflags = [
        "-target", "{arch}-apple-ios{self.ios_min_version}-simulator",
        "-isysroot", "{sdk_path}",
        "-I../../../src/skia/third_party/externals/expat/lib"
    ]
'''
            else:
                # iOS Device build - use default SDK
                sdk_result = subprocess.run(
                    ["xcrun", "--sdk", "iphoneos", "--show-sdk-path"],
                    capture_output=True, text=True, check=True
                )
                sdk_path = sdk_result.stdout.strip()
                colored_print(f"Using iOS Device SDK: {sdk_path}", Colors.OKBLUE)
                gn_args += f'''extra_cflags = [
        "-target", "{arch}-apple-ios{self.ios_min_version}",
        "-isysroot", "{sdk_path}",
        "-I../../../src/skia/third_party/externals/expat/lib"
    ]
'''
        elif self.platform == "visionos":
            gn_args += "target_cpu = \"arm64\"\n"

            # Determine if this is a simulator build
            is_simulator = (self.target == "simulator")
            sdk_name = "xrsimulator" if is_simulator else "xros"
            target_suffix = "-simulator" if is_simulator else ""

            # Pass simulator flag to Dawn build (visionOS uses target_os=ios in GN)
            gn_args += f'ios_use_simulator = {"true" if is_simulator else "false"}\n'

            # Get visionOS SDK path dynamically
            sdk_result = subprocess.run(
                ["xcrun", "--sdk", sdk_name, "--show-sdk-path"],
                capture_output=True, text=True, check=True
            )
            sdk_path = sdk_result.stdout.strip()
            target_type = "Simulator" if is_simulator else "Device"
            colored_print(f"Using visionOS {target_type} SDK: {sdk_path}", Colors.OKBLUE)

            # Add extra_cflags and extra_asmflags with target and sysroot to override iOS defaults
            # extra_asmflags is needed for ICU data file (icudtl_dat.o) to get correct platform metadata
            gn_args += f'''extra_cflags = [
        "-target", "arm64-apple-xros{self.visionos_min_version}{target_suffix}",
        "-isysroot", "{sdk_path}",
        "-I../../../src/skia/third_party/externals/expat/lib"
    ]
    extra_asmflags = [
        "-target", "arm64-apple-xros{self.visionos_min_version}{target_suffix}",
        "-isysroot", "{sdk_path}"
    ]
'''
        elif self.platform == "win":
            if self.crt == "MD":
                crt_flag = "/MDd" if self.config == "Debug" else "/MD"
            else:
                crt_flag = "/MTd" if self.config == "Debug" else "/MT"
            gn_args += f"extra_cflags = [\"{crt_flag}\"]\n"
            # Map architecture names to GN target_cpu values
            if arch == "Win32":
                gn_args += "target_cpu = \"x86\"\n"
            elif arch == "arm64":
                gn_args += "target_cpu = \"arm64\"\n"
                # OpenGL is not supported on Windows ARM64, Dawn/Graphite will be used
                gn_args += "skia_use_gl = false\n"
            else:  # x64
                gn_args += "target_cpu = \"x64\"\n"
            # ANGLE requires GL, so it's excluded on arm64 (skia_use_gl = false above)
            if self.win_angle_enabled(arch):
                gn_args += "skia_use_angle = true\n"
            # Find Clang installation - prefer standalone LLVM, fallback to VS bundled
            clang_paths = [
                "C:\\Program Files\\LLVM",
                "C:\\Program Files\\Microsoft Visual Studio\\2022\\Professional\\VC\\Tools\\Llvm\\x64",
                "C:\\Program Files\\Microsoft Visual Studio\\2022\\Community\\VC\\Tools\\Llvm\\x64",
                "C:\\Program Files\\Microsoft Visual Studio\\2022\\Enterprise\\VC\\Tools\\Llvm\\x64",
            ]
            clang_win = None
            for path in clang_paths:
                if os.path.isdir(path):
                    clang_win = path
                    break
            if clang_win:
                gn_args += f"clang_win = \"{clang_win}\"\n"
            else:
                colored_print("Warning: Clang/LLVM not found - build may fail", Colors.WARNING)
        elif self.platform == "linux":
            gn_args += f"target_cpu = \"{'arm64' if arch == 'arm64' else 'x64'}\"\n"
        elif self.platform == "wasm":
            gn_args += "target_cpu = \"wasm\"\n"

        colored_print(f"Generating gn args for {self.platform} {arch} ({self.variant}) settings:", Colors.OKBLUE)
        colored_print(f"{gn_args}", Colors.OKGREEN)

        subprocess.run(["./bin/gn", "gen", str(output_dir), f"--args={gn_args}"], check=True)

    def build_skia(self, arch: str):
        output_dir = self.build_tmp_dir(arch)
        
        # Get the list of libraries for the current platform
        libs_to_build = self.libs()
        
        # On Windows, ninja expects targets without the .lib extension
        if self.platform == "win":
            libs_to_build = [lib[:-4] if lib.endswith('.lib') else lib for lib in libs_to_build]
        # On wasm, M149+ outputs lib<name>.wasm.a (when is_canvaskit=false),
        # so pass bare GN target names to ninja and rename at move_libs time.
        elif self.platform == "wasm":
            libs_to_build = [lib[3:-2] if lib.startswith('lib') and lib.endswith('.a') else lib for lib in libs_to_build]

        # ANGLE target names are already bare, so add them after the .lib stripping
        if self.win_angle_enabled(arch):
            libs_to_build = libs_to_build + ANGLE_NINJA_TARGETS

        # Construct the ninja command with all library targets
        ninja_command = ["ninja", "-C", str(output_dir)] + libs_to_build

        # Run the ninja command
        try:
            subprocess.run(ninja_command, check=True)
            colored_print(f"Successfully built targets for {self.platform} {arch}", Colors.OKGREEN)
        except subprocess.CalledProcessError as e:
            colored_print(f"Error: Build failed for {self.platform} {arch}", Colors.FAIL)
            print(f"Ninja command: {' '.join(ninja_command)}")
            print(f"Error details: {e}")
            sys.exit(1)

    def move_libs(self, arch: str):
        src_dir = self.build_tmp_dir(arch)
        lib_dir = self.get_lib_dir(self.platform)
        if self.platform == "mac":
            dest_dir = lib_dir / self.config / (arch if arch != "universal" else "")
        elif self.platform == "ios":
            # Include target (device/simulator) in path
            # x86_64 is always simulator, arm64 depends on target setting
            is_simulator = (arch == "x86_64") or (self.target == "simulator")
            target_prefix = "simulator" if is_simulator else "device"
            dest_dir = lib_dir / self.config / f"{target_prefix}-{arch}"
        elif self.platform == "visionos":
            # Include target (device/simulator) in path
            is_simulator = (self.target == "simulator")
            target_prefix = "simulator" if is_simulator else "device"
            dest_dir = lib_dir / self.config / f"{target_prefix}-{arch}"
        elif self.platform == "wasm":
            dest_dir = lib_dir / self.config
        else:  # Windows, Linux
            dest_dir = lib_dir / self.config / arch

        dest_dir.mkdir(parents=True, exist_ok=True)

        # Copy the libraries
        for lib in self.libs():
            # M149+ wasm toolchain emits lib<name>.wasm.a; copy to lib<name>.a for compatibility.
            if self.platform == "wasm" and lib.endswith('.a'):
                src_file = src_dir / f"{lib[:-2]}.wasm.a"
            else:
                src_file = src_dir / lib
            dest_file = dest_dir / lib
            if src_file.exists():
                shutil.copy2(str(src_file), str(dest_file))
                colored_print(f"Copied {lib} to {dest_dir}", Colors.OKGREEN)
                # Strip arm64e if requested (iOS/visionOS only)
                if self.strip_arm64e and self.platform in ["ios", "visionos"]:
                    self.strip_arm64e_from_library(dest_file)
                src_file.unlink()
            else:
                colored_print(f"Warning: {lib} not found in {src_dir}", Colors.WARNING)

        # Copy GPU-specific libraries (Dawn) for GPU variant
        if self.variant == "gpu" and self.platform in GPU_LIBS:
            for lib in GPU_LIBS[self.platform]:
                # Dawn combined library is in cmake_dawn subdirectory
                src_file = src_dir / "cmake_dawn" / lib
                if not src_file.exists():
                    # Try alternative location
                    src_file = src_dir / lib
                dest_file = dest_dir / lib
                if src_file.exists():
                    shutil.copy2(str(src_file), str(dest_file))
                    colored_print(f"Copied {lib} (Dawn) to {dest_dir}", Colors.OKGREEN)
                    # Strip arm64e if requested (iOS/visionOS only)
                    if self.strip_arm64e and self.platform in ["ios", "visionos"]:
                        self.strip_arm64e_from_library(dest_file)
                else:
                    colored_print(f"Warning: Dawn library {lib} not found", Colors.WARNING)

        # Copy ANGLE shared libraries and import libs (Windows GPU variant)
        if self.win_angle_enabled(arch):
            for lib in ANGLE_FILES_WIN:
                src_file = src_dir / lib
                if src_file.exists():
                    shutil.copy2(str(src_file), str(dest_dir / lib))
                    colored_print(f"Copied {lib} (ANGLE) to {dest_dir}", Colors.OKGREEN)
                else:
                    colored_print(f"Warning: ANGLE file {lib} not found in {src_dir}", Colors.WARNING)

    def strip_arm64e_from_library(self, lib_path):
        """Strip arm64e slice from a fat library, keeping only arm64."""
        lib_path = Path(lib_path)
        if not lib_path.exists():
            return

        # Check if library contains arm64e
        result = subprocess.run(
            ["lipo", "-info", str(lib_path)],
            capture_output=True, text=True
        )
        if "arm64e" not in result.stdout:
            return  # No arm64e slice to strip

        # Extract arm64 slice only
        temp_path = lib_path.with_suffix('.arm64.a')
        try:
            subprocess.run(
                ["lipo", str(lib_path), "-thin", "arm64", "-output", str(temp_path)],
                check=True, capture_output=True
            )
            # Replace original with thinned version
            temp_path.replace(lib_path)
            colored_print(f"  Stripped arm64e from {lib_path.name}", Colors.OKCYAN)
        except subprocess.CalledProcessError:
            # If thinning fails (e.g., single arch), just leave it alone
            if temp_path.exists():
                temp_path.unlink()

    # Lipo different architectures into a universal binary
    def create_universal_binary(self):
        colored_print('Creating universal files...', Colors.OKBLUE)
        lib_dir = self.get_lib_dir("mac")
        dest_dir = lib_dir / self.config
        dest_dir.mkdir(parents=True, exist_ok=True)

        # Combine Skia libraries
        for lib in LIBS[self.platform]:
            input_libs = [str(lib_dir / self.config / arch / lib) for arch in ["x86_64", "arm64"]]
            output_lib = str(dest_dir / lib)
            subprocess.run(["lipo", "-create"] + input_libs + ["-output", output_lib], check=True)
            colored_print(f"Created universal file: {lib}", Colors.OKGREEN)

        # Combine Dawn libraries for GPU variant
        if self.variant == "gpu" and "mac" in GPU_LIBS:
            for lib in GPU_LIBS["mac"]:
                input_libs = []
                for arch in ["x86_64", "arm64"]:
                    lib_path = lib_dir / self.config / arch / lib
                    if lib_path.exists():
                        input_libs.append(str(lib_path))
                if len(input_libs) == 2:
                    output_lib = str(dest_dir / lib)
                    subprocess.run(["lipo", "-create"] + input_libs + ["-output", output_lib], check=True)
                    colored_print(f"Created universal file: {lib} (Dawn)", Colors.OKGREEN)
                elif len(input_libs) == 1:
                    # Only one arch available, just copy it
                    shutil.copy2(input_libs[0], str(dest_dir / lib))
                    colored_print(f"Copied single-arch file: {lib} (Dawn)", Colors.WARNING)

        # Remove architecture-specific folders
        shutil.rmtree(lib_dir / self.config / "x86_64", ignore_errors=True)
        shutil.rmtree(lib_dir / self.config / "arm64", ignore_errors=True)

    # Combine the various skia libraries into a single static library for each platform
    def combine_libraries(self, platform, arch):
        colored_print(f"Combining libraries for {platform} {arch}...", Colors.OKBLUE)
        base_lib_dir = self.get_lib_dir(platform)
        if platform == "mac":
            lib_dir = base_lib_dir / self.config / (arch if arch != "universal" else "")
        elif platform in ["ios", "visionos"]:
            # Use target-prefixed paths for iOS/visionOS
            is_simulator = (arch == "x86_64") or (self.target == "simulator")
            target_prefix = "simulator" if is_simulator else "device"
            lib_dir = base_lib_dir / self.config / f"{target_prefix}-{arch}"
        else:
            lib_dir = base_lib_dir / self.config / arch

        output_lib = lib_dir / "libSkia.a"
        input_libs = [str(lib_dir / lib) for lib in LIBS[platform] if (lib_dir / lib).exists()]

        if input_libs:
            libtool_command = ["libtool", "-static", "-o", str(output_lib)] + input_libs
            subprocess.run(libtool_command, check=True)
            colored_print(f"Created combined library: {output_lib}", Colors.OKGREEN)
        else:
            colored_print(f"No libraries found to combine for {platform} {arch}", Colors.WARNING)

    def create_xcframework(self, with_headers=False):
        colored_print("Creating Skia XCFramework...", Colors.OKBLUE)
        xcframework_dir = BASE_DIR / "xcframework"
        xcframework_dir.mkdir(parents=True, exist_ok=True)

        xcframework_path = xcframework_dir / "Skia.xcframework"

        # Remove existing XCFramework if it exists
        if xcframework_path.exists():
            shutil.rmtree(xcframework_path)

        xcframework_command = ["xcodebuild", "-create-xcframework"]
        headers_path = BASE_DIR / "include"

        # Add iOS libraries (device and simulator variants)
        ios_lib_dir = self.get_lib_dir("ios")
        ios_slices = [
            ("device-arm64", "iOS device"),
            ("simulator-arm64", "iOS simulator arm64"),
            ("simulator-x86_64", "iOS simulator x86_64"),
        ]
        for slice_dir, desc in ios_slices:
            lib_path = ios_lib_dir / "Release" / slice_dir / "libSkia.a"
            if lib_path.exists():
                colored_print(f"  Adding {desc}: {lib_path}", Colors.OKBLUE)
                xcframework_command.extend(["-library", str(lib_path)])
                if with_headers:
                    xcframework_command.extend(["-headers", str(headers_path)])

        # Add macOS universal library
        mac_lib_dir = self.get_lib_dir("mac")
        mac_lib_path = mac_lib_dir / "Release" / "libSkia.a"
        if mac_lib_path.exists():
            colored_print(f"  Adding macOS universal: {mac_lib_path}", Colors.OKBLUE)
            xcframework_command.extend(["-library", str(mac_lib_path)])
            if with_headers:
                xcframework_command.extend(["-headers", str(headers_path)])

        # Add visionOS libraries (device and simulator)
        visionos_lib_dir = self.get_lib_dir("visionos")
        visionos_slices = [
            ("device-arm64", "visionOS device"),
            ("simulator-arm64", "visionOS simulator"),
        ]
        for slice_dir, desc in visionos_slices:
            lib_path = visionos_lib_dir / "Release" / slice_dir / "libSkia.a"
            if lib_path.exists():
                colored_print(f"  Adding {desc}: {lib_path}", Colors.OKBLUE)
                xcframework_command.extend(["-library", str(lib_path)])
                if with_headers:
                    xcframework_command.extend(["-headers", str(headers_path)])

        # Specify output
        xcframework_command.extend(["-output", str(xcframework_path)])

        try:
            subprocess.run(xcframework_command, check=True)
            colored_print(f"Created Skia XCFramework at {xcframework_path}", Colors.OKGREEN)
        except subprocess.CalledProcessError as e:
            colored_print(f"Error creating Skia XCFramework", Colors.FAIL)
            print(f"Command: {' '.join(xcframework_command)}")
            print(f"Error details: {e}")


    def package_headers(self, dest_dir):
        colored_print(f"Packaging headers to {dest_dir}...", Colors.OKBLUE)
        dest_dir.mkdir(parents=True, exist_ok=True)

        for dir_path in PACKAGE_DIRS:
            src_path = SKIA_SRC_DIR / dir_path
            if src_path.exists() and src_path.is_dir():
                for root, dirs, files in os.walk(src_path):
                    # Remove excluded directories
                    dirs[:] = [d for d in dirs if d not in DONT_PACKAGE]

                    for file in files:
                        if file.endswith('.h'):
                            src_file = Path(root) / file
                            rel_path = src_file.relative_to(SKIA_SRC_DIR)

                            # Check if the file is in an excluded directory
                            if not any(exclude in rel_path.parts for exclude in DONT_PACKAGE):
                                dest_file = dest_dir / rel_path
                                dest_file.parent.mkdir(parents=True, exist_ok=True)
                                shutil.copy2(src_file, dest_file)
                                # print(f"Copied {rel_path} to {dest_file}")

    def package_icu_data(self, dest_dir):
        """Copy ICU data file (icudtl.dat) to package directory."""
        if self.uses_libgrapheme():
            colored_print("Skipping ICU data packaging (using libgrapheme)", Colors.OKBLUE)
            return

        # ICU data file location in Skia's third_party
        icu_data_src = SKIA_SRC_DIR / "third_party" / "externals" / "icu" / "common" / "icudtl.dat"

        if not icu_data_src.exists():
            colored_print(f"Warning: ICU data file not found at {icu_data_src}", Colors.WARNING)
            return

        dest_dir.mkdir(parents=True, exist_ok=True)
        icu_data_dest = dest_dir / "icudtl.dat"
        shutil.copy2(icu_data_src, icu_data_dest)
        colored_print(f"Copied ICU data file to {icu_data_dest}", Colors.OKGREEN)

    def package_angle_headers(self, dest_dir):
        """Copy ANGLE public headers (EGL, GLES2/3, KHR, ...) to <dest_dir>/angle.

        The subtree is preserved so <EGL/egl.h> can resolve its sibling
        <KHR/khrplatform.h> include; consumers add include/angle to their paths."""
        src_root = SKIA_SRC_DIR / "third_party" / "externals" / "angle2" / "include"
        if not src_root.exists():
            colored_print(f"Warning: ANGLE include dir not found at {src_root}", Colors.WARNING)
            return
        dest_root = dest_dir / "angle"
        for root, dirs, files in os.walk(src_root):
            for file in files:
                if file.endswith(('.h', '.inc')):
                    src_file = Path(root) / file
                    dest_file = dest_root / src_file.relative_to(src_root)
                    dest_file.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(src_file, dest_file)
        colored_print(f"Packaged ANGLE headers to {dest_root}", Colors.OKGREEN)

    def patch_angle_build_gn(self):
        """Expose ANGLE libraries as a top-level GN target.

        Skia's BUILD.gn only references //third_party/angle2 from test/tool
        targets, which don't exist in official builds — so GN never loads the
        ANGLE build files and ninja has no libEGL/libGLESv2 targets. Appending
        a group makes GN generate them. Idempotent; the checkout is reset with
        git reset --hard on every run, so the append is re-applied each time."""
        if not any(self.win_angle_enabled(arch) for arch in self.archs):
            return
        build_gn = SKIA_SRC_DIR / "BUILD.gn"
        if not build_gn.exists():
            colored_print(f"Warning: {build_gn} not found; cannot enable ANGLE targets", Colors.WARNING)
            return
        content = build_gn.read_text()
        if 'group("angle_libs")' in content:
            return
        content += '''
# Added by skia-builder: expose ANGLE libraries as a top-level target so they
# are generated even when Skia's tools (the only in-tree consumers) are off.
if (skia_use_angle) {
  group("angle_libs") {
    deps = [ "//third_party/angle2" ]
  }
}
'''
        build_gn.write_text(content)
        colored_print("Appended angle_libs group to Skia BUILD.gn", Colors.OKGREEN)

    def patch_dawn_crt_runtime(self):
        """Set Dawn's CMake CRT flags to match -crt.

        Skia hardcodes /MT (MultiThreaded) for Dawn's CMake build. The rewrite is
        deterministic in both directions because the Skia checkout is shared
        between MT and MD builds."""
        if self.platform != "win" or self.variant != "gpu":
            return
        cmake_utils = SKIA_SRC_DIR / "third_party" / "dawn" / "cmake_utils.py"
        if not cmake_utils.exists():
            colored_print(f"Warning: {cmake_utils} not found; cannot set Dawn CRT", Colors.WARNING)
            return
        runtime = "MultiThreadedDLL" if self.crt == "MD" else "MultiThreaded"
        absl = "OFF" if self.crt == "MD" else "ON"
        content = cmake_utils.read_text()
        new_content = re.sub(r'-DCMAKE_MSVC_RUNTIME_LIBRARY=MultiThreaded(?:DLL)?',
                             f'-DCMAKE_MSVC_RUNTIME_LIBRARY={runtime}', content)
        new_content = re.sub(r'-DABSL_MSVC_STATIC_RUNTIME=(?:ON|OFF)',
                             f'-DABSL_MSVC_STATIC_RUNTIME={absl}', new_content)
        if new_content != content:
            cmake_utils.write_text(new_content)
            colored_print(f"Dawn CMake CRT set to {runtime} (ABSL_MSVC_STATIC_RUNTIME={absl})", Colors.OKGREEN)

    def patch_dawn_disable_cxx_modules(self):
        """Disable Dawn's C++20 module target (dawncpp_module) on Windows.

        Since ~M156 Dawn enables it whenever clang-scan-deps is found, but CMake
        cannot scan modules through the clang-cl driver, so configure fails with
        'dawncpp_module has C++ sources that may use modules'. Pre-seeding the
        DAWN_SUPPORTS_CXX_MODULES cache variable skips Dawn's detection."""
        if self.platform != "win" or self.variant != "gpu":
            return
        cmake_utils = SKIA_SRC_DIR / "third_party" / "dawn" / "cmake_utils.py"
        if not cmake_utils.exists():
            return
        content = cmake_utils.read_text()
        flag = 'win_cfgs.append("-DDAWN_SUPPORTS_CXX_MODULES=OFF")'
        if flag in content:
            return
        anchor = re.search(r'^(\s*)win_cfgs\.append\("-DABSL_MSVC_STATIC_RUNTIME=(?:ON|OFF)"\)\n',
                           content, re.M)
        if not anchor:
            colored_print("Warning: could not disable Dawn C++ modules (anchor not found)", Colors.WARNING)
            return
        content = content[:anchor.end()] + f"{anchor.group(1)}{flag}\n" + content[anchor.end():]
        cmake_utils.write_text(content)
        colored_print("Disabled Dawn C++ modules (DAWN_SUPPORTS_CXX_MODULES=OFF)", Colors.OKGREEN)

    def patch_dawn_windows_arm64_target(self):
        """Let Dawn's CMake sub-build cross-compile to Windows arm64 from x64.

        Two fixes to Skia's third_party/dawn/cmake_utils.py, both inert for x64:
        1. Skia's GN config adds --target=arm64-windows for its own sources, but
           build_dawn.py only sets CMAKE_SYSTEM_PROCESSOR=ARM64, which clang-cl
           ignores, so Dawn would compile for x64. Add the target triple.
        2. rc.exe/mt.exe are taken from the SDK's bin/<target_cpu> dir; the arm64
           ones cannot run on an x64 host, which fails CMake's compiler check.
           Their output is CPU-independent, so use the host's copies."""
        if self.platform != "win" or self.variant != "gpu":
            return
        cmake_utils = SKIA_SRC_DIR / "third_party" / "dawn" / "cmake_utils.py"
        if not cmake_utils.exists():
            return
        content = cmake_utils.read_text()
        original = content

        marker = "--target=arm64-pc-windows-msvc"
        if marker not in content:
            anchor = re.search(r'^(\s*)win_cfgs\.append\("-DABSL_MSVC_STATIC_RUNTIME=(?:ON|OFF)"\)\n',
                               content, re.M)
            if anchor:
                indent = anchor.group(1)
                injected = (f'{indent}if args.is_clang and args.target_cpu == "arm64":\n'
                            f'{indent}  win_cxx.append("{marker}")\n')
                content = content[:anchor.end()] + injected + content[anchor.end():]
            else:
                colored_print("Warning: could not set Dawn arm64 target (anchor not found)", Colors.WARNING)

        host_cpu_expr = ('("arm64" if __import__("platform").machine().upper() '
                         'in ("ARM64", "AARCH64") else "x64")')
        for tool in ("rc.exe", "mt.exe"):
            pattern = re.compile(r'args\.target_cpu,(\s*)"' + re.escape(tool) + '"')
            if pattern.search(content):
                content = pattern.sub(lambda m: f'{host_cpu_expr},{m.group(1)}"{tool}"', content)
            elif f'{host_cpu_expr},' not in content:
                colored_print(f"Warning: could not point Dawn at host {tool} (pattern not found)",
                              Colors.WARNING)

        if content != original:
            cmake_utils.write_text(content)
            colored_print("Dawn CMake: arm64 target triple and host rc/mt tools patched", Colors.OKGREEN)

    # --- wasm "graphite" variant -------------------------------------------------
    # Graphite on WebGPU in the browser, following React Native Skia's approach:
    # Skia compiles against emdawnwebgpu (Dawn's Emscripten bindings, generated
    # from the Dawn revision Skia pins) and Dawn native is neither built nor
    # linked. See patches/wasm-graphite/README.md.

    def wasm_graphite_root(self):
        """build/wasm-graphite: holds lib/, emdawnwebgpu/ and metadata.json."""
        return self.get_lib_dir("wasm").parent

    def emdawnwebgpu_dir(self):
        return self.wasm_graphite_root() / "emdawnwebgpu"

    def emscripten_dir(self):
        return SKIA_SRC_DIR / "third_party" / "externals" / "emsdk" / "upstream" / "emscripten"

    def apply_wasm_graphite_patches(self):
        """Apply patches/wasm-graphite/*.patch in sorted order; fail if any is stale."""
        patches_dir = Path(__file__).resolve().parent / "patches" / "wasm-graphite"
        os.chdir(SKIA_SRC_DIR)
        for patch_file in sorted(patches_dir.glob("*.patch")):
            already = subprocess.run(["git", "apply", "--check", "--reverse", str(patch_file)],
                                     capture_output=True, text=True)
            if already.returncode == 0:
                colored_print(f"  {patch_file.name} already applied, skipping.", Colors.OKCYAN)
                continue
            result = subprocess.run(["git", "apply", str(patch_file)], capture_output=True, text=True)
            if result.returncode != 0:
                colored_print(f"Error: {patch_file.name} does not apply to this Skia checkout:\n"
                              f"{result.stderr}The wasm graphite patches target chrome/m158.", Colors.FAIL)
                sys.exit(1)
            colored_print(f"  Applied {patch_file.name}", Colors.OKGREEN)

    def build_emdawnwebgpu_package(self):
        """Generate the emdawnwebgpu package from the pinned Dawn checkout.

        Reproduces Dawn's emdawnwebgpu_pkg CMake target without configuring Dawn:
        generate the headers and JS tables from dawn.json, compute the struct
        layouts with Emscripten, and lay the files out next to the port file that
        em++ takes with --use-port. Python port of buildEmdawnwebgpuPackage() in
        React Native Skia's packages/skia/scripts/wasm-configuration.ts."""
        colored_print("Generating the emdawnwebgpu package...", Colors.OKBLUE)
        externals = SKIA_SRC_DIR / "third_party" / "externals"
        dawn = externals / "dawn"
        emscripten = self.emscripten_dir()
        if not (emscripten / "em++").exists():
            subprocess.run([sys.executable, str(ACTIVATE_EMSDK_PATH)], cwd=SKIA_SRC_DIR, check=True)
        if not (emscripten / "em++").exists():
            colored_print(f"Error: no Emscripten in {emscripten}", Colors.FAIL)
            sys.exit(1)

        def python(args):
            subprocess.run([sys.executable] + [str(a) for a in args], cwd=dawn, check=True)

        gen = TMP_DIR / "emdawnwebgpu-gen"
        shutil.rmtree(gen, ignore_errors=True)
        gen.mkdir(parents=True)
        python(["generator/dawn_json_generator.py",
                "--template-dir", "generator/templates",
                "--output-dir", gen,
                "--dawn-json", "src/dawn/dawn.json",
                "--wire-json", "src/dawn/dawn_wire.json",
                # Dawn's own copies are gclient deps that Skia's checkout lacks.
                "--jinja2-path", externals / "jinja2",
                "--markupsafe-path", externals / "markupsafe",
                "--targets", "emdawnwebgpu_headers,emdawnwebgpu_js"])

        # The JS library reads and writes the C structs by offset: Emscripten
        # compiles webgpu.h for both pointer sizes to compute them.
        em_gen = gen / "src" / "emdawnwebgpu"
        struct_info = {}
        for bits in (32, 64):
            output = em_gen / f"webgpu_generated_struct_info{bits}.json"
            python([emscripten / "tools" / "gen_struct_info.py", "-q",
                    em_gen / "struct_info_webgpu.json",
                    f"-I={em_gen / 'include'}"] + (["--wasm64"] if bits == 64 else []) + [f"-o={output}"])
            struct_info[bits] = output
        snippet = lambda part: dawn / "src" / "emdawnwebgpu" / "snippets" / f"library_webgpu_struct_info_part{part}.txt"
        python(["src/emdawnwebgpu/concat.py", em_gen / "library_webgpu_generated_struct_info.js",
                snippet(1), struct_info[32], snippet(2), struct_info[64], snippet(3)])

        dest = self.emdawnwebgpu_dir()
        shutil.rmtree(dest, ignore_errors=True)
        # The hand-written half: the JS library, its C++ glue and the port file.
        shutil.copytree(dawn / "third_party" / "emdawnwebgpu" / "pkg", dest)
        shutil.copytree(dawn / "src" / "emdawnwebgpu" / "pkg", dest, dirs_exist_ok=True)

        def copy(src, *to):
            d = dest.joinpath(*to)
            d.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, d / Path(src).name)

        dawn_header = lambda name: dawn / "include" / "webgpu" / name
        copy(em_gen / "include" / "webgpu" / "webgpu.h", "webgpu", "include", "webgpu")
        copy(dawn_header("webgpu_glfw.h"), "webgpu", "include", "webgpu")
        for name in ["library_webgpu_enum_tables.js", "library_webgpu_generated_struct_info.js",
                     "library_webgpu_generated_sig_info.js"]:
            copy(em_gen / name, "webgpu", "src")
        for name in ["webgpu_cpp.h", "webgpu_cpp_chained_struct.h"]:
            copy(em_gen / "include" / "webgpu" / name, "webgpu_cpp", "include", "webgpu")
        copy(dawn_header("webgpu_enum_class_bitmasks.h"), "webgpu_cpp", "include", "webgpu")
        copy(em_gen / "include" / "dawn" / "webgpu_cpp_print.h", "webgpu_cpp", "include", "dawn")
        colored_print(f"emdawnwebgpu package in {dest}", Colors.OKGREEN)

    def write_wasm_graphite_metadata(self, arch):
        """Record what a consumer must match: Emscripten release, flags and defines.

        They change the layout of Skia's types and the features of the objects."""
        import json

        def git_head(path):
            return subprocess.run(["git", "rev-parse", "HEAD"], cwd=path, capture_output=True,
                                  text=True, check=True).stdout.strip()

        out = self.build_tmp_dir(arch)
        defines = set()
        for target in ["//modules/svg:svg", "//modules/skottie:skottie", "//modules/skparagraph:skparagraph"]:
            desc = subprocess.run(["./bin/gn", "desc", str(out), target, "defines", "--format=json"],
                                  cwd=SKIA_SRC_DIR, capture_output=True, text=True, check=True).stdout
            # gn prints warnings about unused args before the JSON.
            data = json.loads(desc[desc.index("{"):])
            defines.update(d for d in data.get(target, {}).get("defines", [])
                           if not d.startswith("SKIA_IMPLEMENTATION"))
        version_file = self.emscripten_dir() / "emscripten-version.txt"
        patches_dir = Path(__file__).resolve().parent / "patches" / "wasm-graphite"
        metadata = {
            "skia": {
                "branch": self.branch,
                "commit": git_head(SKIA_SRC_DIR),
                "patches": sorted(p.name for p in patches_dir.glob("*.patch")),
            },
            "dawn": {"commit": git_head(SKIA_SRC_DIR / "third_party" / "externals" / "dawn")},
            "emscripten": json.loads(version_file.read_text()),
            "config": self.config,
            "cflags": ["-std=c++20", "-fno-exceptions", "-fno-rtti", "-sSUPPORT_LONGJMP=wasm"],
            "defines": sorted(defines),
            # Linking needs the JS half of WebGPU from the emdawnwebgpu port file.
            "ldflags": ["--use-port=emdawnwebgpu/emdawnwebgpu.port.py", "-sSUPPORT_LONGJMP=wasm"],
            "libraries": self.libs(),
        }
        path = self.wasm_graphite_root() / "metadata.json"
        path.write_text(json.dumps(metadata, indent=2) + "\n")
        colored_print(f"Wrote {path}", Colors.OKGREEN)

    def package_generated_dawn_headers(self, build_dir, dest_dir):
        """Copy generated Dawn headers from build output to package.
        Falls back to copying from existing macOS build if headers not found locally."""
        gen_include_dir = build_dir / "gen" / "third_party" / "dawn" / "include"

        # Copy dawn/*.h (webgpu.h, webgpu_cpp.h, etc.)
        gen_dawn_dir = gen_include_dir / "dawn"
        if gen_dawn_dir.exists():
            colored_print(f"Packaging generated Dawn headers from {gen_dawn_dir}...", Colors.OKBLUE)
            dest_dawn_dir = dest_dir / "dawn"
            dest_dawn_dir.mkdir(parents=True, exist_ok=True)
            for file in gen_dawn_dir.glob("*.h"):
                shutil.copy2(file, dest_dawn_dir / file.name)
                colored_print(f"  Copied dawn/{file.name}", Colors.OKCYAN)
        else:
            # Fallback: try to copy from existing macOS build (headers are platform-agnostic)
            colored_print(f"Dawn headers not found in build output, trying fallback...", Colors.WARNING)
            self.copy_dawn_headers_from_macos(dest_dir)
            return  # Fallback handles webgpu headers too

        # Copy webgpu/*.h (webgpu_cpp_chained_struct.h, etc.)
        gen_webgpu_dir = gen_include_dir / "webgpu"
        if gen_webgpu_dir.exists():
            colored_print(f"Packaging generated WebGPU headers from {gen_webgpu_dir}...", Colors.OKBLUE)
            dest_webgpu_dir = dest_dir / "webgpu"
            dest_webgpu_dir.mkdir(parents=True, exist_ok=True)
            for file in gen_webgpu_dir.glob("*.h"):
                shutil.copy2(file, dest_webgpu_dir / file.name)
                colored_print(f"  Copied webgpu/{file.name}", Colors.OKCYAN)

    def copy_dawn_headers_from_macos(self, dest_dir):
        """Fallback: Copy Dawn headers from existing macOS build.

        Used when Dawn headers weren't generated locally (e.g., CPU-only variant
        or if Dawn build failed). These headers are platform-agnostic, so they can
        be copied from any platform's build output.
        """
        # Try multiple possible locations for macOS Dawn headers
        home_dir = Path.home()
        possible_sources = [
            # Already packaged macOS build
            BASE_DIR / "include" / "dawn",
            # Previous macOS build in this build directory
            BASE_DIR / "mac-gpu" / "lib" / "Release" / ".." / ".." / ".." / "include" / "dawn",
            # macOS build output
            TMP_DIR / f"mac_{self.config}_arm64_gpu" / "gen" / "third_party" / "dawn" / "include" / "dawn",
            TMP_DIR / f"mac_{self.config}_x86_64_gpu" / "gen" / "third_party" / "dawn" / "include" / "dawn",
            # MGFX fetchcontent cache (common location for downloaded Skia)
            home_dir / "Dev" / "fetchcontent-cache" / "skia_prebuilt-src" / "include" / "dawn",
        ]

        source_dir = None
        for path in possible_sources:
            if path.exists() and (path / "webgpu.h").exists():
                source_dir = path
                break

        if source_dir is None:
            colored_print(
                "Warning: Cannot find macOS Dawn headers to copy for iOS/visionOS.\n"
                "  Please build macOS first: python build-skia.py mac -variant gpu",
                Colors.WARNING
            )
            return

        colored_print(f"Copying Dawn headers from macOS build: {source_dir}", Colors.OKBLUE)

        # Copy dawn/*.h
        dest_dawn_dir = dest_dir / "dawn"
        dest_dawn_dir.mkdir(parents=True, exist_ok=True)
        for file in source_dir.glob("*.h"):
            shutil.copy2(file, dest_dawn_dir / file.name)
            colored_print(f"  Copied dawn/{file.name}", Colors.OKCYAN)

        # Copy webgpu/*.h if exists in sibling directory
        source_webgpu_dir = source_dir.parent / "webgpu"
        if source_webgpu_dir.exists():
            dest_webgpu_dir = dest_dir / "webgpu"
            dest_webgpu_dir.mkdir(parents=True, exist_ok=True)
            for file in source_webgpu_dir.glob("*.h"):
                shutil.copy2(file, dest_webgpu_dir / file.name)
                colored_print(f"  Copied webgpu/{file.name}", Colors.OKCYAN)


#     def create_swift_package(self):
#         colored_print("Creating Swift package...", Colors.OKBLUE)
#         package_dir = BASE_DIR / "spm" / "Skia"
#         package_dir.mkdir(parents=True, exist_ok=True)

#         # Create package structure
#         (package_dir / "Sources" / "Skia").mkdir(parents=True, exist_ok=True)
#         (package_dir / "Skia").mkdir(parents=True, exist_ok=True)

#         # Move XCFramework
#         xcframework_src = BASE_DIR / "xcframework" / "Skia.xcframework"
#         xcframework_dest = package_dir / "Skia" / "Skia.xcframework"
#         if xcframework_src.exists():
#             if xcframework_dest.exists():
#                 shutil.rmtree(xcframework_dest)
#             shutil.copytree(xcframework_src, xcframework_dest)
#             colored_print(f"Copied XCFramework to {xcframework_dest}", Colors.OKGREEN)
#         else:
#             colored_print(f"Warning: XCFramework not found at {xcframework_src}", Colors.WARNING)

#         # Copy headers
#         headers_dest = package_dir / "Sources" / "Skia"
#         self.package_headers(headers_dest)

#         # Create dummy.cpp
#         with open(package_dir / "Sources" / "Skia" / "dummy.cpp", "w") as f:
#             f.write("// This file is needed to make SPM happy\n")

#         # Create Package.swift
#         package_swift_content = """
# // swift-tools-version:5.3
# import PackageDescription

# let package = Package(
#     name: "Skia",
#     products: [
#         .library(
#             name: "Skia",
#             targets: ["Skia", "SkiaXCFramework"])
#     ],
#     targets: [
#         .target(
#             name: "Skia",
#             dependencies: ["SkiaXCFramework"],
#             path: "Sources",
#             publicHeadersPath: "Skia"),
#         .binaryTarget(
#             name: "SkiaXCFramework",
#             path: "Skia/Skia.xcframework"),
#     ],
#     cxxLanguageStandard: .cxx14
# )
#         """
#         with open(package_dir / "Package.swift", "w") as f:
#             f.write(package_swift_content)

#         colored_print(f"Swift package created at {package_dir}", Colors.OKGREEN)
    

    def cleanup(self):
        for arch in self.archs:
            shutil.rmtree(self.build_tmp_dir(arch), ignore_errors=True)
        colored_print("Cleaned up temporary directories", Colors.OKBLUE)

    def setup_skia_repo(self):
        colored_print(f"Setting up Skia repository (branch: {self.branch})...", Colors.OKBLUE)
        if not SKIA_SRC_DIR.exists():
            clone_command = ["git", "clone"]
            if self.shallow_clone:
                clone_command.extend(["--depth", "1"])
            clone_command.extend(["--branch", self.branch, SKIA_GIT_URL, str(SKIA_SRC_DIR)])
            subprocess.run(clone_command, check=True)
        else:
            os.chdir(SKIA_SRC_DIR)
            fetch_command = ["git", "fetch"]
            if self.shallow_clone:
                fetch_command.extend(["--depth", "1"])
            fetch_command.extend(["origin", self.branch])
            subprocess.run(fetch_command, check=True)
            # Check out what was just fetched. A shallow clone's fetch refspec only
            # covers its original branch, so origin/<branch> may not exist and
            # `git checkout <branch>` cannot find another branch. -f discards
            # local changes (earlier patches), as reset --hard did.
            subprocess.run(["git", "checkout", "-f", "-B", self.branch, "FETCH_HEAD"], check=True)
        colored_print("Skia repository setup complete.", Colors.OKGREEN)

    def setup_gn_for_windows_arm64(self):
        """Download x64 GN binary for Windows ARM64 (works under emulation)."""
        import platform
        import urllib.request
        import zipfile
        import io

        # Only needed on Windows ARM64
        if sys.platform != "win32" or platform.machine().lower() not in ("arm64", "aarch64"):
            return

        gn_path = SKIA_SRC_DIR / "bin" / "gn.exe"
        if gn_path.exists():
            colored_print("GN binary already exists, skipping download.", Colors.OKBLUE)
            return

        colored_print("Downloading GN for Windows ARM64 (x64 version)...", Colors.OKBLUE)
        gn_url = "https://chrome-infra-packages.appspot.com/dl/gn/gn/windows-amd64/+/latest"

        try:
            gn_dir = SKIA_SRC_DIR / "bin"
            gn_dir.mkdir(parents=True, exist_ok=True)

            with urllib.request.urlopen(gn_url) as response:
                zip_data = io.BytesIO(response.read())

            with zipfile.ZipFile(zip_data) as zf:
                zf.extractall(gn_dir)

            colored_print(f"GN downloaded to {gn_path}", Colors.OKGREEN)
        except Exception as e:
            colored_print(f"Warning: Failed to download GN: {e}", Colors.WARNING)

    def generate_gn_args_summary(self, arch: str):
        gn_args = BASIC_GN_ARGS + self.variant_gn_args()
        gn_args += f"""
        is_debug = {"true" if self.config == 'Debug' else "false"}
        is_official_build = {"false" if self.config == 'Debug' else "true"}
        target_cpu = "{arch}"
        variant = "{self.variant}"
        """
        if self.platform == "win":
            gn_args += f'crt = "{self.crt}"\n'
        elif self.platform == "mac":
            gn_args += f'min_os_version = "{self.mac_min_version}"\n'
        elif self.platform == "ios":
            gn_args += f'min_os_version = "{self.ios_min_version}"\n'
        elif self.platform == "visionos":
            gn_args += f'min_os_version = "{self.visionos_min_version}"\n'
        # Remove leading whitespace from each line while preserving structure
        lines = [line.strip() for line in gn_args.strip().splitlines()]
        return '\n'.join(line for line in lines if line)

    def write_gn_args_summary(self):
        lib_dir = self.get_lib_dir(self.platform)
        if self.platform == "wasm":
            summary_file = lib_dir.parent / "gn_args.txt"
        else:
            summary_file = lib_dir / "gn_args.txt"

        summary_file.parent.mkdir(parents=True, exist_ok=True)

        with open(summary_file, "w") as f:
            f.write(f"Skia Build Summary for {self.platform} ({self.variant})\n")
            f.write(f"Configuration: {self.config}\n")
            f.write(f"Variant: {self.variant}\n")
            f.write(f"Architectures: {', '.join(self.archs)}\n\n")
            f.write("GN Arguments:\n")
            for arch in self.archs:
                f.write(f"\nFor {arch}:\n")
                f.write(self.generate_gn_args_summary(arch))
                f.write("\n")
        colored_print(f"GN args summary written to {summary_file}", Colors.OKGREEN)

    def modify_deps(self):
        deps_path = SKIA_SRC_DIR / "DEPS"
        if not deps_path.exists():
            colored_print(f"Error: {deps_path} not found.", Colors.FAIL)
            sys.exit(1)

        with open(deps_path, "r") as file:
            lines = file.readlines()

        with open(deps_path, "w") as file:
            for line in lines:
                if not any(exclude in line for exclude in EXCLUDE_DEPS):
                    file.write(line)
                else:
                    file.write(f"# {line}")

        colored_print(f"Modified {deps_path} to exclude specified dependencies.", Colors.OKGREEN)

    def patch_activate_emsdk(self):
        if not ACTIVATE_EMSDK_PATH.exists():
            colored_print(f"Error: {ACTIVATE_EMSDK_PATH} not found.", Colors.FAIL)
            sys.exit(1)

        with open(ACTIVATE_EMSDK_PATH, "r") as file:
            lines = file.readlines()

        with open(ACTIVATE_EMSDK_PATH, "w") as file:
            for line in lines:
                file.write(line)
                if line.strip() == "def main():":
                    file.write("    return\n")

        colored_print(f"Patched {ACTIVATE_EMSDK_PATH} to prevent emscripten downloading.", Colors.OKGREEN)

    def apply_patches(self):
        """Apply any patches from the patches directory."""
        patches_dir = Path(__file__).resolve().parent / "patches"
        if not patches_dir.exists():
            return

        os.chdir(SKIA_SRC_DIR)

        # Apply .patch files using git apply
        for patch_file in sorted(patches_dir.glob("*.patch")):
            colored_print(f"Applying patch: {patch_file.name}", Colors.OKBLUE)
            try:
                # Check if patch is already applied
                result = subprocess.run(
                    ["git", "apply", "--check", "--reverse", str(patch_file)],
                    capture_output=True, text=True
                )
                if result.returncode == 0:
                    colored_print(f"  Patch {patch_file.name} already applied, skipping.", Colors.OKCYAN)
                    continue

                # Apply the patch
                subprocess.run(["git", "apply", str(patch_file)], check=True)
                colored_print(f"  Applied {patch_file.name} successfully.", Colors.OKGREEN)
            except subprocess.CalledProcessError as e:
                colored_print(f"  Warning: Failed to apply {patch_file.name}: {e}", Colors.WARNING)

        # Apply Python patch scripts (for complex patches that can't use git diff)
        for patch_script in sorted(patches_dir.glob("apply_*.py")):
            colored_print(f"Running patch script: {patch_script.name}", Colors.OKBLUE)
            try:
                subprocess.run([sys.executable, str(patch_script), str(SKIA_SRC_DIR)], check=True)
                colored_print(f"  Ran {patch_script.name} successfully.", Colors.OKGREEN)
            except subprocess.CalledProcessError as e:
                colored_print(f"  Warning: Failed to run {patch_script.name}: {e}", Colors.WARNING)

    def run(self):
        self.parse_arguments()

        # Pin Apple deployment targets for Dawn's CMake sub-build, which doesn't
        # inherit GN's extra_cflags. CMake reads MACOSX_DEPLOYMENT_TARGET natively
        # on the Darwin path; the SKIA_* vars are read by the get_ios_settings /
        # get_visionos_settings helpers that patches/apply_dawn_ios_visionos.py
        # adds to Skia's third_party/dawn/cmake_utils.py. See gh issue #13.
        os.environ["MACOSX_DEPLOYMENT_TARGET"] = self.mac_min_version
        os.environ["SKIA_IOS_MIN_VERSION"] = self.ios_min_version
        os.environ["SKIA_VISIONOS_MIN_VERSION"] = self.visionos_min_version

        self.setup_depot_tools()
        self.setup_skia_repo()
        self.setup_gn_for_windows_arm64()

        # if self.config == "Release":
        #     self.modify_deps()

        # self.patch_activate_emsdk()

        self.sync_deps()
        self.apply_patches()
        if self.variant == "graphite":
            self.apply_wasm_graphite_patches()
            # GN compiles Graphite against these headers, so they come first.
            self.build_emdawnwebgpu_package()
        self.patch_dawn_crt_runtime()
        self.patch_dawn_disable_cxx_modules()
        self.patch_dawn_windows_arm64_target()
        self.patch_angle_build_gn()

        if "universal" in self.archs or self.xcframework:
            self.archs = ["x86_64", "arm64"]

        for arch in self.archs:
            self.generate_gn_args(arch)
            self.build_skia(arch)
            self.move_libs(arch)

        if self.platform == "mac" and self.archs == ["x86_64", "arm64"]:
            self.create_universal_binary()

        if self.xcframework:
            # Build for macOS
            self.combine_libraries("mac", "universal")

            # Build for iOS
            self.platform = "ios"
            self.archs = ["x86_64", "arm64"]
            for arch in self.archs:
                self.generate_gn_args(arch)
                self.build_skia(arch)
                self.move_libs(arch)
                self.combine_libraries("ios", arch)

            self.package_headers(BASE_DIR / "include")
            self.package_icu_data(BASE_DIR / "share")
            self.create_xcframework(with_headers=True)
        else:
            self.package_headers(BASE_DIR / "include")
            self.package_icu_data(BASE_DIR / "share")
            if any(self.win_angle_enabled(arch) for arch in self.archs):
                self.package_angle_headers(BASE_DIR / "include")

        # Copy generated Dawn headers (for Graphite WebGPU backend)
        if self.variant == "gpu":
            # Use the first arch's build dir for generated headers (they're the same across archs)
            first_arch = self.archs[0]
            build_dir = self.build_tmp_dir(first_arch)
            self.package_generated_dawn_headers(build_dir, BASE_DIR / "include")

        self.write_gn_args_summary()
        if self.variant == "graphite":
            self.write_wasm_graphite_metadata(self.archs[0])

        colored_print(f"Build completed successfully for {self.platform} {self.config} configuration with architectures: {', '.join(self.archs)}", Colors.OKGREEN)
        if hasattr(self, 'create_zip_all') and self.create_zip_all:
            self.create_all_platforms_zip()
        
        colored_print(f"Build completed successfully for {self.platform} {self.config} "
                     f"configuration with architectures: {', '.join(self.archs)}", 
                     Colors.OKGREEN)

    def create_all_platforms_zip(self):
        """Create a zip file containing headers and libraries for all platforms."""
        colored_print("Creating zip archive with all platforms...", Colors.OKBLUE)

        zip_path = BASE_DIR / f"skia-all-platforms-{self.variant}.zip"
        include_dir = BASE_DIR / "include"

        if not include_dir.exists():
            colored_print("Error: Include directory not found", Colors.FAIL)
            return

        try:
            import zipfile
            with zipfile.ZipFile(zip_path, 'w', zipfile.ZIP_DEFLATED) as zipf:
                def add(path):
                    """Add a file, or a directory tree, under its path relative to BASE_DIR."""
                    if path.is_file():
                        zipf.write(path, path.relative_to(BASE_DIR))
                        return
                    for root, _, files in os.walk(path):
                        for file in files:
                            file_path = Path(root) / file
                            zipf.write(file_path, file_path.relative_to(BASE_DIR))

                add(include_dir)

                # Add share directory (ICU data, etc.)
                share_dir = BASE_DIR / "share"
                if share_dir.exists():
                    add(share_dir)

                # Add all platform lib directories for current variant
                for platform in ["mac", "ios", "visionos", "win", "linux", "wasm"]:
                    lib_dir = self.get_lib_dir(platform)
                    if lib_dir.exists():
                        add(lib_dir)
                    else:
                        colored_print(f"Warning: {platform} library directory not found",
                                    Colors.WARNING)

                # wasm graphite archives can't be compiled against or linked without
                # the emdawnwebgpu package and metadata.json next to lib/.
                if self.variant == "graphite":
                    for extra in [self.emdawnwebgpu_dir(), self.wasm_graphite_root() / "metadata.json"]:
                        if extra.exists():
                            add(extra)
                        else:
                            colored_print(f"Warning: {extra} not found", Colors.WARNING)

            colored_print(f"Created zip archive at {zip_path}", Colors.OKGREEN)
        except Exception as e:
            colored_print(f"Error creating zip archive: {e}", Colors.FAIL)
if __name__ == "__main__":
    SkiaBuildScript().run()
