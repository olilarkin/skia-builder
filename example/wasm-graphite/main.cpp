// Skia Graphite on WebGPU in the browser.
//
// index.html requests a GPUDevice, configures nothing itself and calls
// start(device, canvasFormat). This file wraps the <canvas> as a WebGPU
// surface and, every animation frame, draws into its current texture with
// Graphite.
//
// Build: make example-wasm-graphite   Serve: make serve-wasm-graphite

#include "include/core/SkCanvas.h"
#include "include/core/SkColorSpace.h"
#include "include/core/SkPaint.h"
#include "include/core/SkPath.h"
#include "include/core/SkPathBuilder.h"
#include "include/core/SkRRect.h"
#include "include/core/SkSurface.h"
#include "include/effects/SkGradient.h"
#include "include/effects/SkRuntimeEffect.h"
#include "include/gpu/graphite/BackendTexture.h"
#include "include/gpu/graphite/Context.h"
#include "include/gpu/graphite/ContextOptions.h"
#include "include/gpu/graphite/Recorder.h"
#include "include/gpu/graphite/Recording.h"
#include "include/gpu/graphite/Surface.h"
#include "include/gpu/graphite/dawn/DawnBackendContext.h"
#include "include/gpu/graphite/dawn/DawnGraphiteTypes.h"

#include <emscripten/emscripten.h>
#include <emscripten/html5.h>
#include <webgpu/webgpu_cpp.h>

#include <cmath>
#include <memory>

namespace {

struct App {
    wgpu::Instance instance;
    wgpu::Device device;
    wgpu::Surface surface;
    wgpu::TextureFormat format = wgpu::TextureFormat::Undefined;
    int width = 0;
    int height = 0;
    // Graphite on wasm never blocks waiting for the GPU, so the Context must
    // outlive all submitted work: keep it for the lifetime of the page.
    std::unique_ptr<skgpu::graphite::Context> context;
    std::unique_ptr<skgpu::graphite::Recorder> recorder;
    sk_sp<SkRuntimeEffect> plasma;
};

App* gApp = nullptr;

// A runtime effect, compiled by Graphite to WGSL.
constexpr char kPlasmaSkSL[] = R"(
uniform float2 iResolution;
uniform float iTime;
half4 main(float2 p) {
    float2 uv = p / iResolution.xy;
    float v = sin(uv.x * 10.0 + iTime) + sin((uv.y * 10.0 + iTime) / 2.0) +
              sin((uv.x * 10.0 + uv.y * 10.0 + iTime) / 2.0);
    float3 c = 0.5 + 0.5 * cos(3.14159 * v + float3(0.0, 2.0, 4.0));
    return half4(half3(c * 0.35 + 0.1), 1.0);
}
)";

void configureSurface(App& app) {
    double cssW, cssH;
    emscripten_get_element_css_size("#canvas", &cssW, &cssH);
    const double dpr = emscripten_get_device_pixel_ratio();
    const int w = std::max(1, static_cast<int>(cssW * dpr));
    const int h = std::max(1, static_cast<int>(cssH * dpr));
    if (w == app.width && h == app.height) {
        return;
    }
    app.width = w;
    app.height = h;
    emscripten_set_canvas_element_size("#canvas", w, h);

    wgpu::SurfaceConfiguration config;
    config.device = app.device;
    config.format = app.format;
    // TextureBinding/CopySrc let Graphite sample or copy from the target when it needs to.
    config.usage = wgpu::TextureUsage::RenderAttachment | wgpu::TextureUsage::TextureBinding |
                   wgpu::TextureUsage::CopySrc;
    config.width = w;
    config.height = h;
    config.alphaMode = wgpu::CompositeAlphaMode::Opaque;
    app.surface.Configure(&config);
}

SkGradient gradient(SkSpan<const SkColor4f> colors) {
    return SkGradient(SkGradient::Colors(colors, SkTileMode::kClamp), SkGradient::Interpolation());
}

SkPath star(float cx, float cy, float outer, float inner, int points, float rotation) {
    SkPathBuilder b;
    for (int i = 0; i < points * 2; ++i) {
        const float r = (i % 2 == 0) ? outer : inner;
        const float a = rotation + i * SK_FloatPI / points;
        const SkPoint pt = {cx + r * std::cos(a), cy + r * std::sin(a)};
        i == 0 ? b.moveTo(pt) : b.lineTo(pt);
    }
    b.close();
    return b.detach();
}

