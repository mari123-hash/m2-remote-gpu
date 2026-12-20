#include <windows.h>
#include <d3d11.h>
#include <d3dcompiler.h>
#include <wrl/client.h>
#include <cstdio>
#include <cstdlib>

using Microsoft::WRL::ComPtr;

static const char shader[] = R"(
struct Vertex { float4 pos : SV_Position; float3 rgb : COLOR0; };
Vertex vs(uint id : SV_VertexID) {
    Vertex v;
    v.pos = float4(id == 0 ? 0 : (id == 1 ? 0.65 : -0.65),
                   id == 0 ? 0.75 : -0.65, 0, 1);
    v.rgb = id == 0 ? float3(1,0,0) : (id == 1 ? float3(0,1,0) : float3(0,0,1));
    return v;
}
float4 ps(Vertex v) : SV_Target { return float4(v.rgb, 1); }
)";

static void check(HRESULT hr, const char* operation) {
    if (FAILED(hr)) {
        std::fprintf(stderr, "%s failed (0x%08lX)\n", operation, (unsigned long)hr);
        std::exit(1);
    }
}

static ComPtr<ID3DBlob> compile(const char* entry, const char* profile) {
    ComPtr<ID3DBlob> code, errors;
    HRESULT hr = D3DCompile(shader, sizeof(shader) - 1, nullptr, nullptr, nullptr,
                            entry, profile, 0, 0, &code, &errors);
    if (errors)
        std::fwrite(errors->GetBufferPointer(), 1, errors->GetBufferSize(), stderr);
    check(hr, entry);
    return code;
}

static LRESULT CALLBACK windowProc(HWND hwnd, UINT msg, WPARAM w, LPARAM l) {
    if (msg == WM_DESTROY) {
        PostQuitMessage(0);
        return 0;
    }
    return DefWindowProcW(hwnd, msg, w, l);
}

int main() {
    WNDCLASSW wc{};
    wc.lpfnWndProc = windowProc;
    wc.hInstance = GetModuleHandleW(nullptr);
    wc.lpszClassName = L"M2RGTriangle";
    wc.hCursor = LoadCursorW(nullptr, MAKEINTRESOURCEW(32512));
    if (!RegisterClassW(&wc)) {
        std::fprintf(stderr, "RegisterClass failed (%lu)\n", GetLastError());
        return 1;
    }
    const DWORD style = WS_CAPTION | WS_SYSMENU | WS_MINIMIZEBOX;
    RECT rect{0, 0, 800, 600};
    AdjustWindowRect(&rect, style, FALSE);
    HWND hwnd = CreateWindowW(wc.lpszClassName, L"M2RG DX11 Triangle", style,
        CW_USEDEFAULT, CW_USEDEFAULT, rect.right - rect.left, rect.bottom - rect.top,
        nullptr, nullptr, wc.hInstance, nullptr);
    if (!hwnd) {
        std::fprintf(stderr, "CreateWindow failed (%lu)\n", GetLastError());
        return 1;
    }

    DXGI_SWAP_CHAIN_DESC desc{};
    desc.BufferDesc.Format = DXGI_FORMAT_R8G8B8A8_UNORM;
    desc.SampleDesc.Count = 1;
    desc.BufferUsage = DXGI_USAGE_RENDER_TARGET_OUTPUT;
    desc.BufferCount = 1;
    desc.OutputWindow = hwnd;
    desc.Windowed = TRUE;
    ComPtr<IDXGISwapChain> swap;
    ComPtr<ID3D11Device> device;
    ComPtr<ID3D11DeviceContext> ctx;
    const D3D_FEATURE_LEVEL level = D3D_FEATURE_LEVEL_11_0;
    check(D3D11CreateDeviceAndSwapChain(nullptr, D3D_DRIVER_TYPE_HARDWARE, nullptr,
        0, &level, 1, D3D11_SDK_VERSION, &desc, &swap, &device, nullptr, &ctx),
        "D3D11CreateDeviceAndSwapChain");

    ComPtr<ID3D11Texture2D> buffer;
    ComPtr<ID3D11RenderTargetView> target;
    check(swap->GetBuffer(0, IID_PPV_ARGS(buffer.GetAddressOf())), "GetBuffer");
    check(device->CreateRenderTargetView(buffer.Get(), nullptr, &target), "CreateRenderTargetView");
    auto vertex = compile("vs", "vs_5_0");
    auto pixel = compile("ps", "ps_5_0");
    ComPtr<ID3D11VertexShader> vs;
    ComPtr<ID3D11PixelShader> ps;
    check(device->CreateVertexShader(vertex->GetBufferPointer(), vertex->GetBufferSize(),
                                    nullptr, &vs), "CreateVertexShader");
    check(device->CreatePixelShader(pixel->GetBufferPointer(), pixel->GetBufferSize(),
                                   nullptr, &ps), "CreatePixelShader");
    D3D11_VIEWPORT viewport{0, 0, 800, 600, 0, 1};
    ctx->RSSetViewports(1, &viewport);
    ctx->OMSetRenderTargets(1, target.GetAddressOf(), nullptr);
    ctx->IASetPrimitiveTopology(D3D11_PRIMITIVE_TOPOLOGY_TRIANGLELIST);
    ctx->VSSetShader(vs.Get(), nullptr, 0);
    ctx->PSSetShader(ps.Get(), nullptr, 0);
    ShowWindow(hwnd, SW_SHOW);
    const float clear[] = {0.025f, 0.04f, 0.08f, 1};
    MSG msg{};
    for (;;) {
        while (PeekMessageW(&msg, nullptr, 0, 0, PM_REMOVE)) {
            if (msg.message == WM_QUIT) return 0;
            TranslateMessage(&msg);
            DispatchMessageW(&msg);
        }
        if (IsIconic(hwnd)) {
            WaitMessage();
            continue;
        }
        ctx->ClearRenderTargetView(target.Get(), clear);
        ctx->Draw(3, 0);
        check(swap->Present(1, 0), "Present");
    }
}
