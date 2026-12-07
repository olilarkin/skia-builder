# Skia Graphite on WebGPU in the browser.
#
# Links the archives of `build-skia.py wasm -variant graphite` (build/wasm-graphite),
# compiled with the flags and defines its metadata.json records, and the WebGPU
# JS glue of its emdawnwebgpu port. Emscripten must be the release in metadata.json.
#
#   make example-wasm-graphite   # configure + build into example/build-wasm-graphite
#   make serve-wasm-graphite     # serve it on http://localhost:8080
cmake_minimum_required(VERSION 3.20)  # string(JSON)
project(SkiaGraphiteWasm CXX)

if(NOT EMSCRIPTEN)
  message(FATAL_ERROR "Configure with the Emscripten toolchain (see the Makefile target example-wasm-graphite).")
endif()

set(SKIA_BUILD_DIR "${CMAKE_CURRENT_SOURCE_DIR}/../../build" CACHE PATH "skia-builder build directory")
set(SKIA_WASM_DIR "${SKIA_BUILD_DIR}/wasm-graphite")
set(METADATA_FILE "${SKIA_WASM_DIR}/metadata.json")
if(NOT EXISTS "${METADATA_FILE}")
  message(FATAL_ERROR "${METADATA_FILE} not found: run `make skia-wasm-graphite` first.")
endif()
file(READ "${METADATA_FILE}" METADATA)
set_property(DIRECTORY APPEND PROPERTY CMAKE_CONFIGURE_DEPENDS "${METADATA_FILE}")

# The archives only link with the Emscripten release they were built with.
string(JSON SKIA_EMSCRIPTEN GET "${METADATA}" emscripten)
if(NOT EMSCRIPTEN_VERSION VERSION_EQUAL SKIA_EMSCRIPTEN)
  message(FATAL_ERROR "Emscripten ${EMSCRIPTEN_VERSION} does not match the Skia archives (${SKIA_EMSCRIPTEN}).")
endif()

function(json_list out key)
  string(JSON n LENGTH "${METADATA}" ${key})
  set(items "")
  if(n GREATER 0)
    math(EXPR last "${n} - 1")
    foreach(i RANGE ${last})
      string(JSON item GET "${METADATA}" ${key} ${i})
      list(APPEND items "${item}")
    endforeach()
  endif()
  set(${out} "${items}" PARENT_SCOPE)
endfunction()

# Link the archives of the configuration the metadata describes: its defines
# must match the objects, so Debug defines can't be mixed with Release archives.
string(JSON SKIA_CONFIG GET "${METADATA}" config)
set(SKIA_LIB_DIR "${SKIA_WASM_DIR}/lib/${SKIA_CONFIG}")
if(NOT IS_DIRECTORY "${SKIA_LIB_DIR}")
  message(FATAL_ERROR "${SKIA_LIB_DIR} not found (metadata.json describes a ${SKIA_CONFIG} build).")
endif()

json_list(SKIA_CFLAGS cflags)
json_list(SKIA_DEFINES defines)
json_list(SKIA_LIBRARIES libraries)

add_executable(example main.cpp)
set_target_properties(example PROPERTIES SUFFIX ".js")
target_include_directories(example PRIVATE "${SKIA_BUILD_DIR}/include")
# Same flags and defines as the archives: they change the layout of Skia's types.
target_compile_options(example PRIVATE ${SKIA_CFLAGS})
target_compile_definitions(example PRIVATE ${SKIA_DEFINES})
# Also makes <webgpu/webgpu_cpp.h> come from the emdawnwebgpu package.
set(EMDAWNWEBGPU_PORT "${SKIA_WASM_DIR}/emdawnwebgpu/emdawnwebgpu.port.py")
target_compile_options(example PRIVATE "--use-port=${EMDAWNWEBGPU_PORT}")

foreach(lib ${SKIA_LIBRARIES})
  target_link_libraries(example PRIVATE "${SKIA_LIB_DIR}/${lib}")
endforeach()
target_link_options(example PRIVATE
  "--use-port=${EMDAWNWEBGPU_PORT}"
  "-sSUPPORT_LONGJMP=wasm"
  "-sMODULARIZE"
  "-sEXPORT_ES6"
  "-sENVIRONMENT=web"
  "-sALLOW_MEMORY_GROWTH"
  "-sEXPORTED_FUNCTIONS=_start"
  "-sEXPORTED_RUNTIME_METHODS=WebGPU"
)

configure_file(index.html "${CMAKE_CURRENT_BINARY_DIR}/index.html" COPYONLY)