void drawScene(SkCanvas* canvas, const App& app, float t) {
    const float w = static_cast<float>(app.width);
    const float h = static_cast<float>(app.height);

    // Background: the runtime effect.
    if (app.plasma) {
        SkRuntimeShaderBuilder builder(app.plasma);
        builder.uniform("iResolution") = SkV2{w, h};
        builder.uniform("iTime") = t;
        SkPaint paint;
        paint.setShader(builder.makeShader());
        canvas->drawPaint(paint);
    } else {
        canvas->clear(SkColorSetRGB(24, 24, 32));
    }

    // Orbiting circles with radial gradients.
    const float cx = w / 2, cy = h / 2;
    const float orbit = std::min(w, h) * 0.32f;
    for (int i = 0; i < 12; ++i) {
        const float a = t * 0.8f + i * (2 * SK_FloatPI / 12);
        const SkPoint c = {cx + orbit * std::cos(a), cy + orbit * std::sin(a)};
        const float radius = std::min(w, h) * (0.035f + 0.015f * std::sin(t * 2 + i));
        const SkScalar hsv[3] = {i * 30.0f, 0.8f, 1.0f};
        const SkColor4f colors[] = {SkColor4f::FromColor(SK_ColorWHITE),
                                    SkColor4f::FromColor(SkHSVToColor(hsv))};
        SkPaint paint;
        paint.setAntiAlias(true);
        paint.setShader(SkShaders::RadialGradient(c, radius, gradient(colors)));
        canvas->drawCircle(c, radius, paint);
    }

    // A rotating star with a sweep gradient and a stroke.
    const SkPath s = star(cx, cy, std::min(w, h) * 0.2f, std::min(w, h) * 0.09f, 5, t * 0.5f);
    const SkColor4f sweep[] = {SkColor4f::FromColor(0xFFFFC857), SkColor4f::FromColor(0xFFE9724C),
                               SkColor4f::FromColor(0xFFC5283D), SkColor4f::FromColor(0xFFFFC857)};
    SkPaint fill;
    fill.setAntiAlias(true);
    fill.setShader(SkShaders::SweepGradient({cx, cy}, gradient(sweep)));
    canvas->drawPath(s, fill);
    SkPaint stroke;
    stroke.setAntiAlias(true);
    stroke.setStyle(SkPaint::kStroke_Style);
    stroke.setStrokeWidth(std::min(w, h) * 0.008f);
    stroke.setColor(SK_ColorWHITE);
    canvas->drawPath(s, stroke);

    // A translucent rounded rectangle along the bottom.
    SkPaint panel;
    panel.setAntiAlias(true);
    panel.setColor(SkColorSetARGB(110, 255, 255, 255));
    const SkRect r = SkRect::MakeXYWH(w * 0.1f, h * 0.84f, w * 0.8f * (0.5f + 0.5f * std::sin(t)), h * 0.06f);
    canvas->drawRRect(SkRRect::MakeRectXY(r, h * 0.03f, h * 0.03f), panel);
}

bool frame(double timeMs, void*) {
    App& app = *gApp;
    configureSurface(app);

    wgpu::SurfaceTexture surfaceTexture;
    app.surface.GetCurrentTexture(&surfaceTexture);
    if (surfaceTexture.status != wgpu::SurfaceGetCurrentTextureStatus::SuccessOptimal &&
        surfaceTexture.status != wgpu::SurfaceGetCurrentTextureStatus::SuccessSuboptimal) {
        return true;  // Try again next frame.
    }

    const skgpu::graphite::BackendTexture backendTexture =
            skgpu::graphite::BackendTextures::MakeDawn(surfaceTexture.texture.Get());
    sk_sp<SkSurface> surface = SkSurfaces::WrapBackendTexture(
            app.recorder.get(), backendTexture, SkColorSpace::MakeSRGB(), /*props=*/nullptr);
    if (!surface) {
        emscripten_log(EM_LOG_ERROR, "WrapBackendTexture failed");
        return false;
    }

    drawScene(surface->getCanvas(), app, static_cast<float>(timeMs / 1000.0));

    std::unique_ptr<skgpu::graphite::Recording> recording = app.recorder->snap();
    skgpu::graphite::InsertRecordingInfo info;
    info.fRecording = recording.get();
    app.context->insertRecording(info);
    app.context->submit();
    // The browser presents the canvas texture when this task returns.
    return true;
}

}  // namespace

// Called from index.html with a device imported by Module.WebGPU.importJsDevice
// and the format from navigator.gpu.getPreferredCanvasFormat().
extern "C" EMSCRIPTEN_KEEPALIVE int start(WGPUDevice rawDevice, int bgra) {
    gApp = new App();
    App& app = *gApp;
    app.instance = wgpu::CreateInstance();
    app.device = wgpu::Device::Acquire(rawDevice);
    app.format = bgra ? wgpu::TextureFormat::BGRA8Unorm : wgpu::TextureFormat::RGBA8Unorm;

    wgpu::EmscriptenSurfaceSourceCanvasHTMLSelector canvasSource;
    canvasSource.selector = "#canvas";
    wgpu::SurfaceDescriptor surfaceDesc;
    surfaceDesc.nextInChain = &canvasSource;
    app.surface = app.instance.CreateSurface(&surfaceDesc);

    skgpu::graphite::DawnBackendContext backend;
    backend.fInstance = app.instance;
    backend.fDevice = app.device;
    backend.fQueue = app.device.GetQueue();
    // fTick defaults to nullptr on Emscripten: Graphite never blocks the main thread.
    app.context = skgpu::graphite::ContextFactory::MakeDawn(backend, skgpu::graphite::ContextOptions{});
    if (!app.context) {
        return 1;
    }
    app.recorder = app.context->makeRecorder();

    auto [effect, error] = SkRuntimeEffect::MakeForShader(SkString(kPlasmaSkSL));
    if (!effect) {
        emscripten_log(EM_LOG_WARN, "runtime effect: %s", error.c_str());
    }
    app.plasma = effect;

    emscripten_request_animation_frame_loop(frame, nullptr);
    return 0;
}
