# Graphite on WebGPU for wasm

These patches let Skia's Graphite Dawn backend compile for wasm against
**emdawnwebgpu** (Dawn's Emscripten bindings, generated from the Dawn revision
Skia pins). In the browser, WebGPU comes from the browser itself, so Dawn native
is neither built nor linked.

They are applied in sorted filename order, only for
`build-skia.py wasm -variant graphite`, and the build stops if one does not apply.
They target `chrome/m158`.

| Patch | Purpose |
|---|---|
| `graphite-emdawnwebgpu.patch` | Ports the `__EMSCRIPTEN__` code in `src/gpu/graphite/dawn/` to the current WebGPU API (new type names, `wgpu::CallbackMode` callbacks). |
| `graphite-wasm-storage-buffers-immediates.patch` | Lets wasm use storage buffers and immediates when the device supports them. Depends on the patch above. |
| `wasm-emdawnwebgpu-dependency.patch` | Adds the `skia_emdawnwebgpu_dir` GN arg: when set for wasm, the `dawn` target only adds the emdawnwebgpu headers instead of building Dawn and Tint with CMake. |
| `wasm-optional-pthreads.patch` | Adds `skia_wasm_enable_pthreads`, so the archives can be built without threads and used on pages that are not cross-origin isolated. |

## Source

Copied unchanged from React Native Skia
(<https://github.com/wcandillon/react-native-skia>, commit
`97efb063c81504afa6664df71e6c55daf053570d`,
`packages/skia/scripts/skia-patches/`), MIT licensed: see
`LICENSE-react-native-skia.md`. `build-skia.py`'s emdawnwebgpu package step
is a Python port of `buildEmdawnwebgpuPackage()` in that repository's
`packages/skia/scripts/wasm-configuration.ts`.
