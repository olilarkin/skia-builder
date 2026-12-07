# Set ulimit at the start (if possible)
$(shell ulimit -n 2048)

# Makefile for Skia static libs and example builds

SKIA_BUILDER = python3 build-skia.py

# Build directories
BUILD_DIR = $(shell pwd)/build
EXAMPLE_BUILD_DIR = $(shell pwd)/example/build-mac
WASM_EXAMPLE_BUILD_DIR = $(shell pwd)/example/build-wasm

# Skia paths
SKIA_SRC_DIR = $(BUILD_DIR)/src/skia
EMSDK_PATH = $(SKIA_SRC_DIR)/third_party/externals/emsdk

HTTP_PORT = 8080

.PHONY: skia-mac skia-ios skia-wasm skia-wasm-graphite example-wasm-graphite serve-wasm-graphite skia-linux clean example-mac example-wasm serve-wasm skia-xcframework skia-spm example-mac-graphite example-linux-graphite

# Default target
all: skia-mac example-mac

# Build Skia libraries
skia-mac:
	ulimit -n 2048 && $(SKIA_BUILDER) mac

skia-ios:
	$(SKIA_BUILDER) ios

skia-wasm:
	$(SKIA_BUILDER) wasm

# Graphite on WebGPU for the browser (patches target chrome/m158)
skia-wasm-graphite:
	$(SKIA_BUILDER) wasm -variant graphite -branch chrome/m158

# Build XCFramework combining iOS and macOS libraries
skia-xcframework:
	$(SKIA_BUILDER) xcframework

# Build example
example-mac: skia-mac
	mkdir -p $(EXAMPLE_BUILD_DIR) && \
	cmake $(shell pwd)/example/CMakeLists.txt -B $(EXAMPLE_BUILD_DIR) -DCMAKE_BUILD_TYPE=Release && \
	cmake --build $(EXAMPLE_BUILD_DIR)

# Build WebAssembly version of example
example-wasm: skia-wasm
	source $(EMSDK_PATH)/emsdk_env.sh && \
	mkdir -p $(WASM_EXAMPLE_BUILD_DIR) && \
	emcmake cmake $(shell pwd)/example/CMakeLists.txt -B $(WASM_EXAMPLE_BUILD_DIR) -DCMAKE_BUILD_TYPE=Release && \
	cmake --build $(WASM_EXAMPLE_BUILD_DIR)

# Serve WebAssembly example
serve-wasm: example-wasm
	source $(EMSDK_PATH)/emsdk_env.sh && \
	cd $(WASM_EXAMPLE_BUILD_DIR) && \
	emrun --port $(HTTP_PORT) --browser chrome example.html

# Graphite on WebGPU example (example/wasm-graphite). Uses Skia's own emsdk,
# because the archives only link with the Emscripten release they were built with.
WASM_GRAPHITE_BUILD_DIR = $(shell pwd)/example/build-wasm-graphite
SKIA_EMSCRIPTEN = $(BUILD_DIR)/src/skia/third_party/externals/emsdk/upstream/emscripten

example-wasm-graphite: skia-wasm-graphite
	cmake -S $(shell pwd)/example/wasm-graphite -B $(WASM_GRAPHITE_BUILD_DIR) -G Ninja \
		-DCMAKE_BUILD_TYPE=Release \
		-DCMAKE_TOOLCHAIN_FILE=$(SKIA_EMSCRIPTEN)/cmake/Modules/Platform/Emscripten.cmake && \
	cmake --build $(WASM_GRAPHITE_BUILD_DIR)

# WebGPU needs a secure context: localhost is one.
serve-wasm-graphite: example-wasm-graphite
	python3 -m http.server $(HTTP_PORT) --bind 127.0.0.1 -d $(WASM_GRAPHITE_BUILD_DIR)

# Build directories for native graphite examples
MAC_GRAPHITE_BUILD_DIR = $(shell pwd)/example/build-mac-graphite
LINUX_GRAPHITE_BUILD_DIR = $(shell pwd)/example/build-linux-graphite

# Build Skia for Linux
skia-linux:
	$(SKIA_BUILDER) linux

# Build native Graphite example for macOS (requires GLFW: brew install glfw)
example-mac-graphite: skia-mac
	mkdir -p $(MAC_GRAPHITE_BUILD_DIR) && \
	cmake $(shell pwd)/example/CMakeLists.txt -B $(MAC_GRAPHITE_BUILD_DIR) \
		-DCMAKE_BUILD_TYPE=Release \
		-DUSE_NATIVE_GRAPHITE=ON && \
	cmake --build $(MAC_GRAPHITE_BUILD_DIR)

# Build native Graphite example for Linux (requires GLFW: apt install libglfw3-dev)
example-linux-graphite: skia-linux
	mkdir -p $(LINUX_GRAPHITE_BUILD_DIR) && \
	cmake $(shell pwd)/example/CMakeLists.txt -B $(LINUX_GRAPHITE_BUILD_DIR) \
		-DCMAKE_BUILD_TYPE=Release \
		-DUSE_NATIVE_GRAPHITE=ON && \
	cmake --build $(LINUX_GRAPHITE_BUILD_DIR)

# Clean build artifacts
clean:
	rm -rf $(BUILD_DIR)
