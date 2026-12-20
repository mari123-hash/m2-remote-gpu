#if !defined(_WIN32) && !defined(_POSIX_C_SOURCE)
#define _POSIX_C_SOURCE 200809L /* clock_gettime, poll under -std=c11 */
#endif
#include "m2rg_icd.h"
#if defined(_MSC_VER) && !defined(__clang__)
#include <intrin.h>
#else
#include <stdatomic.h>
#endif
#if defined(_WIN32)
#ifndef M2RG_FREESTANDING
#include <stdlib.h>
#include <string.h>
#elif defined(_MSC_VER) && !defined(__clang__)
#include <intrin.h> /* __readgsqword */
#endif
#else
/* POSIX socket backend (Linux/macOS). Included before the freestanding
   allocation macros below so system declarations stay intact; a
   freestanding Linux .so therefore still links libc for sockets/stdio
   while handle allocation uses the fixed pool. Only the Windows
   freestanding DLL is fully import-free. */
#include <arpa/inet.h>
#include <errno.h>
#include <fcntl.h>
#include <netinet/in.h>
#include <netinet/tcp.h>
#include <poll.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/time.h>
#include <time.h>
#include <unistd.h>
#endif
#ifdef M2RG_FREESTANDING
/* Cross-build without a Windows CRT/import libraries (clang + ld.lld):
   fixed dispatch pools and local string/memory helpers. */
void *memcpy(void *dst, const void *src, size_t n)
{
    unsigned char *d = dst;
    const unsigned char *s = src;
    for (size_t i = 0; i < n; ++i) d[i] = s[i];
    return dst;
}
void *memset(void *dst, int c, size_t n)
{
    unsigned char *d = dst;
    for (size_t i = 0; i < n; ++i) d[i] = (unsigned char)c;
    return dst;
}
int strcmp(const char *a, const char *b)
{
    while (*a && *a == *b) { ++a; ++b; }
    return (unsigned char)*a - (unsigned char)*b;
}
char *strcpy(char *dst, const char *src)
{
    char *d = dst;
    while ((*d++ = *src++)) {}
    return dst;
}
size_t strlen(const char *s)
{
    size_t n = 0;
    while (s[n]) ++n;
    return n;
}
int memcmp(const void *a, const void *b, size_t n)
{
    const unsigned char *x = a, *y = b;
    for (size_t i = 0; i < n; ++i)
        if (x[i] != y[i]) return x[i] - y[i];
    return 0;
}
#define POOL_SLOTS 64
#define POOL_SLOT_BYTES 2048
static _Alignas(16) unsigned char pool[POOL_SLOTS][POOL_SLOT_BYTES];
static unsigned char busy[POOL_SLOTS];
static void *pool_alloc(size_t n, int zero)
{
    if (n > POOL_SLOT_BYTES) return NULL;
    for (unsigned i = 0; i < POOL_SLOTS; i++) {
        if (busy[i]) continue;
        busy[i] = 1;
        if (zero) memset(pool[i], 0, n);
        return pool[i];
    }
    return NULL;
}
static void pool_free(void *ptr)
{
    for (unsigned i = 0; i < POOL_SLOTS; i++)
        if (ptr == pool[i]) busy[i] = 0;
}
#define calloc(count, size) pool_alloc((count) * (size), 1)
#define malloc(size) pool_alloc(size, 0)
#define free(p) pool_free(p)
/* No CRT: the loader only needs a successful attach. */
#ifdef _WIN32
int __stdcall DllMainCRTStartup(void *instance, unsigned reason, void *reserved)
{
    (void)instance;
    (void)reason;
    (void)reserved;
    return 1;
}
#endif
#else
#include <stdlib.h>
#include <string.h>
#endif

#define LENGTH(a) (sizeof(a) / sizeof((a)[0]))
#define API_VERSION ((1u << 22) | (4u << 12) | 357u)
#define ICD_LOADER_MAGIC 0x01CDC0DEu
/* Loader owns the first word after dispatch setup. */
struct Physical { uintptr_t dispatch; };
struct Instance {
    uintptr_t dispatch;
    struct Physical physical;
    /* Mac TCP link state (see docs/icd-tcp.md). sock is only valid
       while tcp_connected is set; negotiated_* hold the HELLO_ACK
       capabilities for the submit path. */
    uintptr_t sock;
    uint64_t sequence;
    uint32_t negotiated_max_payload;
    uint64_t negotiated_features;
    int tcp_connected;
    /* Null-descriptor dummy resources already transferred on this
       connection (see desc_write substitution). Per-instance so a
       reconnect re-sends them to the fresh receiver. */
    int null_texture_sent;
    int null_buffer_sent;
};
enum { FAMILY_COUNT = 4 };
struct Queue { uintptr_t dispatch; VkDevice device; };
struct Device {
    uintptr_t dispatch;
    VkInstance instance;
    struct Queue queues[FAMILY_COUNT][16];
    VkBool32 enabled[FAMILY_COUNT];
};

_Static_assert(sizeof(VkPhysicalDeviceMemoryProperties) == 520, "memory ABI");
_Static_assert(sizeof(VkImageFormatProperties) == 32, "image format ABI");

_Static_assert(sizeof(VkPhysicalDeviceProperties) == 824, "properties ABI");
_Static_assert(sizeof(VkPhysicalDeviceFeatures) == 55 * 4, "features ABI");
#ifdef M2RG_FREESTANDING
_Static_assert(sizeof(struct Instance) <= POOL_SLOT_BYTES, "instance pool slot");
_Static_assert(sizeof(struct Device) <= POOL_SLOT_BYTES, "device pool slot");
#endif

/* ---- Mac TCP link: HELLO and command transfer (docs/icd-tcp.md) ----
   Only attempted when M2RG_MAC_HOST is set; any failure is logged and
   vkCreateInstance still succeeds so enumeration never breaks. The
   wire format mirrors src/m2rg/protocol.py: an 18-byte big-endian
   prefix ("M2RG", version, type, sequence, payload length), a CRC32
   over prefix+payload, then the payload. HELLO carries the 13-byte
   Capabilities payload (version, max_payload, features). */
#define M2RG_DEFAULT_PORT 47610u
#define M2RG_CONNECT_TIMEOUT_MS 2000
#define M2RG_IO_TIMEOUT_MS 2000
#define M2RG_PROTO_VERSION 1u
#define M2RG_TYPE_HELLO 1u
#define M2RG_TYPE_HELLO_ACK 2u
#define M2RG_TYPE_COMMAND_BATCH 5u
#define M2RG_TYPE_BUFFER_UPLOAD 6u
#define M2RG_TYPE_TEXTURE_UPLOAD 7u
#define M2RG_TYPE_PRESENT 8u
#define M2RG_TYPE_VK_SUBMIT 12u
#define M2RG_TYPE_SHUTDOWN 9u
#define M2RG_TYPE_ERROR 10u
#define M2RG_OFFER_MAX_PAYLOAD (1u << 20)
#define M2RG_OFFER_FEATURES 127u
#define M2RG_VK_COMMANDS 64u
#define M2RG_FRAME_HEADER 22u    /* 18-byte prefix + 4-byte CRC */
#define M2RG_CAPS_PAYLOAD 13u
#define M2RG_MAX_ACK_PAYLOAD 1024u
#define M2RG_INVALID_SOCK (~(uintptr_t)0)

/* Platform layer. plat_getenv: 1 = copied, 0 = unset/empty, -1 = error
   or too long. Socket errors are reported as a platform error code
   (WSAGetLastError on Windows, errno on POSIX); 0 means clean EOF. */
static int plat_getenv(const char *name, char *buf, size_t cap);
static void plat_log(const char *line);
static uintptr_t plat_connect(const unsigned char ip[4], uint32_t port, int *err);
/* Send/receive against an absolute plat_now_ms() deadline so a peer
   trickling one byte per timeout cannot stall instance creation. */
static uint64_t plat_now_ms(void);
static int plat_send_all(uintptr_t sock, const unsigned char *data, size_t len,
                         uint64_t deadline_ms, int *err);
static int plat_recv_exact(uintptr_t sock, unsigned char *data, size_t len,
                           uint64_t deadline_ms, int *err);
static void plat_close(uintptr_t sock);

/* Tiny log builder: the freestanding build has no printf. */
struct LogBuf { char buf[320]; size_t len; };
static void log_raw(struct LogBuf *log, const char *text, size_t len)
{
    if (log->len + len >= sizeof log->buf) len = sizeof log->buf - 1 - log->len;
    memcpy(log->buf + log->len, text, len);
    log->len += len;
    log->buf[log->len] = '\0';
}
static void log_str(struct LogBuf *log, const char *text)
{
    log_raw(log, text, strlen(text));
}
/* Server-supplied text: printable ASCII only, so a hostile or broken
   peer cannot inject extra log lines. */
static void log_sanitized(struct LogBuf *log, const unsigned char *data, size_t len)
{
    if (len > 96) len = 96;
    for (size_t i = 0; i < len; ++i) {
        char ch = data[i] >= 0x20 && data[i] < 0x7f ? (char)data[i] : '?';
        log_raw(log, &ch, 1);
    }
}
static void log_u64(struct LogBuf *log, uint64_t value)
{
    char digits[20];
    size_t n = 0;
    do { digits[n++] = (char)('0' + value % 10); value /= 10; } while (value);
    while (n) log_raw(log, &digits[--n], 1);
}
static void log_i64(struct LogBuf *log, int64_t value)
{
    if (value < 0) {
        log_str(log, "-");
        log_u64(log, (uint64_t)(-(value + 1)) + 1);
    } else {
        log_u64(log, (uint64_t)value);
    }
}
static void log_hex64(struct LogBuf *log, uint64_t value)
{
    log_str(log, "0x");
    int started = 0;
    for (int shift = 60; shift >= 0; shift -= 4) {
        unsigned digit = (unsigned)(value >> shift) & 0xfu;
        if (digit || started || !shift) {
            char ch = (char)(digit < 10 ? '0' + digit : 'a' + digit - 10);
            log_raw(log, &ch, 1);
            started = 1;
        }
    }
}
static void log_flush(struct LogBuf *log)
{
    log_str(log, "\n");
    plat_log(log->buf);
}
static void log_host_port(struct LogBuf *log, const char *host, uint32_t port)
{
    log_str(log, host);
    log_str(log, ":");
    log_u64(log, port);
}

/* IPv4 dotted-quad only for now (no DNS: deterministic, cannot stall
   on a resolver). Hostnames are rejected and logged, instance still
   succeeds. */
static int parse_ipv4(const char *text, unsigned char ip[4])
{
    for (int part = 0; part < 4; ++part) {
        if (*text < '0' || *text > '9') return 0;
        unsigned value = 0;
        int digits = 0;
        while (*text >= '0' && *text <= '9') {
            value = value * 10 + (unsigned)(*text++ - '0');
            if (++digits > 3 || value > 255) return 0;
        }
        ip[part] = (unsigned char)value;
        if (part < 3) {
            if (*text++ != '.') return 0;
        } else if (*text) {
            return 0;
        }
    }
    return 1;
}
static int parse_port(const char *text, uint32_t *port)
{
    if (!*text) return 0;
    uint32_t value = 0;
    for (; *text; ++text) {
        if (*text < '0' || *text > '9') return 0;
        value = value * 10 + (uint32_t)(*text - '0');
        if (value > 65535) return 0;
    }
    if (!value) return 0;
    *port = value;
    return 1;
}

static uint32_t m2rg_crc32(uint32_t crc, const unsigned char *data, size_t len)
{
    crc = ~crc;
    for (size_t i = 0; i < len; ++i) {
        crc ^= data[i];
        for (int bit = 0; bit < 8; ++bit)
            crc = (crc >> 1) ^ (0xEDB88320u & (uint32_t)-(int32_t)(crc & 1u));
    }
    return ~crc;
}
static void put_be32(unsigned char *out, uint32_t value)
{
    out[0] = (unsigned char)(value >> 24);
    out[1] = (unsigned char)(value >> 16);
    out[2] = (unsigned char)(value >> 8);
    out[3] = (unsigned char)value;
}
static void put_be64(unsigned char *out, uint64_t value)
{
    put_be32(out, (uint32_t)(value >> 32));
    put_be32(out + 4, (uint32_t)value);
}
static uint32_t get_be32(const unsigned char *in)
{
    return ((uint32_t)in[0] << 24) | ((uint32_t)in[1] << 16) |
           ((uint32_t)in[2] << 8) | (uint32_t)in[3];
}
static uint64_t get_be64(const unsigned char *in)
{
    return ((uint64_t)get_be32(in) << 32) | get_be32(in + 4);
}
static size_t build_frame(unsigned char *out, unsigned type, uint64_t sequence,
                          const unsigned char *payload, uint32_t payload_len)
{
    memcpy(out, "M2RG", 4);
    out[4] = M2RG_PROTO_VERSION;
    out[5] = (unsigned char)type;
    put_be64(out + 6, sequence);
    put_be32(out + 14, payload_len);
    uint32_t crc = m2rg_crc32(0, out, 18);
    crc = m2rg_crc32(crc, payload, payload_len);
    put_be32(out + 18, crc);
    if (payload_len) memcpy(out + M2RG_FRAME_HEADER, payload, payload_len);
    return M2RG_FRAME_HEADER + payload_len;
}

#if defined(_WIN32)
/* Windows backend. ws2_32 is always loaded dynamically so no build
   needs a ws2_32 import library. In the freestanding DLL there are no
   imports at all: kernel32 entry points are resolved by walking the
   PEB module list and parsing PE export tables. Modern kernel32
   forwards many APIs to KernelBase.dll, so a forwarded export (RVA
   pointing inside the export directory) falls back to KernelBase,
   which holds the real implementations. In normal MSVC/MinGW builds
   the same kernel32 functions are ordinary imports (kernel32 is in
   the default link set); only ws2_32 stays dynamic. */
typedef void *(__stdcall *PFN_LoadLibraryA)(const char *);
typedef void *(__stdcall *PFN_GetProcAddress)(void *, const char *);
typedef unsigned long (__stdcall *PFN_GetEnvironmentVariableA)(const char *, char *,
                                                               unsigned long);
typedef void (__stdcall *PFN_OutputDebugStringA)(const char *);
typedef void *(__stdcall *PFN_GetStdHandle)(long);
typedef int (__stdcall *PFN_WriteFile)(void *, const void *, unsigned long,
                                       unsigned long *, void *);
typedef uint64_t (__stdcall *PFN_GetTickCount64)(void);
static struct {
    PFN_LoadLibraryA LoadLibraryA;
    PFN_GetProcAddress GetProcAddress;
    PFN_GetEnvironmentVariableA GetEnvironmentVariableA;
    PFN_OutputDebugStringA OutputDebugStringA;
    PFN_GetStdHandle GetStdHandle;
    PFN_WriteFile WriteFile;
    PFN_GetTickCount64 GetTickCount64;
    /* Set only after successful resolution (see win_resolve_kernel). */
    volatile int tried, ok;
} win_kernel;

#ifdef M2RG_FREESTANDING
static uintptr_t win_peb(void)
{
#if defined(_MSC_VER) && !defined(__clang__)
    return __readgsqword(0x60);
#else
    uintptr_t peb;
    __asm__ volatile("movq %%gs:0x60, %0" : "=r"(peb));
    return peb;
#endif
}
static int win_name_eq(const uint16_t *name, uint16_t bytes, const char *ascii)
{
    size_t len = strlen(ascii);
    if (bytes != len * 2) return 0;
    for (size_t i = 0; i < len; ++i) {
        unsigned wide = name[i], narrow = (unsigned char)ascii[i];
        if (wide >= 'A' && wide <= 'Z') wide += 'a' - 'A';
        if (narrow >= 'A' && narrow <= 'Z') narrow += 'a' - 'A';
        if (wide != narrow) return 0;
    }
    return 1;
}
/* x64 PEB/LDR offsets: PEB.Ldr +0x18, Ldr.InMemoryOrderModuleList
   +0x20; each link sits at entry+0x10, DllBase +0x30, BaseDllName
   (UNICODE_STRING) +0x58 with its buffer pointer at +0x60. */
static void *win_find_module(const char *name)
{
    uintptr_t peb = win_peb();
    if (!peb) return NULL;
    uintptr_t ldr = *(const uintptr_t *)(peb + 0x18);
    if (!ldr) return NULL;
    uintptr_t head = ldr + 0x20;
    for (uintptr_t link = *(const uintptr_t *)head; link && link != head;
         link = *(const uintptr_t *)link) {
        uintptr_t entry = link - 0x10;
        uint16_t bytes = *(const uint16_t *)(entry + 0x58);
        const uint16_t *buffer = *(const uint16_t *const *)(entry + 0x60);
        if (buffer && win_name_eq(buffer, bytes, name))
            return *(void *const *)(entry + 0x30);
    }
    return NULL;
}
static void *win_export(void *base, const char *name)
{
    unsigned char *image = base;
    if (!image || image[0] != 'M' || image[1] != 'Z') return NULL;
    unsigned char *nt = image + *(const uint32_t *)(image + 0x3c);
    if (memcmp(nt, "PE\0\0", 4)) return NULL;
    if (*(const uint16_t *)(nt + 24) != 0x20b) return NULL; /* PE32+ */
    uint32_t dir_rva = *(const uint32_t *)(nt + 24 + 112);
    uint32_t dir_size = *(const uint32_t *)(nt + 24 + 116);
    if (!dir_rva) return NULL;
    const unsigned char *dir = image + dir_rva;
    uint32_t names = *(const uint32_t *)(dir + 24);
    const uint32_t *funcs = (const uint32_t *)(image + *(const uint32_t *)(dir + 28));
    const uint32_t *name_rvas = (const uint32_t *)(image + *(const uint32_t *)(dir + 32));
    const uint16_t *ordinals = (const uint16_t *)(image + *(const uint32_t *)(dir + 36));
    for (uint32_t i = 0; i < names; ++i) {
        if (!strcmp((const char *)(image + name_rvas[i]), name)) {
            uint32_t rva = funcs[ordinals[i]];
            if (rva >= dir_rva && rva < dir_rva + dir_size) return NULL; /* forwarder */
            return image + rva;
        }
    }
    return NULL;
}
static void *win_kernel_proc(const char *name)
{
    void *proc = win_export(win_find_module("kernel32.dll"), name);
    if (!proc) proc = win_export(win_find_module("KernelBase.dll"), name);
    return proc;
}
/* No lock: concurrent first calls may resolve twice (writing the same
   pointers), so tried is only set after a successful resolution and
   failures simply retry on the next call. */
static int win_resolve_kernel(void)
{
    if (win_kernel.tried) return win_kernel.ok;
    win_kernel.LoadLibraryA = (PFN_LoadLibraryA)win_kernel_proc("LoadLibraryA");
    win_kernel.GetProcAddress = (PFN_GetProcAddress)win_kernel_proc("GetProcAddress");
    win_kernel.GetEnvironmentVariableA =
        (PFN_GetEnvironmentVariableA)win_kernel_proc("GetEnvironmentVariableA");
    win_kernel.OutputDebugStringA =
        (PFN_OutputDebugStringA)win_kernel_proc("OutputDebugStringA");
    win_kernel.GetStdHandle = (PFN_GetStdHandle)win_kernel_proc("GetStdHandle");
    win_kernel.WriteFile = (PFN_WriteFile)win_kernel_proc("WriteFile");
    win_kernel.GetTickCount64 =
        (PFN_GetTickCount64)win_kernel_proc("GetTickCount64");
    win_kernel.ok = win_kernel.LoadLibraryA && win_kernel.GetProcAddress &&
                    win_kernel.GetEnvironmentVariableA;
    if (win_kernel.ok) win_kernel.tried = 1;
    return win_kernel.ok;
}
#else
__declspec(dllimport) void *__stdcall LoadLibraryA(const char *);
__declspec(dllimport) void *__stdcall GetProcAddress(void *, const char *);
__declspec(dllimport) unsigned long __stdcall GetEnvironmentVariableA(const char *, char *,
                                                                      unsigned long);
__declspec(dllimport) void __stdcall OutputDebugStringA(const char *);
__declspec(dllimport) void *__stdcall GetStdHandle(long);
__declspec(dllimport) int __stdcall WriteFile(void *, const void *, unsigned long,
                                              unsigned long *, void *);
__declspec(dllimport) uint64_t __stdcall GetTickCount64(void);
static int win_resolve_kernel(void)
{
    if (win_kernel.tried) return win_kernel.ok;
    win_kernel.LoadLibraryA = LoadLibraryA;
    win_kernel.GetProcAddress = GetProcAddress;
    win_kernel.GetEnvironmentVariableA = GetEnvironmentVariableA;
    win_kernel.OutputDebugStringA = OutputDebugStringA;
    win_kernel.GetStdHandle = GetStdHandle;
    win_kernel.WriteFile = WriteFile;
    win_kernel.GetTickCount64 = GetTickCount64;
    win_kernel.ok = 1;
    win_kernel.tried = 1;
    return 1;
}
#endif

static int plat_getenv(const char *name, char *buf, size_t cap)
{
    if (!win_resolve_kernel()) return -1;
    unsigned long len = win_kernel.GetEnvironmentVariableA(name, buf, (unsigned long)cap);
    if (!len) return 0; /* unset or empty (error also lands here) */
    if (len >= cap) return -1;
    return 1;
}
static void plat_log(const char *line)
{
    if (!win_resolve_kernel()) return;
    if (win_kernel.OutputDebugStringA) win_kernel.OutputDebugStringA(line);
    /* Also write to stderr when there is one (console probe runs);
       GUI processes without a valid handle just fail silently. */
    if (win_kernel.GetStdHandle && win_kernel.WriteFile) {
        void *handle = win_kernel.GetStdHandle(-12); /* STD_ERROR_HANDLE */
        if (handle && handle != (void *)-(intptr_t)1) {
            unsigned long written = 0;
            win_kernel.WriteFile(handle, line, (unsigned long)strlen(line), &written, NULL);
        }
    }
}

typedef uintptr_t (__stdcall *PFN_socket)(int, int, int);
typedef int (__stdcall *PFN_connect)(uintptr_t, const void *, int);
typedef int (__stdcall *PFN_send)(uintptr_t, const char *, int, int);
typedef int (__stdcall *PFN_recv)(uintptr_t, char *, int, int);
typedef int (__stdcall *PFN_closesocket)(uintptr_t);
typedef int (__stdcall *PFN_setsockopt)(uintptr_t, int, int, const char *, int);
typedef int (__stdcall *PFN_getsockopt)(uintptr_t, int, int, char *, int *);
typedef int (__stdcall *PFN_ioctlsocket)(uintptr_t, long, unsigned long *);
typedef int (__stdcall *PFN_select)(int, void *, void *, void *, void *);
typedef int (__stdcall *PFN_WSAStartup)(unsigned short, void *);
typedef int (__stdcall *PFN_WSAGetLastError)(void);
static struct {
    PFN_socket socket;
    PFN_connect connect;
    PFN_send send;
    PFN_recv recv;
    PFN_closesocket closesocket;
    PFN_setsockopt setsockopt;
    PFN_getsockopt getsockopt;
    PFN_ioctlsocket ioctlsocket;
    PFN_select select;
    PFN_WSAGetLastError WSAGetLastError;
    volatile int tried, ok;
} win_ws;

/* WSAStartup runs once per process and is never paired with
   WSACleanup: the ICD may be loaded for the process lifetime and the
   reference count is ours alone. Resolution is not locked; concurrent
   first calls may resolve twice (same pointers, extra LoadLibrary /
   WSAStartup reference counts), so tried is set only on success. */
static int win_resolve_ws(void)
{
    if (win_ws.tried) return win_ws.ok;
    if (!win_resolve_kernel()) return 0;
    void *dll = win_kernel.LoadLibraryA("ws2_32.dll");
    if (!dll) return 0;
#define WS_PROC(field) win_ws.field = (PFN_##field)win_kernel.GetProcAddress(dll, #field)
    WS_PROC(socket);
    WS_PROC(connect);
    WS_PROC(send);
    WS_PROC(recv);
    WS_PROC(closesocket);
    WS_PROC(setsockopt);
    WS_PROC(getsockopt);
    WS_PROC(ioctlsocket);
    WS_PROC(select);
    WS_PROC(WSAGetLastError);
#undef WS_PROC
    PFN_WSAStartup startup =
        (PFN_WSAStartup)win_kernel.GetProcAddress(dll, "WSAStartup");
    win_ws.ok = win_ws.socket && win_ws.connect && win_ws.send && win_ws.recv &&
                win_ws.closesocket && win_ws.setsockopt && win_ws.getsockopt &&
                win_ws.ioctlsocket && win_ws.select && win_ws.WSAGetLastError && startup;
    if (win_ws.ok) {
        unsigned char wsadata[512];
        if (startup(0x0202, wsadata)) win_ws.ok = 0;
    }
    if (win_ws.ok) win_ws.tried = 1;
    return win_ws.ok;
}

static uint64_t plat_now_ms(void)
{
    return win_resolve_kernel() && win_kernel.GetTickCount64
               ? win_kernel.GetTickCount64() : 0;
}
static void plat_close(uintptr_t sock)
{
    if (sock != M2RG_INVALID_SOCK && win_resolve_ws()) win_ws.closesocket(sock);
}
static uintptr_t plat_connect(const unsigned char ip[4], uint32_t port, int *err)
{
    *err = -1; /* dynamic-load/resolve failure */
    if (!win_resolve_ws()) return M2RG_INVALID_SOCK;
    uintptr_t sock = win_ws.socket(2, 1, 6); /* AF_INET, SOCK_STREAM, IPPROTO_TCP */
    if (sock == M2RG_INVALID_SOCK) {
        *err = win_ws.WSAGetLastError();
        return M2RG_INVALID_SOCK;
    }
    unsigned char addr[16];
    memset(addr, 0, sizeof addr);
    addr[0] = 2; /* sin_family, little-endian host order */
    addr[2] = (unsigned char)(port >> 8);
    addr[3] = (unsigned char)port;
    memcpy(addr + 4, ip, 4);
    unsigned long nonblock = 1;
    if (win_ws.ioctlsocket(sock, (long)0x8004667e, &nonblock)) { /* FIONBIO */
        *err = win_ws.WSAGetLastError();
        plat_close(sock);
        return M2RG_INVALID_SOCK;
    }
    if (win_ws.connect(sock, addr, sizeof addr)) {
        int failure = win_ws.WSAGetLastError();
        if (failure != 10035) { /* WSAEWOULDBLOCK */
            *err = failure;
            plat_close(sock);
            return M2RG_INVALID_SOCK;
        }
        struct { unsigned count; uintptr_t fds[64]; } writable, excepted;
        memset(&writable, 0, sizeof writable);
        memset(&excepted, 0, sizeof excepted);
        writable.count = excepted.count = 1;
        writable.fds[0] = excepted.fds[0] = sock;
        struct { long sec, usec; } timeout = {M2RG_CONNECT_TIMEOUT_MS / 1000,
                                               (M2RG_CONNECT_TIMEOUT_MS % 1000) * 1000};
        int ready = win_ws.select(0, NULL, &writable, &excepted, &timeout);
        if (ready <= 0) {
            *err = ready ? win_ws.WSAGetLastError() : 10060; /* WSAETIMEDOUT */
            plat_close(sock);
            return M2RG_INVALID_SOCK;
        }
        int so_error = 0, len = sizeof so_error;
        if (win_ws.getsockopt(sock, 0xffff, 0x1007, (char *)&so_error, &len) || so_error) {
            *err = so_error ? so_error : win_ws.WSAGetLastError();
            plat_close(sock);
            return M2RG_INVALID_SOCK;
        }
    }
    nonblock = 0;
    unsigned long io_ms = M2RG_IO_TIMEOUT_MS;
    if (win_ws.ioctlsocket(sock, (long)0x8004667e, &nonblock) ||
        win_ws.setsockopt(sock, 0xffff, 0x1006, (const char *)&io_ms, sizeof io_ms) ||
        win_ws.setsockopt(sock, 0xffff, 0x1005, (const char *)&io_ms, sizeof io_ms)) {
        /* Without timeouts a later recv could block forever. */
        *err = win_ws.WSAGetLastError();
        plat_close(sock);
        return M2RG_INVALID_SOCK;
    }
    int nodelay = 1;
    win_ws.setsockopt(sock, 6, 1, (const char *)&nodelay, sizeof nodelay);
    *err = 0;
    return sock;
}
static int win_arm_timeout(uintptr_t sock, int option, uint64_t deadline_ms, int *err)
{
    uint64_t now = plat_now_ms();
    if (!now) return 1; /* no clock: keep the connect-time timeout */
    if (now >= deadline_ms) {
        *err = 10060; /* WSAETIMEDOUT */
        return 0;
    }
    unsigned long ms = (unsigned long)(deadline_ms - now);
    if (win_ws.setsockopt(sock, 0xffff, option, (const char *)&ms, sizeof ms)) {
        *err = win_ws.WSAGetLastError();
        return 0;
    }
    return 1;
}
static int plat_send_all(uintptr_t sock, const unsigned char *data, size_t len,
                         uint64_t deadline_ms, int *err)
{
    while (len) {
        if (!win_arm_timeout(sock, 0x1005, deadline_ms, err)) return 0;
        int sent = win_ws.send(sock, (const char *)data, (int)len, 0);
        if (sent <= 0) {
            *err = sent < 0 ? win_ws.WSAGetLastError() : 0;
            return 0;
        }
        data += sent;
        len -= (size_t)sent;
    }
    return 1;
}
static int plat_recv_exact(uintptr_t sock, unsigned char *data, size_t len,
                           uint64_t deadline_ms, int *err)
{
    while (len) {
        if (!win_arm_timeout(sock, 0x1006, deadline_ms, err)) return 0;
        int got = win_ws.recv(sock, (char *)data, (int)len, 0);
        if (got <= 0) {
            *err = got < 0 ? win_ws.WSAGetLastError() : 0; /* 0 = EOF */
            return 0;
        }
        data += got;
        len -= (size_t)got;
    }
    return 1;
}
#else
/* POSIX backend (Linux/macOS): same semantics via libc sockets. */
static int plat_getenv(const char *name, char *buf, size_t cap)
{
    const char *value = getenv(name);
    if (!value || !*value) return 0;
    if (strlen(value) >= cap) return -1;
    strcpy(buf, value);
    return 1;
}
static void plat_log(const char *line)
{
    fputs(line, stderr);
    fflush(stderr);
}
static uint64_t plat_now_ms(void)
{
    struct timespec ts;
    if (clock_gettime(CLOCK_MONOTONIC, &ts)) return 0;
    return (uint64_t)ts.tv_sec * 1000 + (uint64_t)ts.tv_nsec / 1000000;
}
static void plat_close(uintptr_t sock)
{
    if (sock != M2RG_INVALID_SOCK) close((int)sock);
}
static uintptr_t plat_connect(const unsigned char ip[4], uint32_t port, int *err)
{
    int sock = socket(AF_INET, SOCK_STREAM, IPPROTO_TCP);
    if (sock < 0) {
        *err = errno;
        return M2RG_INVALID_SOCK;
    }
    struct sockaddr_in addr;
    memset(&addr, 0, sizeof addr);
    addr.sin_family = AF_INET;
    addr.sin_port = htons((uint16_t)port);
    memcpy(&addr.sin_addr, ip, 4);
    int flags = fcntl(sock, F_GETFL, 0);
    if (flags < 0 || fcntl(sock, F_SETFL, flags | O_NONBLOCK) < 0) {
        *err = errno;
        close(sock);
        return M2RG_INVALID_SOCK;
    }
    int connecting = connect(sock, (struct sockaddr *)&addr, sizeof addr);
    if (connecting && errno != EINPROGRESS) {
        *err = errno;
        close(sock);
        return M2RG_INVALID_SOCK;
    }
    if (connecting) {
        /* poll, not select: no FD_SETSIZE limit on the descriptor. */
        struct pollfd waiter = {.fd = sock, .events = POLLOUT};
        int ready;
        do {
            ready = poll(&waiter, 1, M2RG_CONNECT_TIMEOUT_MS);
        } while (ready < 0 && errno == EINTR);
        if (ready <= 0) {
            *err = ready ? errno : ETIMEDOUT;
            close(sock);
            return M2RG_INVALID_SOCK;
        }
        int so_error = 0;
        socklen_t len = sizeof so_error;
        if (getsockopt(sock, SOL_SOCKET, SO_ERROR, &so_error, &len) || so_error) {
            *err = so_error ? so_error : errno;
            close(sock);
            return M2RG_INVALID_SOCK;
        }
    }
    struct timeval io = {M2RG_IO_TIMEOUT_MS / 1000, (M2RG_IO_TIMEOUT_MS % 1000) * 1000};
    if (fcntl(sock, F_SETFL, flags) < 0 ||
        setsockopt(sock, SOL_SOCKET, SO_RCVTIMEO, &io, sizeof io) ||
        setsockopt(sock, SOL_SOCKET, SO_SNDTIMEO, &io, sizeof io)) {
        /* Without timeouts a later recv could block forever. */
        *err = errno;
        close(sock);
        return M2RG_INVALID_SOCK;
    }
    int nodelay = 1;
    setsockopt(sock, IPPROTO_TCP, TCP_NODELAY, &nodelay, sizeof nodelay);
#ifdef SO_NOSIGPIPE
    setsockopt(sock, SOL_SOCKET, SO_NOSIGPIPE, &nodelay, sizeof nodelay);
#endif
    *err = 0;
    return (uintptr_t)sock;
}
static int posix_arm_timeout(uintptr_t sock, int option, uint64_t deadline_ms, int *err)
{
    uint64_t now = plat_now_ms();
    if (!now) return 1; /* no clock: keep the connect-time timeout */
    if (now >= deadline_ms) {
        *err = ETIMEDOUT;
        return 0;
    }
    uint64_t ms = deadline_ms - now;
    struct timeval io = {(time_t)(ms / 1000), (suseconds_t)(ms % 1000) * 1000};
    if (setsockopt((int)sock, SOL_SOCKET, option, &io, sizeof io)) {
        *err = errno;
        return 0;
    }
    return 1;
}
static int plat_send_all(uintptr_t sock, const unsigned char *data, size_t len,
                         uint64_t deadline_ms, int *err)
{
    while (len) {
        if (!posix_arm_timeout(sock, SO_SNDTIMEO, deadline_ms, err)) return 0;
#ifdef MSG_NOSIGNAL
        ssize_t sent = send((int)sock, data, len, MSG_NOSIGNAL);
#else
        ssize_t sent = send((int)sock, data, len, 0);
#endif
        if (sent < 0 && errno == EINTR) continue;
        if (sent <= 0) {
            *err = sent < 0 ? errno : 0;
            return 0;
        }
        data += sent;
        len -= (size_t)sent;
    }
    return 1;
}
static int plat_recv_exact(uintptr_t sock, unsigned char *data, size_t len,
                           uint64_t deadline_ms, int *err)
{
    while (len) {
        if (!posix_arm_timeout(sock, SO_RCVTIMEO, deadline_ms, err)) return 0;
        ssize_t got = recv((int)sock, data, len, 0);
        if (got < 0 && errno == EINTR) continue;
        if (got <= 0) {
            *err = got < 0 ? errno : 0; /* 0 = EOF */
            return 0;
        }
        data += got;
        len -= (size_t)got;
    }
    return 1;
}
#endif

static void tcp_log_failure(const char *stage, const char *host, uint32_t port, int err)
{
    struct LogBuf log = {{0}, 0};
    log_str(&log, "[m2rg-icd] tcp HELLO failed stage=");
    log_str(&log, stage);
    if (host) {
        log_str(&log, " host=");
        log_host_port(&log, host, port);
    }
    log_str(&log, " error=");
    log_i64(&log, err);
    log_str(&log, "; continuing without Mac connection");
    log_flush(&log);
}

/* Attempt the HELLO handshake for a fresh instance. Never fails the
   caller: on any problem the socket is closed, tcp_connected stays
   clear, and enumeration proceeds exactly as before. On success the
   socket stays open in the instance until vkDestroyInstance. */
static void m2rg_tcp_hello(struct Instance *instance)
{
    char host[64];
    int present = plat_getenv("M2RG_MAC_HOST", host, sizeof host);
    if (!present) return; /* unset/empty: no connection, no log */
    if (present < 0) {
        tcp_log_failure("env-host", NULL, 0, -1);
        return;
    }
    uint32_t port = M2RG_DEFAULT_PORT;
    char port_text[16];
    present = plat_getenv("M2RG_MAC_PORT", port_text, sizeof port_text);
    if (present < 0 || (present > 0 && !parse_port(port_text, &port))) {
        tcp_log_failure("env-port", NULL, 0, -1);
        return;
    }
    unsigned char ip[4];
    if (!parse_ipv4(host, ip)) {
        tcp_log_failure("env-host-ipv4", NULL, 0, -1);
        return;
    }
    int err = 0;
    uintptr_t sock = plat_connect(ip, port, &err);
    if (sock == M2RG_INVALID_SOCK) {
        tcp_log_failure("connect", host, port, err);
        return;
    }
    unsigned char caps[M2RG_CAPS_PAYLOAD];
    caps[0] = M2RG_PROTO_VERSION;
    put_be32(caps + 1, M2RG_OFFER_MAX_PAYLOAD);
    put_be64(caps + 5, M2RG_OFFER_FEATURES);
    unsigned char frame[M2RG_FRAME_HEADER + M2RG_CAPS_PAYLOAD];
    size_t frame_len = build_frame(frame, M2RG_TYPE_HELLO, 1, caps, sizeof caps);
    uint64_t deadline = plat_now_ms() + M2RG_IO_TIMEOUT_MS;
    if (!plat_send_all(sock, frame, frame_len, deadline, &err)) {
        tcp_log_failure("send-hello", host, port, err);
        plat_close(sock);
        return;
    }
    unsigned char header[M2RG_FRAME_HEADER];
    if (!plat_recv_exact(sock, header, sizeof header, deadline, &err)) {
        tcp_log_failure("recv-ack", host, port, err);
        plat_close(sock);
        return;
    }
    uint32_t payload_len = get_be32(header + 14);
    if (memcmp(header, "M2RG", 4) || header[4] != M2RG_PROTO_VERSION ||
        get_be64(header + 6) != 1 || payload_len > M2RG_MAX_ACK_PAYLOAD) {
        tcp_log_failure("validate-ack", host, port, -1);
        plat_close(sock);
        return;
    }
    unsigned char payload[M2RG_MAX_ACK_PAYLOAD];
    if (payload_len && !plat_recv_exact(sock, payload, payload_len, deadline, &err)) {
        tcp_log_failure("recv-ack-payload", host, port, err);
        plat_close(sock);
        return;
    }
    uint32_t crc = m2rg_crc32(0, header, 18);
    crc = m2rg_crc32(crc, payload, payload_len);
    if (crc != get_be32(header + 18)) {
        tcp_log_failure("validate-ack-crc", host, port, -1);
        plat_close(sock);
        return;
    }
    if (header[5] == M2RG_TYPE_ERROR) {
        struct LogBuf log = {{0}, 0};
        log_str(&log, "[m2rg-icd] tcp HELLO rejected host=");
        log_host_port(&log, host, port);
        log_str(&log, " server-error=\"");
        log_sanitized(&log, payload, payload_len);
        log_str(&log, "\"; continuing without Mac connection");
        log_flush(&log);
        plat_close(sock);
        return;
    }
    if (header[5] != M2RG_TYPE_HELLO_ACK || payload_len != M2RG_CAPS_PAYLOAD ||
        payload[0] != M2RG_PROTO_VERSION || get_be32(payload + 1) < 256 ||
        get_be32(payload + 1) > M2RG_OFFER_MAX_PAYLOAD ||
        !(get_be64(payload + 5) & 1u) || /* TRIANGLE is mandatory */
        (get_be64(payload + 5) & ~(uint64_t)M2RG_OFFER_FEATURES)) {
        tcp_log_failure("validate-ack-caps", host, port, -1);
        plat_close(sock);
        return;
    }
    instance->sock = sock;
    instance->negotiated_max_payload = get_be32(payload + 1);
    instance->negotiated_features = get_be64(payload + 5);
    instance->sequence = 1;
    instance->tcp_connected = 1;
    struct LogBuf log = {{0}, 0};
    log_str(&log, "[m2rg-icd] HELLO_ACK host=");
    log_host_port(&log, host, port);
    log_str(&log, " version=");
    log_u64(&log, payload[0]);
    log_str(&log, " max_payload=");
    log_u64(&log, instance->negotiated_max_payload);
    log_str(&log, " features=");
    log_hex64(&log, instance->negotiated_features);
    log_flush(&log);
}

static void m2rg_tcp_close(struct Instance *instance)
{
    if (!instance || !instance->tcp_connected) return;
    unsigned char frame[M2RG_FRAME_HEADER];
    size_t frame_len = build_frame(frame, M2RG_TYPE_SHUTDOWN, ++instance->sequence, NULL, 0);
    int err = 0;
    plat_send_all(instance->sock, frame, frame_len,
                  plat_now_ms() + 500, &err); /* best effort, short deadline */
    plat_close(instance->sock);
    instance->sock = M2RG_INVALID_SOCK;
    instance->tcp_connected = 0;
}

/* Measured declaration tables (extensions, feature/property structs,
   format properties) generated from the M2/MoltenVK vulkaninfo
   profile by tools/gen_icd_caps.py. Declare exactly what was
   measured; the only measured device extensions not declared are
   the two Metal-handle extensions (docs/icd-extensions.md). */
#include "icd_caps_tables.h"

EXPORT VkResult CALL vk_icdNegotiateLoaderICDInterfaceVersion(uint32_t *version)
{
    if (!version || *version < 2) return VK_ERROR_INCOMPATIBLE_DRIVER;
    /* Interface 4: vk_icdGetPhysicalDeviceProcAddr. Interface 5 lets the
       loader accept API 1.4 ICDs without the version warning. */
    if (*version > 5) *version = 5;
    return VK_SUCCESS;
}

EXPORT VkResult CALL vkEnumerateInstanceVersion(uint32_t *version)
{
    *version = API_VERSION;
    return VK_SUCCESS;
}

/* Instance extensions. DXVK 3.2.1 enables every known instance
   extension the loader reports (surface, get_surface_capabilities2,
   surface_maintenance1 KHR/EXT, swapchain_colorspace, debug_utils)
   plus the platform win32_surface unconditionally; VKD3D-Proton
   additionally queries the external_*_capabilities and
   get_physical_device_properties2 families. Declare the full set
   those clients look for so vkCreateInstance is never the wall.
   (2026-12-20 Assetto Corsa log: only win32_surface was enabled,
   i.e. the loader had not picked up this ICD at all in the
   launcher-spawned process; see tools/launch_dxvk_game.bat.) */
static const VkExtensionProperties instance_ext[] = {
    {"VK_KHR_surface", 25}, {"VK_KHR_win32_surface", 6},
    {"VK_KHR_get_surface_capabilities2", 1}, {"VK_EXT_debug_utils", 2},
    {"VK_KHR_get_physical_device_properties2", 2},
    {"VK_KHR_external_memory_capabilities", 1},
    {"VK_KHR_external_semaphore_capabilities", 1},
    {"VK_KHR_external_fence_capabilities", 1},
    {"VK_KHR_surface_maintenance1", 1},
    {"VK_EXT_surface_maintenance1", 1},
    {"VK_EXT_swapchain_colorspace", 5},
    {"VK_KHR_device_group_creation", 1}
};
static VkResult enumerate(uint32_t *count, void *out, const void *src, unsigned n, size_t stride)
{
    if (!out || *count > n) *count = n;
    if (out) memcpy(out, src, *count * stride);
    return *count < n ? VK_INCOMPLETE : VK_SUCCESS;
}

EXPORT VkResult CALL vkEnumerateInstanceExtensionProperties(const char *layer, uint32_t *count,
    VkExtensionProperties *out)
{
    if (layer) return VK_ERROR_LAYER_NOT_PRESENT;
    return enumerate(count, out, instance_ext, LENGTH(instance_ext), sizeof *out);
}

EXPORT VkResult CALL vkEnumerateInstanceLayerProperties(uint32_t *count, VkLayerProperties *out)
{
    (void)out;
    *count = 0;
    return VK_SUCCESS;
}

EXPORT VkResult CALL vkCreateInstance(const VkInstanceCreateInfo *info,
    const VkAllocationCallbacks *allocator, VkInstance *out)
{
    *out = NULL;
    if (!info) return VK_ERROR_INITIALIZATION_FAILED;
    /* Layer selection belongs to the loader. */
    (void)allocator;
    if (info->enabledExtensionCount && !info->ppEnabledExtensionNames) return VK_ERROR_EXTENSION_NOT_PRESENT;
    /* Leniency: unknown instance extensions are accepted and ignored
       rather than failing instance creation. This is a virtual ICD;
       a client enabling an extension we do not model (debug report,
       platform extras) must not die at vkCreateInstance before any
       device work can be observed. Entry points for unmodelled
       extensions resolve to NULL via vkGetInstanceProcAddr, which
       well-behaved clients already handle. */
    (void)instance_ext;
    *out = calloc(1, sizeof **out);
    if (!*out) return VK_ERROR_OUT_OF_HOST_MEMORY;
    (*out)->dispatch = (*out)->physical.dispatch = ICD_LOADER_MAGIC;
    (*out)->sock = M2RG_INVALID_SOCK;
    /* Best effort only: a missing/unreachable Mac must not break
       instance creation or physical-device enumeration. */
    m2rg_tcp_hello(*out);
    return VK_SUCCESS;
}

EXPORT void CALL vkDestroyInstance(VkInstance instance, const VkAllocationCallbacks *allocator)
{
    (void)allocator;
    m2rg_tcp_close(instance);
    free(instance);
}

EXPORT VkResult CALL vkEnumeratePhysicalDevices(VkInstance instance, uint32_t *count,
    VkPhysicalDevice *out)
{
    if (!instance) return VK_ERROR_INITIALIZATION_FAILED;
    if (out && !*count) return VK_INCOMPLETE;
    if (out) *out = &instance->physical;
    *count = 1;
    return VK_SUCCESS;
}

/* Measured M2/MoltenVK values transcribed from the vulkaninfo profile
   (VP_VULKANINFO_Apple_M2_0_2_2210.json); deviceName keeps the stub
   suffix so the virtual device is distinguishable in enumeration. */
_Static_assert(sizeof(VkPhysicalDeviceLimits) == 504, "limits ABI");
_Static_assert(offsetof(VkPhysicalDeviceLimits, maxBoundDescriptorSets) == 64, "limits ABI");
_Static_assert(offsetof(VkPhysicalDeviceLimits, maxFramebufferWidth) == 364, "limits ABI");
_Static_assert(offsetof(VkPhysicalDeviceLimits, nonCoherentAtomSize) == 496, "limits ABI");
static const VkPhysicalDeviceLimits measured_limits = {
    .maxImageDimension1D = 16384,
    .maxImageDimension2D = 16384,
    .maxImageDimension3D = 2048,
    .maxImageDimensionCube = 16384,
    .maxImageArrayLayers = 2048,
    .maxTexelBufferElements = 67108864,
    .maxUniformBufferRange = 4294967295,
    .maxStorageBufferRange = 4294967295,
    .maxPushConstantsSize = 4096,
    .maxMemoryAllocationCount = 1073741824,
    .maxSamplerAllocationCount = 1024,
    .bufferImageGranularity = 16,
    .sparseAddressSpaceSize = 0,
    .maxBoundDescriptorSets = 8,
    .maxPerStageDescriptorSamplers = 16,
    .maxPerStageDescriptorUniformBuffers = 31,
    .maxPerStageDescriptorStorageBuffers = 31,
    .maxPerStageDescriptorSampledImages = 256,
    .maxPerStageDescriptorStorageImages = 256,
    .maxPerStageDescriptorInputAttachments = 256,
    .maxPerStageResources = 287,
    .maxDescriptorSetSamplers = 80,
    .maxDescriptorSetUniformBuffers = 155,
    .maxDescriptorSetUniformBuffersDynamic = 155,
    .maxDescriptorSetStorageBuffers = 155,
    .maxDescriptorSetStorageBuffersDynamic = 155,
    .maxDescriptorSetSampledImages = 1280,
    .maxDescriptorSetStorageImages = 1280,
    .maxDescriptorSetInputAttachments = 1280,
    .maxVertexInputAttributes = 31,
    .maxVertexInputBindings = 31,
    .maxVertexInputAttributeOffset = 1073741823,
    .maxVertexInputBindingStride = 1073741824,
    .maxVertexOutputComponents = 124,
    .maxTessellationGenerationLevel = 64,
    .maxTessellationPatchSize = 32,
    .maxTessellationControlPerVertexInputComponents = 124,
    .maxTessellationControlPerVertexOutputComponents = 124,
    .maxTessellationControlPerPatchOutputComponents = 120,
    .maxTessellationControlTotalOutputComponents = 4088,
    .maxTessellationEvaluationInputComponents = 124,
    .maxTessellationEvaluationOutputComponents = 124,
    .maxGeometryShaderInvocations = 0,
    .maxGeometryInputComponents = 0,
    .maxGeometryOutputComponents = 0,
    .maxGeometryOutputVertices = 0,
    .maxGeometryTotalOutputComponents = 0,
    .maxFragmentInputComponents = 124,
    .maxFragmentOutputAttachments = 8,
    .maxFragmentDualSrcAttachments = 1,
    .maxFragmentCombinedOutputResources = 287,
    .maxComputeSharedMemorySize = 32768,
    .maxComputeWorkGroupCount = {1073741824, 1073741824, 1073741824},
    .maxComputeWorkGroupInvocations = 1024,
    .maxComputeWorkGroupSize = {1024, 1024, 1024},
    .subPixelPrecisionBits = 8,
    .subTexelPrecisionBits = 8,
    .mipmapPrecisionBits = 8,
    .maxDrawIndexedIndexValue = 4294967295,
    .maxDrawIndirectCount = 1073741824,
    .maxSamplerLodBias = 15.999f,
    .maxSamplerAnisotropy = 16.0f,
    .maxViewports = 16,
    .maxViewportDimensions = {16384, 16384},
    .viewportBoundsRange = {-32768.0f, 32767.0f},
    .viewportSubPixelBits = 0,
    .minMemoryMapAlignment = 64,
    .minTexelBufferOffsetAlignment = 16,
    .minUniformBufferOffsetAlignment = 16,
    .minStorageBufferOffsetAlignment = 16,
    .minTexelOffset = -8,
    .maxTexelOffset = 7,
    .minTexelGatherOffset = -8,
    .maxTexelGatherOffset = 7,
    .minInterpolationOffset = -0.5f,
    .maxInterpolationOffset = 0.5f,
    .subPixelInterpolationOffsetBits = 4,
    .maxFramebufferWidth = 16384,
    .maxFramebufferHeight = 16384,
    .maxFramebufferLayers = 2048,
    .framebufferColorSampleCounts = 7,
    .framebufferDepthSampleCounts = 7,
    .framebufferStencilSampleCounts = 7,
    .framebufferNoAttachmentsSampleCounts = 7,
    .maxColorAttachments = 8,
    .sampledImageColorSampleCounts = 7,
    .sampledImageIntegerSampleCounts = 7,
    .sampledImageDepthSampleCounts = 7,
    .sampledImageStencilSampleCounts = 7,
    .storageImageSampleCounts = 1,
    .maxSampleMaskWords = 1,
    .timestampComputeAndGraphics = 1,
    .timestampPeriod = 1.0f,
    .maxClipDistances = 8,
    .maxCullDistances = 0,
    .maxCombinedClipAndCullDistances = 8,
    .discreteQueuePriorities = 2,
    .pointSizeRange = {1.0f, 511.0f},
    .lineWidthRange = {1.0f, 1.0f},
    .pointSizeGranularity = 0.125f,
    .lineWidthGranularity = 0.0f,
    .strictLines = 0,
    .standardSampleLocations = 1,
    .optimalBufferCopyOffsetAlignment = 16,
    .optimalBufferCopyRowPitchAlignment = 1,
    .nonCoherentAtomSize = 16,
};

EXPORT void CALL vkGetPhysicalDeviceProperties(VkPhysicalDevice physical,
    VkPhysicalDeviceProperties *out)
{
    (void)physical;
    memset(out, 0, sizeof *out);
    out->apiVersion = API_VERSION;
    out->driverVersion = 10402;
    out->vendorID = 4203;
    out->deviceID = 453116424;
    out->deviceType = 1; /* VK_PHYSICAL_DEVICE_TYPE_INTEGRATED_GPU */
    strcpy(out->deviceName, "Apple M2 (M2RG stub)");
    memcpy(out->pipelineCacheUUID, (const uint8_t[16]){0, 0, 40, 162, 27, 2, 2, 8, 0, 0, 0, 1, 0, 0, 0, 0}, 16);
    out->limits = measured_limits;
}

EXPORT void CALL vkGetPhysicalDeviceFeatures(VkPhysicalDevice physical, VkPhysicalDeviceFeatures *out)
{
    (void)physical;
    memcpy(out, core_feature_bits, sizeof core_feature_bits);
}

typedef struct Chain { uint32_t sType; struct Chain *pNext; } Chain;

/* Share exactly the same bit vectors between query and device
   validation, so a feature can never be answered one way and
   validated another. Unknown sTypes are left untouched on query and
   ignored on device creation. */
static const void *feature_bits(uint32_t type, unsigned *count)
{
    if (type == VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_FEATURES_2) {
        *count = 55;
        return core_feature_bits;
    }
    for (unsigned i = 0; i < LENGTH(feature_tables); i++)
        if (feature_tables[i].sType == type) {
            *count = feature_tables[i].count;
            return feature_tables[i].bits;
        }
    *count = 0;
    return NULL;
}

EXPORT void CALL vkGetPhysicalDeviceFeatures2(VkPhysicalDevice physical,
    VkPhysicalDeviceFeatures2 *out)
{
    vkGetPhysicalDeviceFeatures(physical, &out->features);
    for (Chain *node = out->pNext; node; node = node->pNext) {
        unsigned n;
        const void *bits = feature_bits(node->sType, &n);
        if (bits) memcpy((unsigned char *)node + 16, bits, n * 4);
    }
}

EXPORT void CALL vkGetPhysicalDeviceQueueFamilyProperties(VkPhysicalDevice physical, uint32_t *count,
    VkQueueFamilyProperties *out)
{
    (void)physical;
    if (!out || *count > FAMILY_COUNT) *count = FAMILY_COUNT;
    if (out)
        for (uint32_t i = 0; i < *count; ++i)
            /* Measured: 4 families, graphics|compute|transfer,
               queueCount 1, timestampValidBits 64, transfer
               granularity {1,1,1}. No sparse-binding bit, matching
               the sparse features staying disabled. */
            out[i] = (VkQueueFamilyProperties){7, 1, 64, {1, 1, 1}};
}

EXPORT void CALL vkGetPhysicalDeviceQueueFamilyProperties2(VkPhysicalDevice physical, uint32_t *count,
    VkQueueFamilyProperties2 *out)
{
    VkQueueFamilyProperties families[FAMILY_COUNT];
    vkGetPhysicalDeviceQueueFamilyProperties(physical, count, out ? families : NULL);
    if (out)
        for (uint32_t i = 0; i < *count; ++i) {
            out[i].queueFamilyProperties = families[i];
            /* Queue-family ownership transfer: measured
               optimalImageTransferToQueueFamilies = 0. */
            for (Chain *node = out[i].pNext; node; node = node->pNext)
                if (node->sType == 1000584002)
                    memset((unsigned char *)node + 16, 0, 24 - 16);
        }
}

EXPORT VkResult CALL vkEnumerateDeviceLayerProperties(VkPhysicalDevice physical, uint32_t *count,
    VkLayerProperties *out)
{
    (void)physical;
    return vkEnumerateInstanceLayerProperties(count, out);
}

static void put_u32(unsigned char *base, size_t offset, uint32_t value)
{
    memcpy(base + offset, &value, 4);
}
static void put_u64(unsigned char *base, size_t offset, uint64_t value)
{
    memcpy(base + offset, &value, 8);
}
/* Zero a known-size pNext node past its header so no field is left as
   caller garbage. */
static unsigned char *zero_node(Chain *node, size_t size)
{
    unsigned char *p = (unsigned char *)node;
    memset(p + 16, 0, size - 16);
    return p;
}

/* Fill one copy-layout list (Vulkan 1.4 / host-image-copy
   properties): the caller sets count to its array capacity, the
   driver reports the real count and fills what fits. */
static void fill_layouts(unsigned char *node, size_t count_off, size_t ptr_off,
    const uint32_t *layouts, uint32_t count)
{
    uint32_t capacity;
    void *dst;
    memcpy(&capacity, node + count_off, 4);
    memcpy(&dst, node + ptr_off, sizeof dst);
    if (dst && capacity) {
        uint32_t n = capacity < count ? capacity : count;
        memcpy(dst, layouts, n * 4);
    }
    put_u32(node, count_off, count);
}

EXPORT void CALL vkGetPhysicalDeviceProperties2(VkPhysicalDevice physical,
    VkPhysicalDeviceProperties2 *out)
{
    vkGetPhysicalDeviceProperties(physical, &out->properties);
    for (Chain *node = out->pNext; node; node = node->pNext) {
        unsigned char *p = (unsigned char *)node;
        for (unsigned i = 0; i < LENGTH(property_tables); i++) {
            if (property_tables[i].sType != node->sType) continue;
            /* Template covers every plain field; pointer fields are
               zero in the template and filled below where measured. */
            memcpy(p + 16, property_tables[i].bytes,
                   property_tables[i].size - 16);
            break;
        }
        switch (node->sType) {
        case 56: /* VkPhysicalDeviceVulkan14Properties */
            fill_layouts(p, 92, 96, copy_src_layouts,
                         LENGTH(copy_src_layouts));
            fill_layouts(p, 104, 112, copy_dst_layouts,
                         LENGTH(copy_dst_layouts));
            break;
        case 1000270001: /* VkPhysicalDeviceHostImageCopyPropertiesEXT */
            fill_layouts(p, 16, 24, copy_src_layouts,
                         LENGTH(copy_src_layouts));
            fill_layouts(p, 32, 40, copy_dst_layouts,
                         LENGTH(copy_dst_layouts));
            break;
        case 1000562002: { /* VkPhysicalDeviceLayeredApiPropertiesListKHR */
            uint32_t capacity;
            unsigned char *dst;
            memcpy(&capacity, p + 16, 4);
            memcpy(&dst, p + 24, sizeof dst);
            if (dst && capacity) {
                /* VkPhysicalDeviceLayeredApiPropertiesKHR: vendorID,
                   deviceID, layeredAPI, deviceName[256]. */
                memset(dst, 0, 268);
                put_u32(dst, 0, LAYERED_API_VENDOR_ID);
                put_u32(dst, 4, LAYERED_API_DEVICE_ID);
                put_u32(dst, 8, LAYERED_API_KIND);
                strcpy((char *)dst + 12, LAYERED_API_DEVICE_NAME);
            }
            put_u32(p, 16, 1);
            break;
        }
        default:
            break;
        }
    }
}

/* The manifest has no per-format measurements beyond the profile;
   memory types below are still a virtual placeholder. */
EXPORT void CALL vkGetPhysicalDeviceMemoryProperties(VkPhysicalDevice physical,
    VkPhysicalDeviceMemoryProperties *out)
{
    (void)physical;
    /* Memory types are a virtual placeholder (unmeasured): one
       device-local heap whose size matches the measured
       maxMemoryAllocationSize / maxBufferSize (9534832640), so the
       declarations agree. Types: 0 = local|visible|coherent,
       1 = same + cached (readback), 2 = local only. Memory
       requirements advertise all three. */
    memset(out, 0, sizeof *out);
    out->memoryHeapCount = 1;
    out->memoryHeaps[0] = (VkMemoryHeap){9534832640ull, 1};
    out->memoryTypeCount = 3;
    out->memoryTypes[0].propertyFlags = 7;
    out->memoryTypes[1].propertyFlags = 15;
    out->memoryTypes[2].propertyFlags = 1;
}

EXPORT void CALL vkGetPhysicalDeviceMemoryProperties2(VkPhysicalDevice physical,
    VkPhysicalDeviceMemoryProperties2 *out)
{
    vkGetPhysicalDeviceMemoryProperties(physical, &out->memoryProperties);
    for (Chain *node = out->pNext; node; node = node->pNext) {
        /* Memory budget: the whole heap, nothing allocated yet. */
        if (node->sType != 1000237000) continue;
        unsigned char *p = zero_node(node, 272);
        put_u64(p, 16, 9534832640ull);                 /* heapBudget[0] */
        put_u64(p, 16 + 16 * 8, 0);                    /* heapUsage[0] */
    }
}

/* Format feature bits (VkFormatFeatureFlagBits). */
enum {
    FF_SAMPLED = 0x1, FF_STORAGE = 0x2, FF_STORAGE_ATOMIC = 0x4,
    FF_UNIFORM_TEXEL = 0x8, FF_STORAGE_TEXEL = 0x10,
    FF_STORAGE_TEXEL_ATOMIC = 0x20, FF_VERTEX = 0x40,
    FF_COLOR = 0x80, FF_BLEND = 0x100, FF_DEPTH_STENCIL = 0x200,
    FF_BLIT_SRC = 0x400, FF_BLIT_DST = 0x800, FF_FILTER_LINEAR = 0x1000,
    FF_TRANSFER_SRC = 0x4000, FF_TRANSFER_DST = 0x8000
};

EXPORT void CALL vkGetPhysicalDeviceFormatProperties(VkPhysicalDevice physical, VkFormat format,
    VkFormatProperties *out)
{
    (void)physical;
    /* Measured per-format properties from the profile (201 formats,
       including ETC2/ASTC/PVRTC/4444). Formats the profile does not
       list report no features. */
    *out = (VkFormatProperties){0};
    for (unsigned i = 0; i < LENGTH(format_tables); i++)
        if (format_tables[i].format == (uint32_t)format) {
            out->linearTilingFeatures = format_tables[i].linear;
            out->optimalTilingFeatures = format_tables[i].optimal;
            out->bufferFeatures = format_tables[i].buffer;
            return;
        }
}

EXPORT void CALL vkGetPhysicalDeviceFormatProperties2(VkPhysicalDevice physical, VkFormat format,
    VkFormatProperties2 *out)
{
    vkGetPhysicalDeviceFormatProperties(physical, format, &out->formatProperties);
    /* DXVK reads the 64-bit flags from this node, even for core formats. */
    for (Chain *node = out->pNext; node; node = node->pNext) {
        if (node->sType != 1000360000) continue; /* VK_STRUCTURE_TYPE_FORMAT_PROPERTIES_3 */
        VkFormatProperties3 *flags = (void *)node;
        flags->linearTilingFeatures = out->formatProperties.linearTilingFeatures;
        flags->optimalTilingFeatures = out->formatProperties.optimalTilingFeatures;
        flags->bufferFeatures = out->formatProperties.bufferFeatures;
    }
}

EXPORT VkResult CALL vkGetPhysicalDeviceImageFormatProperties(VkPhysicalDevice physical,
    VkFormat format, VkImageType type, VkImageTiling tiling, VkImageUsageFlags usage,
    VkImageCreateFlags flags, VkImageFormatProperties *out)
{
    (void)physical;
    VkFormatProperties props;
    vkGetPhysicalDeviceFormatProperties(physical, format, &props);
    unsigned bits = tiling ? props.linearTilingFeatures : props.optimalTilingFeatures;
    memset(out, 0, sizeof *out);
    /* Every usage bit must be backed by the matching format feature,
       so DXVK's format-support probing fails honestly instead of at
       image creation time. */
    if (!bits || type > 2 || tiling > 1 ||
        ((usage & 0x1) && !(bits & FF_TRANSFER_SRC)) ||
        ((usage & 0x2) && !(bits & FF_TRANSFER_DST)) ||
        ((usage & 0x4) && !(bits & FF_SAMPLED)) ||
        ((usage & 0x8) && !(bits & FF_STORAGE)) ||
        ((usage & 0x10) && !(bits & FF_COLOR)) ||
        ((usage & 0x20) && !(bits & FF_DEPTH_STENCIL)) ||
        ((usage & 0x80) && !(bits & (FF_COLOR | FF_DEPTH_STENCIL))))
        return VK_ERROR_FORMAT_NOT_SUPPORTED;
    if (type == 0)
        out->maxExtent = (VkExtent3D){16384, 1, 1};
    else if (type == 1)
        out->maxExtent = (VkExtent3D){16384, 16384, 1};
    else
        out->maxExtent = (VkExtent3D){2048, 2048, 2048};
    out->maxMipLevels = type == 2 ? 12 : 15;
    out->maxArrayLayers = type == 2 ? 1 : 2048;
    if (flags & 0x1) /* cube compatible: layers come in sixes */
        out->maxArrayLayers = 2046;
    /* MSAA up to 4x (measured) for optimal-tiling 2D color/depth
       formats; compressed and linear images are single-sample. */
    out->sampleCounts = type == 1 && !tiling &&
        (bits & (FF_COLOR | FF_DEPTH_STENCIL)) ? 7 : 1;
    out->maxResourceSize = 9534832640ull;  /* measured maxBufferSize */
    return VK_SUCCESS;
}

EXPORT VkResult CALL vkGetPhysicalDeviceImageFormatProperties2(VkPhysicalDevice physical,
    const VkPhysicalDeviceImageFormatInfo2 *info, VkImageFormatProperties2 *out)
{
    VkResult result = vkGetPhysicalDeviceImageFormatProperties(physical, info->format,
        info->type, info->tiling, info->usage, info->flags, &out->imageFormatProperties);
    for (Chain *node = out->pNext; node; node = node->pNext) {
        /* External-memory and YCbCr conversion support are not
           declared; answer with zeros rather than caller garbage. */
        if (node->sType == 1000071001) zero_node(node, 32);
        else if (node->sType == 1000156005) zero_node(node, 24);
    }
    return result;
}

EXPORT void CALL vkGetPhysicalDeviceSparseImageFormatProperties(VkPhysicalDevice physical,
    VkFormat format, VkImageType type, VkSampleCountFlags samples, VkImageUsageFlags usage,
    VkImageTiling tiling, uint32_t *count, VkSparseImageFormatProperties *out)
{
    /* No sparse residency declared; loader requires this entrypoint. */
    (void)physical; (void)format; (void)type; (void)samples;
    (void)usage; (void)tiling; (void)out;
    if (count) *count = 0;
}

EXPORT void CALL vkGetPhysicalDeviceSparseImageFormatProperties2(VkPhysicalDevice physical,
    const VkPhysicalDeviceSparseImageFormatInfo2 *info, uint32_t *count,
    VkSparseImageFormatProperties2 *out)
{
    (void)physical; (void)info; (void)out;
    if (count) *count = 0;
}

EXPORT VkResult CALL vkEnumerateDeviceExtensionProperties(VkPhysicalDevice physical, const char *layer,
    uint32_t *count, VkExtensionProperties *out)
{
    (void)physical;
    if (layer) return VK_ERROR_LAYER_NOT_PRESENT;
    return enumerate(count, out, extensions, EXT_COUNT, sizeof *out);
}

static int supported(const VkPhysicalDeviceFeatures *requested)
{
    if (!requested) return 1;
    VkBool32 want[55], available[55];
    memcpy(want, requested, sizeof want);
    memcpy(available, core_feature_bits, sizeof available);
    for (unsigned i = 0; i < 55; ++i)
        if (want[i] && !available[i]) return 0;
    return 1;
}

EXPORT VkResult CALL vkCreateDevice(VkPhysicalDevice physical, const VkDeviceCreateInfo *info,
    const VkAllocationCallbacks *allocator, VkDevice *out)
{
    *out = NULL;
    if (!physical || !info) return VK_ERROR_INITIALIZATION_FAILED;
    if (info->enabledLayerCount) return VK_ERROR_LAYER_NOT_PRESENT;
    if (info->enabledExtensionCount && !info->ppEnabledExtensionNames) return VK_ERROR_EXTENSION_NOT_PRESENT;
    for (uint32_t i = 0; i < info->enabledExtensionCount; ++i) {
        size_t j = 0;
        while (j < EXT_COUNT && strcmp(info->ppEnabledExtensionNames[i], extensions[j].extensionName))
            ++j;
        if (j == EXT_COUNT) return VK_ERROR_EXTENSION_NOT_PRESENT;
    }
    if (!supported(info->pEnabledFeatures)) return VK_ERROR_FEATURE_NOT_PRESENT;
    (void)allocator;
    for (const Chain *node = info->pNext; node; node = node->pNext) {
        unsigned n;
        const void *bits = feature_bits(node->sType, &n);
        if (!bits) continue;
        uint32_t want[55], have[55];
        memcpy(want, (const unsigned char *)node + 16, n * 4);
        memcpy(have, bits, n * 4);
        for (unsigned i = 0; i < n; i++)
            if (want[i] && !have[i]) return VK_ERROR_FEATURE_NOT_PRESENT;
    }
    if (!info->queueCreateInfoCount || info->queueCreateInfoCount > FAMILY_COUNT ||
        !info->pQueueCreateInfos) return VK_ERROR_INITIALIZATION_FAILED;
    VkBool32 enabled[FAMILY_COUNT] = {0};
    for (uint32_t i = 0; i < info->queueCreateInfoCount; ++i) {
        const VkDeviceQueueCreateInfo *q = &info->pQueueCreateInfos[i];
        if (q->queueFamilyIndex >= FAMILY_COUNT || enabled[q->queueFamilyIndex] ||
            !q->queueCount || q->queueCount > 1 || q->flags) return VK_ERROR_INITIALIZATION_FAILED;
        enabled[q->queueFamilyIndex] = q->queueCount;
    }
    *out = malloc(sizeof **out);
    if (!*out) return VK_ERROR_OUT_OF_HOST_MEMORY;
    (*out)->dispatch = ICD_LOADER_MAGIC;
    (*out)->instance = (VkInstance)((unsigned char *)physical - offsetof(struct Instance, physical));
    memcpy((*out)->enabled, enabled, sizeof enabled);
    for (unsigned i = 0; i < FAMILY_COUNT; ++i)
        for (unsigned j = 0; j < enabled[i]; j++)
            (*out)->queues[i][j] = (struct Queue){ICD_LOADER_MAGIC, *out};
    return VK_SUCCESS;
}

EXPORT void CALL vkGetDeviceQueue(VkDevice device, uint32_t family, uint32_t index, VkQueue *out)
{
    *out = device && family < FAMILY_COUNT && index < device->enabled[family]
        ? &device->queues[family][index] : NULL;
}

EXPORT void CALL vkGetDeviceQueue2(VkDevice device, const VkDeviceQueueInfo2 *info, VkQueue *out)
{
    if (!info || info->flags) {
        *out = NULL;
        return;
    }
    vkGetDeviceQueue(device, info->queueFamilyIndex, info->queueIndex, out);
}

/* All submissions complete synchronously. */
EXPORT VkResult CALL vkDeviceWaitIdle(VkDevice device)
{
    return device ? VK_SUCCESS : VK_ERROR_INITIALIZATION_FAILED;
}

EXPORT VkResult CALL vkQueueWaitIdle(VkQueue queue)
{
    return queue ? VK_SUCCESS : VK_ERROR_INITIALIZATION_FAILED;
}

static void release_device(VkDevice device);
EXPORT void CALL vkDestroyDevice(VkDevice device, const VkAllocationCallbacks *allocator)
{
    (void)allocator;
    if (device) release_device(device);
    free(device);
}

#define ABI(T, bytes, field, off) \
    _Static_assert(sizeof(T) == bytes && offsetof(T, field) == off, #T " ABI")
_Static_assert(offsetof(Vulkan12PropertiesPrefix, maxUpdateAfterBindDescriptorsInAllPools) == 604,
               "Vulkan 1.2 descriptor limit");
_Static_assert(offsetof(Vulkan12PropertiesPrefix, maxPerStageDescriptorUpdateAfterBindSampledImages) == 648,
               "Vulkan 1.2 sampled image limit");
ABI(VkFormatProperties3, 40, bufferFeatures, 32);
ABI(VkRenderingAttachmentInfo, 72, clearValue, 52);
ABI(VkFenceCreateInfo, 24, flags, 16);
ABI(VkSemaphoreCreateInfo, 24, flags, 16);
ABI(VkInstanceCreateInfo, 64, ppEnabledExtensionNames, 56);
ABI(VkDeviceCreateInfo, 72, pEnabledFeatures, 64);
ABI(VkDeviceQueueCreateInfo, 40, pQueuePriorities, 32);
ABI(VkMemoryAllocateInfo, 32, allocationSize, 16);
ABI(VkBindMemoryStatus, 24, pResult, 16);
ABI(VkDeviceBufferMemoryRequirements, 24, pCreateInfo, 16);
ABI(VkDeviceImageMemoryRequirements, 32, planeAspect, 24);
ABI(VkMappedMemoryRange, 40, offset, 24);
ABI(VkBufferCreateInfo, 56, size, 24);
ABI(VkImageCreateInfo, 88, extent, 28);
ABI(VkBufferViewCreateInfo, 56, buffer, 24);
ABI(VkImageViewCreateInfo, 80, image, 24);
ABI(VkMemoryRequirements, 24, memoryTypeBits, 16);
ABI(BindInfo, 40, memoryOffset, 32);
ABI(VkDescriptorPoolCreateInfo, 40, maxSets, 20);
ABI(VkDescriptorSetAllocateInfo, 40, pSetLayouts, 32);
ABI(VkWriteDescriptorSet, 64, pImageInfo, 40);
ABI(VkCopyDescriptorSet, 56, dstSet, 32);
ABI(VkShaderModuleCreateInfo, 40, pCode, 32);
ABI(VkCommandBufferAllocateInfo, 32, commandBufferCount, 28);
ABI(VkSemaphoreTypeCreateInfo, 32, initialValue, 24);
ABI(VkSemaphoreWaitInfo, 40, pValues, 32);
ABI(VkSemaphoreSignalInfo, 32, value, 24);
ABI(VkAcquireNextImageInfoKHR, 56, deviceMask, 48);
ABI(VkCommandBufferSubmitInfo, 32, commandBuffer, 16);
ABI(VkRenderPassBeginInfo, 64, pClearValues, 56);
ABI(VkSubmitInfo, 72, pSignalSemaphores, 64);
ABI(VkTimelineSemaphoreSubmitInfo, 48, pSignalSemaphoreValues, 40);
ABI(VkSemaphoreSubmitInfo, 48, value, 24);
ABI(VkSubmitInfo2, 64, pSignalSemaphoreInfos, 56);
ABI(VkSwapchainCreateInfoKHR, 104, oldSwapchain, 96);
ABI(VkPresentInfoKHR, 64, pResults, 56);
ABI(VkRenderingInfo, 72, pColorAttachments, 48);
ABI(VkDependencyInfo, 64, pImageMemoryBarriers, 56);
ABI(VkBindDescriptorSetsInfo, 64, pDescriptorSets, 40);
ABI(VkPushConstantsInfo, 48, pValues, 40);

enum Kind {
    MEMORY = 1, BUFFER, IMAGE, BUFFER_VIEW, IMAGE_VIEW, SAMPLER, SET_LAYOUT,
    DESCRIPTOR_POOL, SET, PIPELINE_LAYOUT, SHADER, PIPELINE, CACHE, RENDER_PASS,
    FRAMEBUFFER, QUERY, COMMAND_POOL, FENCE, SEMAPHORE, EVENT, SURFACE, SWAPCHAIN,
    MESSENGER, UPDATE_TEMPLATE, YCBCR_CONVERSION, PRIVATE_DATA_SLOT, DEFERRED_OPERATION
};
enum { SLOT_COUNT = 8192, PAGE_BYTES = 65536, PAGE_COUNT = 2048, MAX_IMAGES = 8 };
/* Pipelines keep their own references after vkDestroyShaderModule. */
typedef struct {
    Handle handle;
    U32 refs, length, sent, hash;
    unsigned char code[1 << 20];
} ShaderCopy;
static ShaderCopy shader_pool[32];

/* Descriptor entries shared by set layouts, descriptor sets and update
   templates, as a singly linked list (head/next are pool index + 1,
   0 = end) so a slot only stores its head. For a set entry, resource
   is resolved at update time (image handle for image types, buffer
   handle for buffer/texel types) while view keeps the original
   image/buffer view handle; sampler and layout keep the written
   VkDescriptorImageInfo fields. For a layout entry, count/stage are
   the declared descriptor count and stage flags and sampler is the
   first immutable sampler. For a template entry, offset/range hold
   the template data offset/stride. */
typedef struct {
    U32 binding, type, element, stage, count, layout, next;
    Handle resource, view, sampler;
    Size offset, range;
} DescEntry;
enum { DESC_POOL_COUNT = 8192 };
static DescEntry desc_pool[DESC_POOL_COUNT];
static U32 desc_free_head; /* index + 1, 0 = pool empty (lazily built) */
static int desc_pool_ready;

typedef struct {
    U32 generation, kind, sent;
    const void *owner;
    Handle parent;
    Size size, value;
    union {
        struct {
            U32 type, page, pages, mapped;
            Size offset, length, mapStart, mapEnd, dirtyStart, dirtyEnd, invalidStart, invalidEnd;
        } mem;
        struct { Handle images[MAX_IMAGES]; U32 acquired, next, retired; } swap;
        struct { U32 head, count; } desc; /* SET_LAYOUT / UPDATE_TEMPLATE */
        struct {
            U32 head, count, version, sent_version;
            Handle layout;
        } set;
        struct { U32 type_counts[16]; } pool;
        struct {
            Handle sets[8]; /* measured M2 maxBoundDescriptorSets */
            U32 count, total;
            struct { U32 stage, offset, size; } push[4];
            U32 push_count;
        } pipe_layout;
        struct { U32 mag, min, mip, addr_u, addr_v, addr_w; } sampler;
        struct {
            U32 width, height, depth, format, mips, layers, samples, usage, dirty;
            Handle source;      /* staging buffer from vkCmdCopyBufferToImage */
            Size source_offset;
            U32 source_row;     /* bytes per row in source, 0 = tightly packed */
        } image;
        struct { U32 format, aspect, base_mip, base_layer; } view;
        struct { U32 format; Size offset, range; } bufview;
        struct { U32 depth_format, attachments; } renderpass;
        U32 timeline;
        ShaderCopy *shader;
        struct {
            ShaderCopy *vertex, *fragment, *compute;
            U32 stride, flags;  /* flags: commands.py PIPELINE_* bits */
            Handle layout;
            U32 is_compute, compute_flags; /* COMPUTE_PIPELINE_* bits */
            char entry[64]; /* compute entry point name */
        } pipeline;
        struct { Size length, last_submit; U32 initialized, gpu_written; } buffer;
    } data;
} Slot;
static Slot slots[SLOT_COUNT];
static _Alignas(256) unsigned char arena[PAGE_COUNT * PAGE_BYTES];
static unsigned char pages[PAGE_COUNT];
struct Command {
    uintptr_t dispatch;
    VkDevice device;
    Handle pool;
    U32 state, count, used, overflow;
    unsigned char bytes[32768];
    U32 wire_used, wire_error;
    unsigned char wire[32768];
};
static struct Command commands[256];

static const void *find_node(const void *chain, U32 type)
{
    for (const Header *h = chain; h; h = h->pNext)
        if (h->sType == type) return h;
    return NULL;
}

static Slot *lookup(const void *owner, Handle id, U32 kind)
{
    U32 index = id & 0xffff;
    if (index >= SLOT_COUNT || id >> 48 != kind) return NULL;
    Slot *s = &slots[index];
    if (s->kind != kind || s->generation != (U32)(id >> 16)) return NULL;
    return owner && owner != s->owner ? NULL : s;
}

static VkResult create(const void *owner, U32 kind, Handle *out)
{
    *out = 0;
    if (!owner) return VK_ERROR_INITIALIZATION_FAILED;
    for (U32 i = 0; i < SLOT_COUNT; ++i) {
        Slot *s = &slots[i];
        if (s->kind) continue;
        *s = (Slot){.kind = kind, .owner = owner, .generation = s->generation};
        *out = ((Handle)kind << 48) | ((Handle)s->generation << 16) | i;
        return VK_SUCCESS;
    }
    return VK_ERROR_OUT_OF_DEVICE_MEMORY;
}

static U32 desc_alloc(void)
{
    if (!desc_pool_ready) {
        for (U32 i = 0; i < DESC_POOL_COUNT; i++)
            desc_pool[i].next = i + 2 <= DESC_POOL_COUNT ? i + 2 : 0;
        desc_free_head = 1;
        desc_pool_ready = 1;
    }
    U32 head = desc_free_head;
    if (!head) return 0;
    desc_free_head = desc_pool[head - 1].next;
    memset(&desc_pool[head - 1], 0, sizeof(DescEntry));
    return head;
}

static void desc_free_list(U32 head)
{
    while (head) {
        U32 next = desc_pool[head - 1].next;
        desc_pool[head - 1].next = desc_free_head;
        desc_free_head = head;
        head = next;
    }
}

/* Insert or replace the (binding, element) entry in a slot's list.
   Returns the entry, or NULL when the pool is exhausted (the write is
   then dropped; the set simply will not define that binding). */
static DescEntry *desc_upsert(U32 *head, U32 *count, U32 binding, U32 element)
{
    for (U32 at = *head; at; at = desc_pool[at - 1].next) {
        DescEntry *e = &desc_pool[at - 1];
        if (e->binding == binding && e->element == element) return e;
    }
    U32 at = desc_alloc();
    if (!at) return NULL;
    DescEntry *e = &desc_pool[at - 1];
    e->binding = binding;
    e->element = element;
    e->next = *head;
    *head = at;
    (*count)++;
    return e;
}

static void release(Slot *s)
{
    if (!s) return;
    if (s->kind == SET_LAYOUT || s->kind == UPDATE_TEMPLATE)
        desc_free_list(s->data.desc.head);
    if (s->kind == SET) desc_free_list(s->data.set.head);
    if (s->kind == SHADER && s->data.shader) s->data.shader->refs--;
    if (s->kind == PIPELINE) {
        if (s->data.pipeline.vertex) s->data.pipeline.vertex->refs--;
        if (s->data.pipeline.fragment) s->data.pipeline.fragment->refs--;
        if (s->data.pipeline.compute) s->data.pipeline.compute->refs--;
    }
    if (s->kind == MEMORY) memset(pages + s->data.mem.page, 0, s->data.mem.pages);
    s->kind = 0;
    s->owner = NULL;
    s->generation++;
}

static void release_device(VkDevice device)
{
    for (unsigned i = 0; i < SLOT_COUNT; i++)
        if (slots[i].owner == device) release(&slots[i]);
    for (unsigned i = 0; i < LENGTH(commands); i++)
        if (commands[i].device == device) commands[i].device = NULL;
}

static int range(Size total, Size offset, Size *size)
{
    if (offset >= total) return 0;
    if (*size == UINT64_MAX) *size = total - offset;
    return *size && *size <= total - offset;
}

EXPORT VkResult CALL vkAllocateMemory(VkDevice d, const VkMemoryAllocateInfo *info,
    const VkAllocationCallbacks *alloc, Handle *out)
{
    (void)alloc;
    if (!info || !info->allocationSize || info->memoryTypeIndex >= 3) return VK_ERROR_OUT_OF_DEVICE_MEMORY;
    VkResult r = create(d, MEMORY, out);
    if (!r) {
        Slot *s = lookup(d, *out, MEMORY);
        s->size = info->allocationSize;
        s->data.mem.type = info->memoryTypeIndex;
    }
    return r;
}

EXPORT VkResult CALL vkMapMemory(VkDevice d, Handle id, Size offset, Size size, U32 flags, void **out)
{
    (void)flags;
    *out = NULL;
    Slot *s = lookup(d, id, MEMORY);
    if (!s || s->data.mem.mapped || s->data.mem.type == 2 || !range(s->size, offset, &size))
        return VK_ERROR_MEMORY_MAP_FAILED;
    if (size > sizeof arena) return VK_ERROR_OUT_OF_HOST_MEMORY;
    /* Retain the last window across unmap. Reuse a contained range. */
    Size base = s->data.mem.offset;
    if (offset < base || offset - base > s->data.mem.length ||
        size > s->data.mem.length - (offset - base)) {
        U32 need = (U32)((size + PAGE_BYTES - 1) / PAGE_BYTES);
        U32 run = 0, first = 0;
        for (U32 i = 0; i < PAGE_COUNT; i++) {
            /* Allow replacement to reuse the current unpinned window. */
            int own = i >= s->data.mem.page && i - s->data.mem.page < s->data.mem.pages;
            run = pages[i] && !own ? 0 : run + 1;
            if (run == need) { first = i + 1 - run; break; }
        }
        if (run < need) return VK_ERROR_OUT_OF_HOST_MEMORY;
        unsigned char *dest = arena + first * PAGE_BYTES;

        Size lo = offset > base ? offset : base;
        Size hi = offset + size;
        if (hi > base + s->data.mem.length) hi = base + s->data.mem.length;
        if (hi > lo) {
            /* The two windows may overlap physically. No CRT memmove. */
            unsigned char *to = dest + (lo - offset);
            unsigned char *from = arena + s->data.mem.page * PAGE_BYTES + (lo - base);
            if (to < from) {
                for (Size i = 0; i < hi - lo; i++) to[i] = from[i];
            } else if (to > from) {
                for (Size i = hi - lo; i; i--) to[i - 1] = from[i - 1];
            }
            memset(dest, 0, lo - offset);
            memset(dest + (hi - offset), 0, size - (hi - offset));
        } else {
            memset(dest, 0, size);
        }
        memset(pages + s->data.mem.page, 0, s->data.mem.pages);
        memset(pages + first, 1, need);
        s->data.mem.page = first;
        s->data.mem.pages = need;
        s->data.mem.offset = base = offset;
        s->data.mem.length = size;
    }
    s->data.mem.mapped = 1;
    s->data.mem.mapStart = offset;
    s->data.mem.mapEnd = offset + size;
    *out = arena + s->data.mem.page * PAGE_BYTES + (offset - base);
    return VK_SUCCESS;
}

EXPORT void CALL vkUnmapMemory(VkDevice d, Handle id)
{
    Slot *s = lookup(d, id, MEMORY);
    if (s) s->data.mem.mapped = 0;
}

static VkResult track_ranges(VkDevice d, U32 n, const VkMappedMemoryRange *ranges, int flush)
{
    for (U32 i = 0; i < n; i++) {
        Slot *s = lookup(d, ranges[i].memory, MEMORY);
        Size off = ranges[i].offset, size = ranges[i].size;
        if (!s || !s->data.mem.mapped || !range(s->size, off, &size) ||
            off < s->data.mem.mapStart || off + size > s->data.mem.mapEnd)
            return VK_ERROR_MEMORY_MAP_FAILED;
        Size *lo = flush ? &s->data.mem.dirtyStart : &s->data.mem.invalidStart;
        Size *hi = flush ? &s->data.mem.dirtyEnd : &s->data.mem.invalidEnd;
        if (!*hi || off < *lo) *lo = off;
        if (off + size > *hi) *hi = off + size;
    }
    return VK_SUCCESS;
}

EXPORT VkResult CALL vkFlushMappedMemoryRanges(VkDevice d, U32 n, const VkMappedMemoryRange *ranges)
{
    /* Explicit host flush: host contents are authoritative again
       for buffers bound to the flushed memory. */
    for (U32 i = 0; i < n; i++)
        for (unsigned j = 0; j < SLOT_COUNT; j++)
            if (slots[j].kind == BUFFER && slots[j].owner == d &&
                slots[j].parent == ranges[i].memory)
                slots[j].data.buffer.gpu_written = 0;
    return track_ranges(d, n, ranges, 1);
}
EXPORT VkResult CALL vkInvalidateMappedMemoryRanges(VkDevice d, U32 n,
    const VkMappedMemoryRange *ranges)
{
    return track_ranges(d, n, ranges, 0);
}
EXPORT void CALL vkGetDeviceMemoryCommitment(VkDevice d, Handle id, Size *out)
{
    Slot *s = lookup(d, id, MEMORY);
    *out = s ? s->data.mem.length : 0;
}

static Size image_size(const VkImageCreateInfo *ci)
{
    if (!ci) return 0;
    U32 f = ci->format, w = ci->extent.width, h = ci->extent.height, z = ci->extent.depth;
    U32 layers = ci->arrayLayers, samples = ci->samples;
    if (!w || !h || !z || w > 16384 || h > 16384 || z > 2048 || !layers || layers > 2048 ||
        !samples || samples > 4 || !ci->mipLevels || ci->mipLevels > 15) return 0;
    int bc = f >= 131 && f <= 146;
    U32 bytes = bc ? ((f <= 134 || f == 139 || f == 140) ? 8 : 16)
        : f >= 9 && f <= 15 ? 1 : (f >= 16 && f <= 22) || (f >= 70 && f <= 76) || f == 124 ? 2
        : (f >= 91 && f <= 97) || (f >= 101 && f <= 103) || f == 130 ? 8
        : f >= 107 && f <= 109 ? 16 : 4;
    Size size = 0;
    for (U32 i = 0; i < ci->mipLevels; i++) {
        Size plane = bc ? ((w + 3) / 4) * ((h + 3) / 4) : w * h;
        size += plane * z * bytes * layers * samples;
        if (w > 1) w >>= 1;
        if (h > 1) h >>= 1;
        if (z > 1) z >>= 1;
    }
    return size;
}

static VkMemoryRequirements requirements(Size size)
{
    if (!size || size > UINT64_MAX - 255) return (VkMemoryRequirements){0};
    return (VkMemoryRequirements){(size + 255) & ~255ull, 256, 7};
}

static VkResult resource(VkDevice d, U32 kind, Size size, Handle *out)
{
    Size aligned = requirements(size).size;
    if (!aligned) return VK_ERROR_OUT_OF_DEVICE_MEMORY;
    VkResult r = create(d, kind, out);
    if (!r) lookup(d, *out, kind)->size = aligned;
    return r;
}

static VkResult bind_memory(VkDevice d, U32 kind, Handle id, Handle memory, Size offset)
{
    Slot *s = lookup(d, id, kind), *m = lookup(d, memory, MEMORY);
    if (!s || !m || offset % 256 || offset > m->size || s->size > m->size - offset)
        return VK_ERROR_INITIALIZATION_FAILED;
    s->parent = memory;
    s->value = offset;
    return VK_SUCCESS;
}

static VkResult bind_many(VkDevice d, U32 kind, U32 count, const BindInfo *info)
{
    VkResult result = VK_SUCCESS;
    for (U32 i = 0; i < count; i++) {
        VkResult r = bind_memory(d, kind, info[i].resource, info[i].memory, info[i].memoryOffset);
        /* VK_STRUCTURE_TYPE_BIND_MEMORY_STATUS_KHR, maintenance6 (+2). */
        const VkBindMemoryStatus *status = find_node(info[i].h.pNext, 1000545002);
        if (status && status->pResult) *status->pResult = r;
        if (r) result = r;
    }
    return result;
}

EXPORT Size CALL vkGetBufferDeviceAddress(VkDevice d, const ObjectInfo *info)
{
    return lookup(d, info->object, BUFFER) ? (info->object << 16) | 0x1000 : 0;
}

static VkResult allocate_many(VkDevice d, U32 kind, Handle parent, U32 n, Handle *out)
{
    for (U32 i = 0; i < n; i++) {
        VkResult r = create(d, kind, &out[i]);
        if (r) {
            while (i) release(lookup(d, out[--i], kind));
            memset(out, 0, n * sizeof *out);
            return r;
        }
        lookup(d, out[i], kind)->parent = parent;
    }
    return VK_SUCCESS;
}

EXPORT void CALL vkGetDescriptorSetLayoutSupport(VkDevice d, const void *ci,
    VkDescriptorSetLayoutSupport *out)
{
    (void)d; (void)ci;
    out->supported = 1;
}

EXPORT VkResult CALL vkAllocateDescriptorSets(VkDevice d, const VkDescriptorSetAllocateInfo *ci,
    Handle *out)
{
    Slot *pool = lookup(d, ci->descriptorPool, DESCRIPTOR_POOL);
    if (!pool || !ci->pSetLayouts) return VK_ERROR_INITIALIZATION_FAILED;
    if (ci->descriptorSetCount > pool->size - pool->value) return VK_ERROR_OUT_OF_DEVICE_MEMORY;
    for (U32 i = 0; i < ci->descriptorSetCount; i++)
        if (!lookup(d, ci->pSetLayouts[i], SET_LAYOUT)) return VK_ERROR_INITIALIZATION_FAILED;
    VkResult r = allocate_many(d, SET, ci->descriptorPool, ci->descriptorSetCount, out);
    if (!r) {
        pool->value += ci->descriptorSetCount;
        for (U32 i = 0; i < ci->descriptorSetCount; i++) {
            Slot *s = lookup(d, out[i], SET);
            s->data.set.layout = ci->pSetLayouts[i];
            s->data.set.version = 1; /* define (even empty) on first bind */
        }
    }
    return r;
}

EXPORT VkResult CALL vkFreeDescriptorSets(VkDevice d, Handle id, U32 n, const Handle *sets)
{
    Slot *pool = lookup(d, id, DESCRIPTOR_POOL);
    if (!pool) return VK_ERROR_INITIALIZATION_FAILED;
    for (U32 i = 0; i < n; i++) {
        if (!sets[i]) continue;
        Slot *s = lookup(d, sets[i], SET);
        if (!s || s->parent != id) return VK_ERROR_INITIALIZATION_FAILED;
        release(s);
        pool->value--;
    }
    return VK_SUCCESS;
}

EXPORT VkResult CALL vkResetDescriptorPool(VkDevice d, Handle id, U32 flags)
{
    (void)flags;
    Slot *pool = lookup(d, id, DESCRIPTOR_POOL);
    if (!pool) return VK_ERROR_INITIALIZATION_FAILED;
    for (unsigned i = 0; i < SLOT_COUNT; i++)
        if (slots[i].kind == SET && slots[i].parent == id) release(&slots[i]);
    pool->value = 0;
    return VK_SUCCESS;
}

/* VkDescriptorImageInfo / VkDescriptorBufferInfo (x64 ABI). */
typedef struct { Handle sampler, imageView; U32 imageLayout; } DescImageInfo;
typedef struct { Handle buffer; Size offset, range; } DescBufferInfo;
_Static_assert(sizeof(DescImageInfo) == 24 && sizeof(DescBufferInfo) == 24,
               "descriptor info ABI");

/* Null-descriptor substitution. MoltenVK on M2 reports
   nullDescriptor=False, but DXVK/VKD3D write null descriptors for
   unbound CBV/SRV/UAV slots and descriptor-heap initialization
   (pImageInfo/pBufferInfo/pTexelBufferView NULL, or a NULL
   imageView/buffer/bufferView handle inside them). Such writes are
   rewritten here to reserved dummy handles -- a 1x1 magenta texture
   and a small zero buffer, transferred once per connection by
   setup_null_resources -- so the Mac side never receives a null
   descriptor. Handles match commands.py NULL_*_HANDLE and cannot
   collide with ICD handles (top 16 bits are a small kind tag).
   An unresolvable view/buffer handle is treated as null too: every
   real resource was created through this ICD, so an unknown handle
   cannot name transferable data. */
#define M2RG_NULL_TEXTURE_HANDLE 0x4E554C4C00000001ULL
#define M2RG_NULL_BUFFER_HANDLE 0x4E554C4C00000002ULL
#define M2RG_NULL_BUFFER_SIZE 256

/* Store one written descriptor, resolving views to their image/buffer
   so the submit-time setup can transfer the underlying resource. */
static void desc_write(VkDevice d, Slot *set, U32 binding, U32 element, U32 type,
                       const DescImageInfo *image, const DescBufferInfo *buffer,
                       Handle texel_view)
{
    DescEntry *e = desc_upsert(&set->data.set.head, &set->data.set.count,
                               binding, element);
    if (!e) return;
    U32 next = e->next;
    *e = (DescEntry){.binding = binding, .type = type, .element = element,
                     .count = 1, .next = next};
    switch (type) {
    case 0: /* SAMPLER */
        if (image) e->sampler = image->sampler;
        break;
    case 1: case 2: case 3: case 10: /* combined/sampled/storage/input image */
        if (image) {
            Slot *view = lookup(d, image->imageView, IMAGE_VIEW);
            e->sampler = image->sampler;
            if (!e->sampler) {
                /* Immutable sampler declared in the set layout. */
                Slot *layout = lookup(d, set->data.set.layout, SET_LAYOUT);
                if (layout)
                    for (U32 at = layout->data.desc.head; at;
                         at = desc_pool[at - 1].next)
                        if (desc_pool[at - 1].binding == binding)
                            e->sampler = desc_pool[at - 1].sampler;
            }
            e->view = image->imageView;
            e->layout = image->imageLayout;
            e->resource = view ? view->parent : 0;
        }
        if (!e->resource) { /* null descriptor write */
            e->resource = M2RG_NULL_TEXTURE_HANDLE;
            e->view = 0;
        }
        break;
    case 4: case 5: { /* uniform/storage texel buffer */
        Slot *view = lookup(d, texel_view, BUFFER_VIEW);
        e->view = texel_view;
        if (view) {
            e->resource = view->parent;
            e->offset = view->data.bufview.offset;
            e->range = view->data.bufview.range;
        }
        if (!e->resource) { /* null descriptor write */
            e->resource = M2RG_NULL_BUFFER_HANDLE;
            e->view = 0;
            e->offset = 0;
            e->range = M2RG_NULL_BUFFER_SIZE;
        }
        break;
    }
    case 6: case 7: case 8: case 9: /* uniform/storage buffer (+dynamic) */
        if (buffer && lookup(d, buffer->buffer, BUFFER)) {
            e->resource = buffer->buffer;
            e->offset = buffer->offset;
            e->range = buffer->range;
        } else { /* null descriptor write */
            e->resource = M2RG_NULL_BUFFER_HANDLE;
            e->offset = 0;
            e->range = M2RG_NULL_BUFFER_SIZE;
        }
        break;
    default:
        break; /* recorded as-is; receiver skips unknown types */
    }
    set->data.set.version++;
}

EXPORT void CALL vkUpdateDescriptorSets(VkDevice d, U32 n, const VkWriteDescriptorSet *writes,
    U32 count, const VkCopyDescriptorSet *copies)
{
    for (U32 i = 0; i < n; i++) {
        Slot *s = lookup(d, writes[i].dstSet, SET);
        if (!s) continue;
        const DescImageInfo *images = writes[i].pImageInfo;
        const DescBufferInfo *buffers = writes[i].pBufferInfo;
        for (U32 j = 0; j < writes[i].descriptorCount; j++)
            desc_write(d, s, writes[i].dstBinding, writes[i].dstArrayElement + j,
                       writes[i].descriptorType,
                       images ? images + j : NULL,
                       buffers ? buffers + j : NULL,
                       writes[i].pTexelBufferView ? writes[i].pTexelBufferView[j] : 0);
    }
    for (U32 i = 0; i < count; i++) {
        Slot *dst = lookup(d, copies[i].dstSet, SET);
        Slot *src = lookup(d, copies[i].srcSet, SET);
        if (!dst || !src) continue;
        for (U32 j = 0; j < copies[i].descriptorCount; j++) {
            U32 binding = copies[i].srcBinding, element = copies[i].srcArrayElement + j;
            /* Array copies may span consecutive bindings in Vulkan;
               only same-binding elements are tracked here. */
            for (U32 at = src->data.set.head; at; at = desc_pool[at - 1].next) {
                DescEntry *from = &desc_pool[at - 1];
                if (from->binding != binding || from->element != element) continue;
                DescEntry copy = *from;
                DescEntry *e = desc_upsert(&dst->data.set.head, &dst->data.set.count,
                                           copies[i].dstBinding,
                                           copies[i].dstArrayElement + j);
                if (e) {
                    U32 next = e->next;
                    *e = copy;
                    e->binding = copies[i].dstBinding;
                    e->element = copies[i].dstArrayElement + j;
                    e->next = next;
                }
                break;
            }
        }
        dst->data.set.version++;
    }
}

EXPORT void CALL vkUpdateDescriptorSetWithTemplate(VkDevice d, Handle id, Handle tpl, const void *data)
{
    Slot *s = lookup(d, id, SET);
    Slot *t = lookup(d, tpl, UPDATE_TEMPLATE);
    if (!s || !t || !data) return;
    for (U32 at = t->data.desc.head; at; at = desc_pool[at - 1].next) {
        DescEntry *entry = &desc_pool[at - 1];
        for (U32 j = 0; j < entry->count; j++) {
            const unsigned char *item =
                (const unsigned char *)data + entry->offset + j * entry->range;
            desc_write(d, s, entry->binding, entry->element + j, entry->type,
                       (const DescImageInfo *)item, (const DescBufferInfo *)item,
                       *(const Handle *)item);
        }
    }
}

/* Retain a copy of SPIR-V for transfer to the Mac. Returns a copy
   with one reference owned by the caller, or NULL when the code is
   invalid, over the 1 MiB pool-entry limit, or the pool is full
   (pipeline/module creation still succeeds; transfer then reports
   "missing shader copy" as before).
   handle != 0: explicit vkCreateShaderModule; always a fresh copy
   under that handle, preserving the existing wire behaviour.
   handle == 0: inline SPIR-V from a pipeline stage pNext chain
   (VK_KHR_maintenance5 form DXVK uses for every shader, including
   its built-in swapchain blitter). Identical code already retained
   is shared, since DXVK recreates the same built-in pipelines and
   the pool holds only 32 entries; otherwise a SHADER slot is minted
   to own a unique wire handle (released with the device, holding
   one extra reference). */
static ShaderCopy *shader_copy_retain(VkDevice d, Handle handle,
                                      const VkShaderModuleCreateInfo *ci)
{
    if (!ci || !ci->pCode || !ci->codeSize || ci->codeSize % 4 ||
        ci->codeSize > sizeof shader_pool[0].code)
        return NULL;
    U32 hash = 2166136261u;
    for (size_t i = 0; i < ci->codeSize; i++)
        hash = (hash ^ ((const unsigned char *)ci->pCode)[i]) * 16777619u;
    if (!handle)
        for (unsigned i = 0; i < LENGTH(shader_pool); ++i) {
            ShaderCopy *copy = &shader_pool[i];
            if (copy->refs && copy->length == ci->codeSize &&
                copy->hash == hash &&
                !memcmp(copy->code, ci->pCode, copy->length)) {
                copy->refs++;
                return copy;
            }
        }
    ShaderCopy *free_copy = NULL;
    for (unsigned i = 0; i < LENGTH(shader_pool); ++i)
        if (!shader_pool[i].refs) { free_copy = &shader_pool[i]; break; }
    if (!free_copy) return NULL;
    Slot *minted = NULL;
    if (!handle) {
        if (create(d, SHADER, &handle)) return NULL;
        minted = lookup(d, handle, SHADER);
        minted->size = ci->codeSize;
        minted->value = hash;
        minted->data.shader = free_copy;
    }
    free_copy->handle = handle;
    free_copy->refs = minted ? 2 : 1;
    free_copy->sent = 0;
    free_copy->length = (U32)ci->codeSize;
    free_copy->hash = hash;
    memcpy(free_copy->code, ci->pCode, free_copy->length);
    return free_copy;
}

/* Resolve one pipeline stage's shader: an inline
   VkShaderModuleCreateInfo in the stage pNext chain (sType 16,
   VK_STRUCTURE_TYPE_SHADER_MODULE_CREATE_INFO; DXVK chains it
   directly, possibly with further nodes before/after it) takes
   precedence, else the stage module handle. The returned copy has
   one reference owned by the pipeline slot. */
static ShaderCopy *retain_stage_shader(VkDevice d, Handle module,
                                       const void *stage_chain)
{
    const VkShaderModuleCreateInfo *inline_ci = find_node(stage_chain, 16);
    if (inline_ci) return shader_copy_retain(d, 0, inline_ci);
    Slot *shader = lookup(d, module, SHADER);
    if (shader && shader->data.shader) {
        shader->data.shader->refs++;
        return shader->data.shader;
    }
    return NULL;
}

EXPORT VkResult CALL vkCreateShaderModule(VkDevice d, const VkShaderModuleCreateInfo *ci,
    const VkAllocationCallbacks *alloc, Handle *out)
{
    (void)alloc;
    if (!ci || !ci->pCode || !ci->codeSize || ci->codeSize % 4) return VK_ERROR_INITIALIZATION_FAILED;
    VkResult r = create(d, SHADER, out);
    if (r) return r;
    Slot *s = lookup(d, *out, SHADER);
    s->size = ci->codeSize;
    s->data.shader = shader_copy_retain(d, *out, ci);
    U32 hash = 2166136261u;
    for (size_t i = 0; i < ci->codeSize; i++)
        hash = (hash ^ ((const unsigned char *)ci->pCode)[i]) * 16777619u;
    s->value = hash;
    return VK_SUCCESS;
}

EXPORT VkResult CALL vkGetPipelineCacheData(VkDevice d, Handle cache, size_t *size, void *out)
{
    (void)out;
    if (!lookup(d, cache, CACHE)) return VK_ERROR_INITIALIZATION_FAILED;
    *size = 0;
    return VK_SUCCESS;
}
EXPORT VkResult CALL vkMergePipelineCaches(VkDevice d, Handle cache, U32 n, const Handle *src)
{
    if (!lookup(d, cache, CACHE)) return VK_ERROR_INITIALIZATION_FAILED;
    for (U32 i = 0; i < n; i++)
        if (!lookup(d, src[i], CACHE)) return VK_ERROR_INITIALIZATION_FAILED;
    return VK_SUCCESS;
}

EXPORT void CALL vkResetQueryPool(VkDevice d, Handle pool, U32 first, U32 n)
{
    (void)d; (void)pool; (void)first; (void)n;
}
EXPORT VkResult CALL vkGetQueryPoolResults(VkDevice d, Handle pool, U32 first, U32 n, size_t size,
    void *out, Size stride, U32 flags)
{
    (void)first; (void)n; (void)stride; (void)flags;
    if (!lookup(d, pool, QUERY)) return VK_ERROR_INITIALIZATION_FAILED;
    if (size) memset(out, 0, size);
    return VK_SUCCESS;
}

/* CPU-only, immediate completion. */
EXPORT VkResult CALL vkCreateSemaphore(VkDevice d, const VkSemaphoreCreateInfo *ci,
    const VkAllocationCallbacks *alloc, Handle *out)
{
    (void)alloc;
    const VkSemaphoreTypeCreateInfo *type = ci ? find_node(ci->h.pNext, 1000207002) : NULL;
    VkResult r = create(d, SEMAPHORE, out);
    if (!r && type && type->semaphoreType == 1) {
        Slot *s = lookup(d, *out, SEMAPHORE);
        s->data.timeline = 1;
        s->value = type->initialValue;
    }
    return r;
}

static VkResult signal_sync(VkDevice d, Handle id, U32 kind, Size value)
{
    Slot *s = lookup(d, id, kind);
    if (!s) return VK_ERROR_INITIALIZATION_FAILED;
    if (kind == SEMAPHORE && s->data.timeline) {
        if (value <= s->value) return VK_ERROR_INITIALIZATION_FAILED;
        s->value = value;
    } else s->value = 1;
    return VK_SUCCESS;
}

EXPORT VkResult CALL vkSignalSemaphore(VkDevice d, const VkSemaphoreSignalInfo *info)
{
    return signal_sync(d, info->semaphore, SEMAPHORE, info->value);
}
EXPORT VkResult CALL vkGetSemaphoreCounterValue(VkDevice d, Handle id, Size *out)
{
    Slot *s = lookup(d, id, SEMAPHORE);
    if (!s) return VK_ERROR_INITIALIZATION_FAILED;
    *out = s->value;
    return VK_SUCCESS;
}
EXPORT VkResult CALL vkWaitSemaphores(VkDevice d, const VkSemaphoreWaitInfo *info, Size timeout)
{
    (void)timeout;
    U32 ready = 0;
    for (U32 i = 0; i < info->semaphoreCount; i++) {
        Slot *s = lookup(d, info->pSemaphores[i], SEMAPHORE);
        if (!s) return VK_ERROR_INITIALIZATION_FAILED;
        ready += s->value >= info->pValues[i];
    }
    return ((info->flags & 1) ? ready : ready == info->semaphoreCount) ? VK_SUCCESS : VK_TIMEOUT;
}

EXPORT VkResult CALL vkGetFenceStatus(VkDevice d, Handle id)
{
    Slot *s = lookup(d, id, FENCE);
    return !s ? VK_ERROR_INITIALIZATION_FAILED : s->value ? VK_SUCCESS : VK_NOT_READY;
}
EXPORT VkResult CALL vkWaitForFences(VkDevice d, U32 n, const Handle *ids, U32 all, Size timeout)
{
    (void)timeout;
    U32 ready = 0;
    for (U32 i = 0; i < n; i++) {
        VkResult r = vkGetFenceStatus(d, ids[i]);
        if (r < 0) return r;
        ready += r == VK_SUCCESS;
    }
    return (all ? ready == n : ready) ? VK_SUCCESS : VK_TIMEOUT;
}
EXPORT VkResult CALL vkResetFences(VkDevice d, U32 n, const Handle *ids)
{
    for (U32 i = 0; i < n; i++) {
        Slot *s = lookup(d, ids[i], FENCE);
        if (!s) return VK_ERROR_INITIALIZATION_FAILED;
        s->value = 0;
    }
    return VK_SUCCESS;
}
EXPORT VkResult CALL vkGetEventStatus(VkDevice d, Handle id)
{
    Slot *s = lookup(d, id, EVENT);
    return !s ? VK_ERROR_INITIALIZATION_FAILED : s->value ? VK_EVENT_SET : VK_EVENT_RESET;
}
EXPORT VkResult CALL vkSetEvent(VkDevice d, Handle id)
{
    return signal_sync(d, id, EVENT, 1);
}
EXPORT VkResult CALL vkResetEvent(VkDevice d, Handle id)
{
    Slot *s = lookup(d, id, EVENT);
    if (!s) return VK_ERROR_INITIALIZATION_FAILED;
    s->value = 0;
    return VK_SUCCESS;
}

static VkResult consume(VkDevice d, Handle id, Size value)
{
    Slot *s = lookup(d, id, SEMAPHORE);
    if (!s) return VK_ERROR_INITIALIZATION_FAILED;
    if (s->data.timeline) return s->value >= value ? VK_SUCCESS : VK_TIMEOUT;
    if (!s->value) return VK_TIMEOUT;
    s->value = 0;
    return VK_SUCCESS;
}

/* One synchronous transfer at a time. Keep large scratch storage out of
   the Windows stack and the freestanding allocator. */
static unsigned char submit_data[M2RG_OFFER_MAX_PAYLOAD];
static unsigned char setup_data[M2RG_OFFER_MAX_PAYLOAD];
static unsigned char frame_data[M2RG_FRAME_HEADER + M2RG_OFFER_MAX_PAYLOAD];
#if defined(_MSC_VER) && !defined(__clang__)
static volatile long transfer_busy;
static int transfer_acquire(void) { return !_InterlockedExchange(&transfer_busy, 1); }
static void transfer_release(void) { _InterlockedExchange(&transfer_busy, 0); }
#else
static atomic_flag transfer_busy = ATOMIC_FLAG_INIT;
static int transfer_acquire(void) { return !atomic_flag_test_and_set(&transfer_busy); }
static void transfer_release(void) { atomic_flag_clear(&transfer_busy); }
#endif

typedef struct {
    VkDevice device;
    VkInstance link;
    Size serial;
    const char *failure;
    int disconnected;
} Transfer;

static int transfer_send(Transfer *t, U32 type, const unsigned char *data, U32 length)
{
    VkInstance link = t->link;
    if (length > link->negotiated_max_payload) {
        t->failure = "payload exceeds negotiated limit";
        return 0;
    }
    size_t n = build_frame(frame_data, type, ++link->sequence, data, length);
    int err;
    if (plat_send_all(link->sock, frame_data, n, plat_now_ms() + M2RG_IO_TIMEOUT_MS, &err)) return 1;
    t->disconnected = 1;
    t->failure = "send failed or timed out";
    return 0;
}

/* commands.py uses a one-byte opcode and a big-endian body length. */
static unsigned char *setup_command(U32 opcode, U32 length, Handle id)
{
    setup_data[0] = (unsigned char)opcode;
    put_be32(setup_data + 1, length);
    put_be64(setup_data + 5, id);
    return setup_data + 13;
}

static int setup_shader(Transfer *t, ShaderCopy *shader)
{
    if (!shader) {
        t->failure = "missing shader copy";
        return 0;
    }
    if (shader->sent) return 1;
    if (shader->length > t->link->negotiated_max_payload - 13) {
        t->failure = "shader exceeds negotiated limit";
        return 0;
    }
    memcpy(setup_command(3, 8 + shader->length, shader->handle), shader->code, shader->length);
    shader->sent = transfer_send(t, M2RG_TYPE_COMMAND_BATCH, setup_data, 13 + shader->length);
    return shader->sent;
}

/* Serialize a pipeline layout's descriptor set layouts in the
   commands.py _encode_layouts form: set count, then per set a
   binding count and (binding, type, count, stage) big-endian u32s.
   Returns bytes written, or 0 when it does not fit in room (caller
   degrades: graphics falls back to the legacy fixed layout,
   compute dispatch is skipped by the receiver). */
static U32 write_layouts(Transfer *t, Handle layout_id,
                         unsigned char *out, U32 room)
{
    Slot *layout = lookup(t->device, layout_id, PIPELINE_LAYOUT);
    U32 sets = layout ? layout->data.pipe_layout.count : 0;
    if (room < 4) return 0;
    put_be32(out, sets);
    U32 at = 4;
    for (U32 i = 0; i < sets; i++) {
        Slot *set = lookup(t->device, layout->data.pipe_layout.sets[i],
                           SET_LAYOUT);
        U32 count = set ? set->data.desc.count : 0;
        if (room - at < 4 + count * 16) return 0;
        put_be32(out + at, count);
        at += 4;
        if (!set) continue;
        for (U32 e = set->data.desc.head; e; e = desc_pool[e - 1].next) {
            DescEntry *entry = &desc_pool[e - 1];
            put_be32(out + at, entry->binding);
            put_be32(out + at + 4, entry->type);
            put_be32(out + at + 8, entry->count);
            put_be32(out + at + 12, entry->stage);
            at += 16;
        }
    }
    return at;
}

static int setup_pipeline(Transfer *t, Handle id)
{
    Slot *s = lookup(t->device, id, PIPELINE);
    if (!s || s->sent) return 1;
    if (s->data.pipeline.is_compute) {
        ShaderCopy *cs = s->data.pipeline.compute;
        if (!setup_shader(t, cs)) return 0;
        /* CreateComputePipeline (commands.py opcode 34):
           handle, shader, flags, entry len + entry, layouts. */
        U32 entry_len = 0;
        while (entry_len < sizeof s->data.pipeline.entry &&
               s->data.pipeline.entry[entry_len]) entry_len++;
        if (!entry_len) { memcpy(s->data.pipeline.entry, "main", 5); entry_len = 4; }
        unsigned char *p = setup_command(34, 0, id);
        put_be64(p, cs->handle);
        put_be32(p + 8, s->data.pipeline.compute_flags);
        put_be32(p + 12, entry_len);
        memcpy(p + 16, s->data.pipeline.entry, entry_len);
        U32 room = (U32)sizeof setup_data - 13 - 16 - entry_len;
        U32 layouts = write_layouts(t, s->data.pipeline.layout,
                                    p + 16 + entry_len, room);
        if (!layouts) {
            t->failure = "compute pipeline layout too large to transfer";
            return 0;
        }
        U32 body = 8 + 16 + entry_len + layouts;
        put_be32(setup_data + 1, body);
        s->sent = transfer_send(t, M2RG_TYPE_COMMAND_BATCH, setup_data,
                                5 + body);
        return s->sent;
    }
    ShaderCopy *vs = s->data.pipeline.vertex, *fs = s->data.pipeline.fragment;
    if (!setup_shader(t, vs) || !setup_shader(t, fs)) return 0;
    /* DefinePipelineLayout (opcode 35) first, so the receiver can
       build a matching multi-set layout; best-effort (the legacy
       fixed layout still applies when it does not fit). */
    {
        unsigned char *p = setup_command(35, 0, id);
        U32 layouts = write_layouts(t, s->data.pipeline.layout, p,
                                    (U32)sizeof setup_data - 13);
        if (layouts) {
            put_be32(setup_data + 1, 8 + layouts);
            if (!transfer_send(t, M2RG_TYPE_COMMAND_BATCH, setup_data,
                               13 + layouts)) return 0;
        }
    }
    unsigned char *p = setup_command(19, 32, id);
    put_be64(p, vs->handle);
    put_be64(p + 8, fs->handle);
    put_be32(p + 16, s->data.pipeline.stride);
    put_be32(p + 20, s->data.pipeline.flags);
    s->sent = transfer_send(t, M2RG_TYPE_COMMAND_BATCH, setup_data, 37);
    return s->sent;
}
static int setup_buffer(Transfer *t, Handle id)
{
    Slot *s = lookup(t->device, id, BUFFER);
    if (!s || s->data.buffer.last_submit == t->serial) return 1;
    s->data.buffer.last_submit = t->serial;
    /* A storage buffer written by an earlier compute dispatch holds
       its current contents on the receiver; re-uploading the stale
       host mapping window would clobber the GPU result. Host writes
       after the dispatch are only re-sent after an explicit flush
       clears this (vkFlushMappedMemoryRanges). */
    if (s->data.buffer.gpu_written && s->data.buffer.initialized) return 1;
    Size length = s->data.buffer.length;
    if (!s->sent) {
        put_be64(setup_command(1, 16, id), length);
        if (!transfer_send(t, M2RG_TYPE_COMMAND_BATCH, setup_data, 21)) return 0;
        s->sent = 1;
    }
    Slot *m = lookup(t->device, s->parent, MEMORY);
    Size lo = 0, hi = 0;
    const unsigned char *mapped = NULL;
    if (m && m->data.mem.length) {
        Size base = m->data.mem.offset, end = base + m->data.mem.length;
        Size bound = s->value;
        if (end > bound && base < bound + length) {
            lo = base > bound ? base - bound : 0;
            hi = end < bound + length ? end - bound : length;
            mapped = arena + m->data.mem.page * PAGE_BYTES + (bound + lo - base);
        }
    }
    /* No retained mapping window: the contents are unknown (written by
       copy/update commands we do not replay). Still establish the
       buffer on the receiver with zeros on first use so later binds
       validate; subsequent submits keep the receiver's copy. */
    if (!mapped && s->data.buffer.initialized) return 1;

    /* UploadBufferData establishes the exact size. Subsequent updates
       cover only the intersection with the retained mapping window. */
    int update = s->data.buffer.initialized;
    Size start = update ? lo : 0, limit = update ? hi : length;
    if (!update && length > sizeof arena) {
        t->failure = "initial upload exceeds arena limit";
        return 0;
    }
    Size upload = t->link->sequence + 1;
    U32 chunk = t->link->negotiated_max_payload;
    if (chunk > 65536) chunk = 65536;
    chunk -= 16;
    put_be64(setup_data, upload);
    for (Size pos = start; pos < limit;) {
        U32 n = limit - pos > chunk ? chunk : (U32)(limit - pos);
        put_be64(setup_data + 8, pos - start);
        Size a = pos > lo ? pos : lo, z = pos + n < hi ? pos + n : hi;
        if (a != pos || z != pos + n) memset(setup_data + 16, 0, n);
        if (a < z) memcpy(setup_data + 16 + (a - pos), mapped + (a - lo), z - a);
        if (!transfer_send(t, M2RG_TYPE_BUFFER_UPLOAD, setup_data, n + 16)) return 0;
        pos += n;
    }
    unsigned char *p = setup_command(update ? 13 : 2, update ? 24 : 16, id);
    put_be64(p, upload);
    if (update) put_be64(p + 8, start);
    if (!transfer_send(t, M2RG_TYPE_COMMAND_BATCH, setup_data, update ? 29 : 21)) return 0;
    s->data.buffer.initialized = 1;
    return 1;
}

/* Copy len bytes of a bound resource's memory (at bound offset + at)
   into dst, zero-filling anything outside the retained mapping
   window. Returns 1 when any byte came from the window. */
static int read_bound(Transfer *t, Slot *s, Size at, unsigned char *dst, Size len)
{
    memset(dst, 0, (size_t)len);
    Slot *m = lookup(t->device, s->parent, MEMORY);
    if (!m || !m->data.mem.length || at > UINT64_MAX - s->value - len) return 0;
    Size base = m->data.mem.offset, end = base + m->data.mem.length;
    Size from = s->value + at, to = from + len;
    Size lo = from > base ? from : base;
    Size hi = to < end ? to : end;
    if (hi <= lo) return 0;
    memcpy(dst + (lo - from),
           arena + m->data.mem.page * PAGE_BYTES + (lo - base),
           (size_t)(hi - lo));
    return 1;
}

/* Transfer an image as a Phase 3 texture (CreateTexture +
   UploadTextureData). Only RGBA8/BGRA8 (UNORM/SRGB) base mip, first
   layer/slice is supported; anything else fails the submit setup
   (logged, session kept) rather than sending a wrong texture.
   Pixel source, in order: the staging buffer of the last
   vkCmdCopyBufferToImage into this image; else the image's own
   retained mapping window (host-written, assumed tightly packed
   rows); else zeros. Re-uploaded when never sent, when a copy marked
   it dirty, or while a mapping window overlaps it (host writes are
   not otherwise observable). */
static int setup_texture(Transfer *t, Handle id)
{
    Slot *s = lookup(t->device, id, IMAGE);
    if (!s) return 1;
    U32 format_code = s->data.image.format == 37 || s->data.image.format == 43 ? 1
        : s->data.image.format == 44 || s->data.image.format == 50 ? 2 : 0;
    if (!format_code || s->data.image.samples > 1 || !s->data.image.width ||
        !s->data.image.height) {
        t->failure = "unsupported texture format/shape for Mac transfer";
        return 0;
    }
    Size row = (Size)s->data.image.width * 4;
    Size total = row * s->data.image.height;
    if (total > sizeof arena) {
        t->failure = "texture exceeds arena limit";
        return 0;
    }
    Slot *source = lookup(t->device, s->data.image.source, BUFFER);
    int mapped = 0;
    if (!source) {
        /* Probe the window without copying the whole image. */
        unsigned char probe;
        mapped = read_bound(t, s, 0, &probe, 1) ||
                 read_bound(t, s, total - 1, &probe, 1);
    }
    if (s->sent && !s->data.image.dirty && !mapped) return 1;
    if (!s->sent) {
        unsigned char *p = setup_command(11, 24, id);
        put_be32(p, s->data.image.width);
        put_be32(p + 4, s->data.image.height);
        put_be32(p + 8, format_code);
        put_be32(p + 12, 1);
        if (!transfer_send(t, M2RG_TYPE_COMMAND_BATCH, setup_data, 29)) return 0;
        s->sent = 1;
    }
    Size upload = t->link->sequence + 1;
    U32 chunk = t->link->negotiated_max_payload;
    if (chunk > 65536) chunk = 65536;
    chunk -= 16;
    put_be64(setup_data, upload);
    Size done = 0;
    while (done < total) {
        /* Keep chunks row-aligned when the source row pitch differs,
           so each chunk is one contiguous source span. */
        Size span = total - done;
        if (source && s->data.image.source_row &&
            s->data.image.source_row != row) {
            Size in_row = row - done % row;
            if (span > in_row) span = in_row;
        }
        U32 n = span > chunk ? chunk : (U32)span;
        put_be64(setup_data + 8, done);
        if (source) {
            Size pitch = s->data.image.source_row ? s->data.image.source_row : row;
            Size at = s->data.image.source_offset +
                      (done / row) * pitch + done % row;
            read_bound(t, source, at, setup_data + 16, n);
        } else {
            read_bound(t, s, done, setup_data + 16, n);
        }
        if (!transfer_send(t, M2RG_TYPE_TEXTURE_UPLOAD, setup_data, n + 16)) return 0;
        done += n;
    }
    put_be64(setup_command(12, 16, id), upload);
    if (!transfer_send(t, M2RG_TYPE_COMMAND_BATCH, setup_data, 21)) return 0;
    s->data.image.dirty = 0;
    return 1;
}

/* Transfer the null-descriptor dummies (1x1 magenta texture, zero
   buffer) once per connection. The receiver also auto-provisions
   them, so this is belt-and-braces for a receiver that validates
   DefineDescriptorSet strictly; redefinition is idempotent there. */
static int setup_null_resources(Transfer *t, int need_texture, int need_buffer)
{
    VkInstance link = t->link;
    if (need_texture && !link->null_texture_sent) {
        unsigned char *p = setup_command(11, 24, M2RG_NULL_TEXTURE_HANDLE);
        put_be32(p, 1);     /* width */
        put_be32(p + 4, 1); /* height */
        put_be32(p + 8, 1); /* format_code RGBA8_UNORM */
        put_be32(p + 12, 1); /* mip_levels */
        if (!transfer_send(t, M2RG_TYPE_COMMAND_BATCH, setup_data, 29))
            return 0;
        Size upload = link->sequence + 1;
        put_be64(setup_data, upload);
        put_be64(setup_data + 8, 0);
        setup_data[16] = 255; setup_data[17] = 0;
        setup_data[18] = 255; setup_data[19] = 255; /* magenta */
        if (!transfer_send(t, M2RG_TYPE_TEXTURE_UPLOAD, setup_data, 20))
            return 0;
        put_be64(setup_command(12, 16, M2RG_NULL_TEXTURE_HANDLE), upload);
        if (!transfer_send(t, M2RG_TYPE_COMMAND_BATCH, setup_data, 21))
            return 0;
        link->null_texture_sent = 1;
    }
    if (need_buffer && !link->null_buffer_sent) {
        put_be64(setup_command(1, 16, M2RG_NULL_BUFFER_HANDLE),
                 M2RG_NULL_BUFFER_SIZE);
        if (!transfer_send(t, M2RG_TYPE_COMMAND_BATCH, setup_data, 21))
            return 0;
        Size upload = link->sequence + 1;
        put_be64(setup_data, upload);
        put_be64(setup_data + 8, 0);
        memset(setup_data + 16, 0, M2RG_NULL_BUFFER_SIZE);
        if (!transfer_send(t, M2RG_TYPE_BUFFER_UPLOAD, setup_data,
                           16 + M2RG_NULL_BUFFER_SIZE))
            return 0;
        put_be64(setup_command(2, 16, M2RG_NULL_BUFFER_HANDLE), upload);
        if (!transfer_send(t, M2RG_TYPE_COMMAND_BATCH, setup_data, 21))
            return 0;
        link->null_buffer_sent = 1;
    }
    return 1;
}

/* Transfer every resource a descriptor set references, then (when the
   set changed since the last submit) its contents as a
   DefineDescriptorSet setup command (commands.py opcode 22), so the
   receiver can translate BindDescriptorSets. Unknown/fake set
   handles are ignored, matching the other setup paths.

   An entry whose resource cannot be transferred (unsupported texture
   format/shape, oversize buffer -- routine in a DX12 descriptor heap
   set) is omitted from the definition instead of failing the whole
   submit: the receiver then treats that binding as unbound and
   degrades (magenta/zero). Only a disconnect is fatal. The entry's
   stage field (unused for set entries) marks inclusion. */
static int setup_descriptor_set(Transfer *t, Handle id)
{
    Slot *s = lookup(t->device, id, SET);
    if (!s) return 1;
    int need_texture = 0, need_buffer = 0;
    for (U32 at = s->data.set.head; at; at = desc_pool[at - 1].next) {
        DescEntry *e = &desc_pool[at - 1];
        e->stage = 1;
        if (e->resource == M2RG_NULL_TEXTURE_HANDLE) need_texture = 1;
        else if (e->resource == M2RG_NULL_BUFFER_HANDLE) need_buffer = 1;
        else if (!e->resource) continue;
        else {
            int ok = e->type == 1 || e->type == 2 || e->type == 3 ||
                     e->type == 10
                ? setup_texture(t, e->resource)
                : e->type >= 4 && e->type <= 9
                    ? setup_buffer(t, e->resource) : 1;
            if (!ok) {
                if (t->disconnected) return 0;
                t->failure = NULL; /* degrade: omit this entry */
                e->stage = 0;
            }
        }
    }
    if (!setup_null_resources(t, need_texture, need_buffer)) return 0;
    if (s->data.set.version == s->data.set.sent_version) return 1;
    U32 count = 0;
    for (U32 at = s->data.set.head; at; at = desc_pool[at - 1].next)
        count += desc_pool[at - 1].stage;
    if (13 + 4 + (Size)count * 44 > sizeof setup_data) {
        t->failure = "descriptor set too large to define";
        return 0;
    }
    unsigned char *p = setup_command(22, 12 + count * 44, id);
    put_be32(p, count);
    p += 4;
    for (U32 at = s->data.set.head; at; at = desc_pool[at - 1].next) {
        DescEntry *e = &desc_pool[at - 1];
        if (!e->stage) continue;
        put_be32(p, e->binding);
        put_be32(p + 4, e->type);
        put_be32(p + 8, e->element);
        put_be64(p + 12, e->resource);
        put_be64(p + 20, e->offset);
        put_be64(p + 28, e->range);
        put_be64(p + 36, e->sampler);
        p += 44;
    }
    if (!transfer_send(t, M2RG_TYPE_COMMAND_BATCH, setup_data,
                       17 + count * 44)) return 0;
    s->data.set.sent_version = s->data.set.version;
    return 1;
}

/* The records are generated locally. Variable-length fields can leave
   subsequent integers unaligned. */
static U32 wire_u32(const unsigned char *p)
{
    U32 v;
    memcpy(&v, p, sizeof v);
    return v;
}
static Handle wire_handle(const unsigned char *p)
{
    Handle v;
    memcpy(&v, p, sizeof v);
    return v;
}

static int setup_resources(Transfer *t, U32 length, int *present)
{
    Handle compute_sets[64];
    U32 compute_set_count = 0;
    for (U32 pos = 0; pos < length;) {
        U32 op = wire_u32(submit_data + pos);
        const unsigned char *p = submit_data + pos + 8;
        pos += 8 + wire_u32(p - 4);
        switch (op) {
        case 2: case 14:
            *present = 1;
            break;
        case 3:
            if (!setup_pipeline(t, wire_handle(p))) {
                /* Compute setup failure degrades: the receiver skips
                   dispatches of an untransferred pipeline. Graphics
                   stays fatal (unknown pipeline would fail the pass). */
                if (t->disconnected || !wire_u32(p + 8)) return 0;
                t->failure = NULL;
            }
            break;
        case 18: case 29: case 39: {
            /* Dispatch / DispatchIndirect / DispatchBase: establish
               the indirect argument buffer, and mark storage buffers
               bound to compute sets as GPU-written so later submits
               do not clobber results with the host mapping. */
            if (op == 29 && !setup_buffer(t, wire_handle(p)))
                return 0;
            for (U32 i = 0; i < compute_set_count; i++) {
                Slot *set = lookup(t->device, compute_sets[i], SET);
                if (!set) continue;
                for (U32 at = set->data.set.head; at;
                     at = desc_pool[at - 1].next) {
                    DescEntry *e = &desc_pool[at - 1];
                    if (e->type != 5 && e->type != 7 && e->type != 9)
                        continue;
                    Slot *buffer = lookup(t->device, e->resource, BUFFER);
                    if (buffer) buffer->data.buffer.gpu_written = 1;
                }
            }
            break;
        }
        case 4:
            for (U32 i = 0; i < wire_u32(p + 4); ++i)
                if (!setup_buffer(t, wire_handle(p + 8 + i * 8))) return 0;
            break;
        case 5: case 15: case 16: case 17: case 42:
            /* BindIndexBuffer / CopyBuffer(2) / UpdateBuffer /
               FillBuffer: establish both buffers on the receiver;
               the transfer itself executes there in submit order. */
            if (!setup_buffer(t, wire_handle(p))) return 0;
            if ((op == 15 || op == 42) &&
                !setup_buffer(t, wire_handle(p + 8))) return 0;
            break;
        case 19: case 23: case 24: case 43: case 44: {
            /* ClearColorImage / CopyImage(2) / CopyImageToBuffer(2):
               best-effort texture establishment. An unsupported
               format degrades on the receiver (clear/copy skipped)
               instead of failing the submit. Layouts: 19 image@0;
               23/43 src@0 dst@12; 24/44 src@0 dst buffer@12. */
            Handle first = wire_handle(p);
            if (!setup_texture(t, first) && t->disconnected) return 0;
            t->failure = NULL;
            if (op == 23 || op == 43) {
                if (!setup_texture(t, wire_handle(p + 12)) &&
                    t->disconnected) return 0;
                t->failure = NULL;
            }
            if ((op == 24 || op == 44) &&
                !setup_buffer(t, wire_handle(p + 12))) return 0;
            break;
        }
        case 27: case 28: case 40: case 41:
            /* Draw(Indexed)Indirect(Count): establish the argument
               buffer (and count buffer at p+16) so the receiver can
               expand the indirect draws. */
            if (!setup_buffer(t, wire_handle(p))) return 0;
            if ((op == 40 || op == 41) &&
                !setup_buffer(t, wire_handle(p + 16))) return 0;
            break;
        case 11: { /* BindDescriptorSets: every set, both bind points */
            U32 bind_point = wire_u32(p), count = wire_u32(p + 16);
            for (U32 i = 0; i < count; i++) {
                Handle set = wire_handle(p + 20 + i * 8);
                if (!setup_descriptor_set(t, set)) return 0;
                if (bind_point == 1 &&
                    compute_set_count < LENGTH(compute_sets))
                    compute_sets[compute_set_count++] = set;
            }
            break;
        }
        case 20: { /* CopyBufferToImage: remember the pixel source */
            Slot *image = lookup(t->device, wire_handle(p + 8), IMAGE);
            if (!image) break;
            image->data.image.dirty = 1;
            image->data.image.source = 0;
            /* Only a single full-image base-mip/layer region is
               tracked; other copies leave the texture to be
               re-uploaded from its own memory (or zeros). */
            if (wire_u32(p + 20) == 1) {
                const unsigned char *r = p + 24; /* VkBufferImageCopy */
                U32 row_length = wire_u32(r + 8);
                if (!wire_u32(r + 20) && !wire_u32(r + 24) && /* mip, layer */
                    !wire_u32(r + 32) && !wire_u32(r + 36) && !wire_u32(r + 40) &&
                    wire_u32(r + 44) == image->data.image.width &&
                    wire_u32(r + 48) == image->data.image.height) {
                    image->data.image.source = wire_handle(p);
                    image->data.image.source_offset = wire_handle(r);
                    image->data.image.source_row = row_length ? row_length * 4 : 0;
                }
            }
            break;
        }
        }
    }
    return 1;
}

static int receive_present(VkInstance link, struct LogBuf *log)
{
    Size deadline = plat_now_ms() + M2RG_IO_TIMEOUT_MS;
    unsigned char *h = frame_data, *payload = h + M2RG_FRAME_HEADER;
    int err;
    if (!plat_recv_exact(link->sock, h, M2RG_FRAME_HEADER, deadline, &err)) return 0;
    U32 n = get_be32(h + 14);
    if (memcmp(h, "M2RG", 4) || h[4] != M2RG_PROTO_VERSION ||
        n > link->negotiated_max_payload ||
        !plat_recv_exact(link->sock, payload, n, deadline, &err) ||
        m2rg_crc32(m2rg_crc32(0, h, 18), payload, n) != get_be32(h + 18)) return 0;
    if (h[5] == M2RG_TYPE_ERROR) {
        log_str(log, "ERROR ");
        log_sanitized(log, payload, n);
        if (get_be64(h + 6) != link->sequence) log_str(log, " (sequence mismatch) ");
        return get_be64(h + 6) == link->sequence;
    }
    if (h[5] != M2RG_TYPE_PRESENT || n != 8 || get_be64(h + 6) != link->sequence) return 0;
    log_str(log, "PRESENT frame=");
    log_u64(log, get_be64(payload));
    return 1;
}

static void remote_submit(VkDevice d, U32 count, const VkSubmitInfo *old, const VkSubmitInfo2 *modern)
{
    VkInstance link = d->instance;
    if (!count || !(link->negotiated_features & M2RG_VK_COMMANDS)) return;
    if (!transfer_acquire()) {
        plat_log("[m2rg-icd] VK_SUBMIT skipped: transfer busy\n");
        return;
    }
    if (!link->tcp_connected) goto done;
    Transfer t = {d, link, link->sequence + 1, NULL, 0};
    U32 used = 0;
    for (U32 i = 0; i < count; ++i) {
        U32 n = old ? old[i].commandBufferCount : modern[i].commandBufferInfoCount;
        for (U32 j = 0; j < n; ++j) {
            VkCommandBuffer b = old ? old[i].pCommandBuffers[j] :
                modern[i].pCommandBufferInfos[j].commandBuffer;
            if (b->wire_error || b->wire_used > link->negotiated_max_payload - used) {
                plat_log("[m2rg-icd] VK_SUBMIT failed: wire payload too large\n");
                goto done;
            }
            memcpy(submit_data + used, b->wire, b->wire_used);
            used += b->wire_used;
        }
    }
    if (!used) goto done;
    struct LogBuf log = {{0}, 0};
    log_str(&log, "[m2rg-icd] VK_SUBMIT bytes=");
    log_u64(&log, used);
    log_str(&log, " ");
    int present = 0;
    if (setup_resources(&t, used, &present) && transfer_send(&t, M2RG_TYPE_VK_SUBMIT, submit_data, used)) {
        if (!present) log_str(&log, "sent");
        else if (!receive_present(link, &log)) {
            t.failure = "reply invalid, disconnected or timed out";
            t.disconnected = 1;
        }
    }
    if (t.failure) {
        log_str(&log, "failed: ");
        log_str(&log, t.failure);
    }
    if (t.disconnected) {
        /* A partial frame or late reply makes this session unsafe to reuse. */
        plat_close(link->sock);
        link->tcp_connected = 0;
    }
    log_flush(&log);
done:
    transfer_release();
}

EXPORT VkResult CALL vkQueueSubmit(VkQueue q, U32 n, const VkSubmitInfo *infos, Handle fence)
{
    VkDevice d = q->device;
    for (U32 i = 0; i < n; i++) {
        const VkSubmitInfo *s = &infos[i];
        const VkTimelineSemaphoreSubmitInfo *t = find_node(s->h.pNext, 1000207003);
        for (U32 j = 0; j < s->commandBufferCount; j++) {
            VkCommandBuffer b = s->pCommandBuffers[j];
            if (!b || b->device != d || b->state != 2) return VK_ERROR_INITIALIZATION_FAILED;
        }
        for (U32 j = 0; j < s->waitSemaphoreCount; j++) {
            Size v = t && j < t->waitSemaphoreValueCount ? t->pWaitSemaphoreValues[j] : 0;
            VkResult r = consume(d, s->pWaitSemaphores[j], v);
            if (r) return r;
        }
        for (U32 j = 0; j < s->signalSemaphoreCount; j++) {
            Size v = t && j < t->signalSemaphoreValueCount ? t->pSignalSemaphoreValues[j] : 0;
            VkResult r = signal_sync(d, s->pSignalSemaphores[j], SEMAPHORE, v);
            if (r) return r;
        }
    }
    remote_submit(d, n, infos, NULL);
    return fence ? signal_sync(d, fence, FENCE, 1) : VK_SUCCESS;
}

EXPORT VkResult CALL vkQueueSubmit2(VkQueue q, U32 n, const VkSubmitInfo2 *infos, Handle fence)
{
    VkDevice d = q->device;
    for (U32 i = 0; i < n; i++) {
        const VkSubmitInfo2 *s = &infos[i];
        for (U32 j = 0; j < s->commandBufferInfoCount; j++) {
            VkCommandBuffer b = s->pCommandBufferInfos[j].commandBuffer;
            if (!b || b->device != d || b->state != 2) return VK_ERROR_INITIALIZATION_FAILED;
        }
        for (U32 j = 0; j < s->waitSemaphoreInfoCount; j++) {
            const VkSemaphoreSubmitInfo *w = &s->pWaitSemaphoreInfos[j];
            VkResult r = consume(d, w->semaphore, w->value);
            if (r) return r;
        }
        for (U32 j = 0; j < s->signalSemaphoreInfoCount; j++) {
            const VkSemaphoreSubmitInfo *sig = &s->pSignalSemaphoreInfos[j];
            VkResult r = signal_sync(d, sig->semaphore, SEMAPHORE, sig->value);
            if (r) return r;
        }
    }
    remote_submit(d, n, NULL, infos);
    return fence ? signal_sync(d, fence, FENCE, 1) : VK_SUCCESS;
}

EXPORT VkResult CALL vkQueueBindSparse(VkQueue q, U32 n, const void *infos, Handle fence)
{
    (void)n; (void)infos;
    return vkQueueSubmit(q, 0, NULL, fence);
}

/* Virtual WSI. No window or GPU access. The surface is a fixed
   1280x1024 virtual display (currentExtent), matching the Mac-side
   presenter premise; formats are BGRA/RGBA 8-bit UNORM and sRGB plus
   10-bit and half-float for HDR swapchain requests, all in sRGB
   nonlinear color space. */
static const VkSurfaceFormatKHR formats[] = {
    {44, 0}, {50, 0}, {37, 0}, {43, 0}, {64, 0}, {97, 0}};
EXPORT U32 CALL vkGetPhysicalDeviceWin32PresentationSupportKHR(VkPhysicalDevice p, U32 family)
{
    return p && family < FAMILY_COUNT;
}
EXPORT VkResult CALL vkGetPhysicalDeviceSurfaceSupportKHR(VkPhysicalDevice p, U32 family, Handle id,
    U32 *out)
{
    if (!lookup(NULL, id, SURFACE)) return VK_ERROR_INITIALIZATION_FAILED;
    *out = vkGetPhysicalDeviceWin32PresentationSupportKHR(p, family);
    return VK_SUCCESS;
}
EXPORT VkResult CALL vkGetPhysicalDeviceSurfaceCapabilitiesKHR(VkPhysicalDevice p, Handle id,
    VkSurfaceCapabilitiesKHR *out)
{
    (void)p;
    if (!lookup(NULL, id, SURFACE)) return VK_ERROR_INITIALIZATION_FAILED;
    /* min 2 / max 8 images, identity transform, opaque alpha only.
       Usage: transfer src/dst, sampled, storage, color attachment,
       so DXVK's color-attachment + transfer-dst swapchain and UAV
       backbuffer requests are not rejected at creation. */
    *out = (VkSurfaceCapabilitiesKHR){2, MAX_IMAGES, {1280,1024}, {1,1}, {16384,16384},
                                      1, 1, 1, 1, 0x1f};
    return VK_SUCCESS;
}
EXPORT VkResult CALL vkGetPhysicalDeviceSurfaceCapabilities2KHR(VkPhysicalDevice p,
    const ObjectInfo *info, VkSurfaceCapabilities2KHR *out)
{
    VkResult result = vkGetPhysicalDeviceSurfaceCapabilitiesKHR(p, info->object, &out->caps);
    if (result) return result;
    for (Chain *node = (Chain *)out->h.pNext; node; node = node->pNext) {
        /* Present-id/wait are declared and presentation completes
           synchronously, so both are supported on this surface.
           Present-mode compatibility lists the virtual modes;
           present scaling is not supported (zeroed). */
        if (node->sType == 1000479000 || node->sType == 1000480000) {
            zero_node(node, 24);
            put_u32((unsigned char *)node, 16, 1);
        } else if (node->sType == 1000274002) {
            static const uint32_t modes[] = {2, 3, 1, 0};
            uint32_t capacity;
            uint32_t *dst;
            memcpy(&capacity, (unsigned char *)node + 16, 4);
            memcpy(&dst, (unsigned char *)node + 24, sizeof dst);
            if (dst && capacity) {
                uint32_t n = capacity < 4 ? capacity : 4;
                memcpy(dst, modes, n * 4);
            }
            put_u32((unsigned char *)node, 16, 4);
        } else if (node->sType == 1000208008)
            zero_node(node, 32);
    }
    return result;
}
EXPORT VkResult CALL vkGetPhysicalDeviceSurfaceFormatsKHR(VkPhysicalDevice p, Handle id, U32 *n,
    VkSurfaceFormatKHR *out)
{
    (void)p;
    if (!lookup(NULL, id, SURFACE)) return VK_ERROR_INITIALIZATION_FAILED;
    return enumerate(n, out, formats, LENGTH(formats), sizeof *out);
}
EXPORT VkResult CALL vkGetPhysicalDeviceSurfaceFormats2KHR(VkPhysicalDevice p, const ObjectInfo *info,
    U32 *n, VkSurfaceFormat2KHR *out)
{
    (void)p;
    if (!lookup(NULL, info->object, SURFACE)) return VK_ERROR_INITIALIZATION_FAILED;
    if (!out || *n > LENGTH(formats)) *n = LENGTH(formats);
    if (out) for (U32 i = 0; i < *n; i++) out[i].format = formats[i];
    return *n < LENGTH(formats) ? VK_INCOMPLETE : VK_SUCCESS;
}
EXPORT VkResult CALL vkGetPhysicalDeviceSurfacePresentModesKHR(VkPhysicalDevice p, Handle id, U32 *n,
    U32 *out)
{
    (void)p;
    static const U32 modes[] = {2, 3, 1, 0}; /* FIFO, FIFO_RELAXED, MAILBOX, IMMEDIATE */
    if (!lookup(NULL, id, SURFACE)) return VK_ERROR_INITIALIZATION_FAILED;
    return enumerate(n, out, modes, LENGTH(modes), sizeof *out);
}

EXPORT VkResult CALL vkCreateSwapchainKHR(VkDevice d, const VkSwapchainCreateInfoKHR *ci,
    const VkAllocationCallbacks *alloc, Handle *out)
{
    (void)alloc;
    Slot *old = lookup(d, ci->oldSwapchain, SWAPCHAIN);
    if (!lookup(NULL, ci->surface, SURFACE) || ci->minImageCount > MAX_IMAGES ||
        (ci->oldSwapchain && !old)) return VK_ERROR_INITIALIZATION_FAILED;
    VkResult r = create(d, SWAPCHAIN, out);
    if (r) return r;
    Slot *s = lookup(d, *out, SWAPCHAIN);
    s->size = ci->minImageCount < 2 ? 2 : ci->minImageCount;
    r = allocate_many(d, IMAGE, *out, (U32)s->size, s->data.swap.images);
    if (r) { release(s); *out = 0; return r; }
    for (U32 i = 0; i < s->size; i++)
        lookup(d, s->data.swap.images[i], IMAGE)->size =
            (Size)ci->imageExtent.width * ci->imageExtent.height * 4;
    if (old) old->data.swap.retired = 1;
    return VK_SUCCESS;
}

EXPORT void CALL vkDestroySwapchainKHR(VkDevice d, Handle id, const VkAllocationCallbacks *alloc)
{
    (void)alloc;
    Slot *s = lookup(d, id, SWAPCHAIN);
    if (!s) return;
    for (U32 i = 0; i < s->size; i++) release(lookup(d, s->data.swap.images[i], IMAGE));
    release(s);
}
EXPORT VkResult CALL vkGetSwapchainImagesKHR(VkDevice d, Handle id, U32 *n, Handle *out)
{
    Slot *s = lookup(d, id, SWAPCHAIN);
    if (!s) return VK_ERROR_INITIALIZATION_FAILED;
    return enumerate(n, out, s->data.swap.images, (U32)s->size, sizeof *out);
}
EXPORT VkResult CALL vkAcquireNextImageKHR(VkDevice d, Handle id, Size timeout, Handle sem,
    Handle fence, U32 *out)
{
    Slot *s = lookup(d, id, SWAPCHAIN);
    if (!s || s->data.swap.retired || (sem && !lookup(d, sem, SEMAPHORE)) ||
        (fence && !lookup(d, fence, FENCE))) return VK_ERROR_INITIALIZATION_FAILED;
    for (U32 i = 0; i < s->size; i++) {
        U32 index = s->data.swap.next++ % (U32)s->size;
        if (s->data.swap.acquired & (1u << index)) continue;
        if (sem) signal_sync(d, sem, SEMAPHORE, 1);
        if (fence) signal_sync(d, fence, FENCE, 1);
        s->data.swap.acquired |= 1u << index;
        *out = index;
        return VK_SUCCESS;
    }
    return timeout ? VK_TIMEOUT : VK_NOT_READY;
}
EXPORT VkResult CALL vkAcquireNextImage2KHR(VkDevice d, const VkAcquireNextImageInfoKHR *ci, U32 *out)
{
    return vkAcquireNextImageKHR(d, ci->swapchain, ci->timeout, ci->semaphore, ci->fence, out);
}
EXPORT VkResult CALL vkQueuePresentKHR(VkQueue q, const VkPresentInfoKHR *info)
{
    for (U32 i = 0; i < info->waitSemaphoreCount; i++) {
        VkResult r = consume(q->device, info->pWaitSemaphores[i], 0);
        if (r) return r;
    }
    /* Synchronous presentation needs no tracking for present IDs
       (VkPresentIdKHR 1000294000 / VkPresentId2KHR 1000479001). */
    typedef struct { Header h; U32 swapchainCount; const Handle *pFences; } PresentFences;
    const PresentFences *fences = find_node(info->h.pNext, 1000275001);
    VkResult result = VK_SUCCESS;
    for (U32 i = 0; i < info->swapchainCount; i++) {
        Slot *s = lookup(q->device, info->pSwapchains[i], SWAPCHAIN);
        U32 index = info->pImageIndices[i];
        VkResult r = VK_SUCCESS;
        if (!s || index >= s->size || !(s->data.swap.acquired & (1u << index)))
            result = r = VK_ERROR_INITIALIZATION_FAILED;
        else {
            s->data.swap.acquired &= ~(1u << index);
            if (fences && i < fences->swapchainCount && fences->pFences[i])
                signal_sync(q->device, fences->pFences[i], FENCE, 1);
        }
        if (info->pResults) info->pResults[i] = r;
    }
    return result;
}

static void clear_command(VkCommandBuffer b)
{
    b->wire_used = b->wire_error = 0;
    b->state = b->count = b->used = b->overflow = 0;
}
EXPORT VkResult CALL vkResetCommandPool(VkDevice d, Handle pool, U32 flags)
{
    (void)flags;
    if (!lookup(d, pool, COMMAND_POOL)) return VK_ERROR_INITIALIZATION_FAILED;
    for (unsigned i = 0; i < LENGTH(commands); i++)
        if (commands[i].device == d && commands[i].pool == pool) clear_command(&commands[i]);
    return VK_SUCCESS;
}
EXPORT void CALL vkDestroyCommandPool(VkDevice d, Handle pool, const VkAllocationCallbacks *alloc)
{
    (void)alloc;
    for (unsigned i = 0; i < LENGTH(commands); i++)
        if (commands[i].device == d && commands[i].pool == pool) commands[i].device = NULL;
    release(lookup(d, pool, COMMAND_POOL));
}
EXPORT void CALL vkFreeCommandBuffers(VkDevice d, Handle pool, U32 n, const VkCommandBuffer *buffers)
{
    for (U32 i = 0; i < n; i++) {
        VkCommandBuffer b = buffers[i];
        if (b && b->device == d && b->pool == pool) b->device = NULL;
    }
}
EXPORT VkResult CALL vkAllocateCommandBuffers(VkDevice d, const VkCommandBufferAllocateInfo *ci,
    VkCommandBuffer *out)
{
    if (!lookup(d, ci->commandPool, COMMAND_POOL)) return VK_ERROR_INITIALIZATION_FAILED;
    U32 n = 0;
    for (unsigned i = 0; i < LENGTH(commands) && n < ci->commandBufferCount; i++) {
        VkCommandBuffer b = &commands[i];
        if (b->device) continue;
        clear_command(b);
        b->dispatch = ICD_LOADER_MAGIC;
        b->device = d;
        b->pool = ci->commandPool;
        out[n++] = b;
    }
    if (n == ci->commandBufferCount) return VK_SUCCESS;
    vkFreeCommandBuffers(d, ci->commandPool, n, out);
    memset(out, 0, ci->commandBufferCount * sizeof *out);
    return VK_ERROR_OUT_OF_DEVICE_MEMORY;
}
EXPORT VkResult CALL vkResetCommandBuffer(VkCommandBuffer b, U32 flags)
{
    (void)flags;
    if (!b || !b->device) return VK_ERROR_INITIALIZATION_FAILED;
    clear_command(b);
    return VK_SUCCESS;
}
EXPORT VkResult CALL vkBeginCommandBuffer(VkCommandBuffer b, const void *info)
{
    (void)info;
    if (!b || !b->device || b->state == 1) return VK_ERROR_INITIALIZATION_FAILED;
    clear_command(b);
    b->state = 1;
    return VK_SUCCESS;
}
EXPORT VkResult CALL vkEndCommandBuffer(VkCommandBuffer b)
{
    if (!b || !b->device || b->state != 1) return VK_ERROR_INITIALIZATION_FAILED;
    b->state = b->overflow ? 0 : 2;
    return b->overflow ? VK_ERROR_OUT_OF_DEVICE_MEMORY : VK_SUCCESS;
}
EXPORT U32 CALL m2rg_icd_debug_command_count(VkCommandBuffer b)
{
    return b && b->device ? b->count : 0;
}
EXPORT U32 CALL m2rg_icd_debug_recorded_bytes(VkCommandBuffer b)
{
    return b && b->device ? b->used : 0;
}

/* A record is committed only when every part fits. All payloads are
   local ABI snapshots, not wire data. Never follow saved pointers. */
typedef struct { const void *ptr; Size count; U32 stride; } Part;
#define ARG(x) { &(x), 1, sizeof(x) }
#define ARRAY(p,n,stride) { (p), (n), (stride) }
#define OPTIONAL(p,n,stride) ARRAY(p, (p) ? (n) : 0, stride)
#define RECORD(op,...) do { \
    const Part parts[] = {__VA_ARGS__}; \
    record(b, op, parts, LENGTH(parts)); \
} while (0)
static int append_record(unsigned char *dst, U32 capacity, U32 *used, U32 op,
                         const Part *parts, U32 n)
{
    U32 pos = *used + 8;
    if (pos > capacity) return 0;
    for (U32 i = 0; i < n; i++) {
        const Part *p = &parts[i];
        if (!p->count) continue;
        if (!p->ptr || p->count > (capacity - pos) / p->stride) return 0;
        U32 bytes = (U32)p->count * p->stride;
        memcpy(dst + pos, p->ptr, bytes);
        pos += bytes;
    }
    U32 header[] = {op, pos - *used - 8};
    memcpy(dst + *used, header, 8);
    *used = pos;
    return 1;
}
static void record(VkCommandBuffer b, U32 op, const Part *parts, U32 n)
{
    if (!b || !b->device || b->state != 1 || b->overflow) return;
    if (!append_record(b->bytes, sizeof b->bytes, &b->used, op, parts, n)) b->overflow = 1;
    else b->count++;
}

/* Our x64 targets are little endian. Only pass fixed-width scalars and
   tightly packed scalar arrays here, never ABI headers or pointers. */
#if defined(__BYTE_ORDER__) && __BYTE_ORDER__ != __ORDER_LITTLE_ENDIAN__
#error VK_SUBMIT requires a little-endian target
#endif
#define WIRE(op,...) do { \
    const Part fields[] = {__VA_ARGS__}; \
    wire_record(b, op, fields, LENGTH(fields)); \
} while (0)
static void wire_record(VkCommandBuffer b, U32 op, const Part *parts, U32 n)
{
    if (!b || !b->device || b->state != 1 || b->overflow || b->wire_error) return;
    if (!append_record(b->wire, sizeof b->wire, &b->wire_used, op, parts, n)) b->wire_error = 1;
}

static unsigned char *wire_attachment(unsigned char *dst, const VkRenderingAttachmentInfo *a)
{
    memcpy(dst, &a->imageView, 8);
    memcpy(dst + 8, &a->imageLayout, 4);
    memcpy(dst + 12, &a->resolveMode, 4);
    memcpy(dst + 16, &a->resolveImageView, 8);
    memcpy(dst + 24, &a->resolveImageLayout, 4);
    memcpy(dst + 28, &a->loadOp, 4);
    memcpy(dst + 32, &a->storeOp, 4);
    memcpy(dst + 36, a->clearValue, 16);
    return dst + 52;
}

static void wire_rendering(VkCommandBuffer b, const VkRenderingInfo *info)
{
    if (!b || b->state != 1 || b->overflow || b->wire_error) return;
    U32 start = b->wire_used;
    WIRE(13, ARG(info->renderArea), ARG(info->layerCount), ARG(info->viewMask),
         ARG(info->colorAttachmentCount));
    Size count = (Size)info->colorAttachmentCount + !!info->pDepthAttachment + !!info->pStencilAttachment;
    if (b->wire_error || 2 + 52 * count > sizeof b->wire - b->wire_used) {
        b->wire_error = 1;
        return;
    }
    unsigned char *dst = b->wire + b->wire_used;
    for (U32 i = 0; i < info->colorAttachmentCount; ++i)
        dst = wire_attachment(dst, info->pColorAttachments + i);
    *dst++ = !!info->pDepthAttachment;
    *dst++ = !!info->pStencilAttachment;
    if (info->pDepthAttachment) dst = wire_attachment(dst, info->pDepthAttachment);
    if (info->pStencilAttachment) dst = wire_attachment(dst, info->pStencilAttachment);
    b->wire_used = (U32)(dst - b->wire);
    U32 len = b->wire_used - start - 8;
    memcpy(b->wire + start + 4, &len, 4);
}

#define DEPENDENCY(p) ARG(*(p)), \
    ARRAY((p)->pMemoryBarriers, (p)->memoryBarrierCount, 48), \
    ARRAY((p)->pBufferMemoryBarriers, (p)->bufferMemoryBarrierCount, 80), \
    ARRAY((p)->pImageMemoryBarriers, (p)->imageMemoryBarrierCount, 96)

EXPORT void CALL vkFreeMemory(VkDevice d, Handle id, const VkAllocationCallbacks *alloc)
{
    (void)alloc;
    release(lookup(d, id, MEMORY));
}

EXPORT VkResult CALL vkCreateBuffer(VkDevice d, const VkBufferCreateInfo *ci,
    const VkAllocationCallbacks *alloc, Handle *out)
{
    (void)alloc;
    VkResult r = resource(d, BUFFER, ci->size, out);
    if (!r) lookup(d, *out, BUFFER)->data.buffer.length = ci->size;
    return r;
}

EXPORT void CALL vkDestroyBuffer(VkDevice d, Handle id, const VkAllocationCallbacks *alloc)
{
    (void)alloc;
    release(lookup(d, id, BUFFER));
}

EXPORT VkResult CALL vkCreateImage(VkDevice d, const VkImageCreateInfo *ci,
    const VkAllocationCallbacks *alloc, Handle *out)
{
    (void)alloc;
    VkResult r = resource(d, IMAGE, image_size(ci), out);
    if (!r && ci) {
        Slot *s = lookup(d, *out, IMAGE);
        s->data.image.width = ci->extent.width;
        s->data.image.height = ci->extent.height;
        s->data.image.depth = ci->extent.depth;
        s->data.image.format = ci->format;
        s->data.image.mips = ci->mipLevels;
        s->data.image.layers = ci->arrayLayers;
        s->data.image.samples = ci->samples;
        s->data.image.usage = ci->usage;
        s->data.image.dirty = 1;
    }
    return r;
}

EXPORT void CALL vkDestroyImage(VkDevice d, Handle id, const VkAllocationCallbacks *alloc)
{
    (void)alloc;
    release(lookup(d, id, IMAGE));
}

EXPORT VkResult CALL vkCreateBufferView(VkDevice d, const VkBufferViewCreateInfo *ci,
    const VkAllocationCallbacks *alloc, Handle *out)
{
    (void)alloc;
    if (!ci || !lookup(d, ci->buffer, BUFFER)) return VK_ERROR_INITIALIZATION_FAILED;
    VkResult r = create(d, BUFFER_VIEW, out);
    if (!r) {
        Slot *s = lookup(d, *out, BUFFER_VIEW);
        s->parent = ci->buffer;
        s->data.bufview.format = ci->format;
        s->data.bufview.offset = ci->offset;
        s->data.bufview.range = ci->range;
    }
    return r;
}

EXPORT void CALL vkDestroyBufferView(VkDevice d, Handle id, const VkAllocationCallbacks *alloc)
{
    (void)alloc;
    release(lookup(d, id, BUFFER_VIEW));
}

EXPORT VkResult CALL vkCreateImageView(VkDevice d, const VkImageViewCreateInfo *ci,
    const VkAllocationCallbacks *alloc, Handle *out)
{
    (void)alloc;
    if (!ci || !lookup(d, ci->image, IMAGE)) return VK_ERROR_INITIALIZATION_FAILED;
    VkResult r = create(d, IMAGE_VIEW, out);
    if (!r) {
        Slot *s = lookup(d, *out, IMAGE_VIEW);
        s->parent = ci->image;
        s->data.view.format = ci->format;
        s->data.view.aspect = ci->subresourceRange[0];
        s->data.view.base_mip = ci->subresourceRange[1];
        s->data.view.base_layer = ci->subresourceRange[3];
    }
    return r;
}

EXPORT void CALL vkDestroyImageView(VkDevice d, Handle id, const VkAllocationCallbacks *alloc)
{
    (void)alloc;
    release(lookup(d, id, IMAGE_VIEW));
}

EXPORT VkResult CALL vkCreateSampler(VkDevice d, const void *ci, const VkAllocationCallbacks *alloc,
    Handle *out)
{
    /* VkSamplerCreateInfo prefix through the address modes. The
       receiver sampler is fixed nearest/clamp for now; these fields
       are recorded for a future transfer, not yet sent. */
    typedef struct {
        Header h; U32 flags, mag, min, mip, addr_u, addr_v, addr_w;
    } SamplerInfo;
    (void)alloc;
    VkResult r = create(d, SAMPLER, out);
    if (!r && ci) {
        const SamplerInfo *info = ci;
        Slot *s = lookup(d, *out, SAMPLER);
        s->data.sampler.mag = info->mag;
        s->data.sampler.min = info->min;
        s->data.sampler.mip = info->mip;
        s->data.sampler.addr_u = info->addr_u;
        s->data.sampler.addr_v = info->addr_v;
        s->data.sampler.addr_w = info->addr_w;
    }
    return r;
}

EXPORT void CALL vkDestroySampler(VkDevice d, Handle id, const VkAllocationCallbacks *alloc)
{
    (void)alloc;
    release(lookup(d, id, SAMPLER));
}

EXPORT VkResult CALL vkCreateDescriptorSetLayout(VkDevice d, const void *ci,
    const VkAllocationCallbacks *alloc, Handle *out)
{
    /* VkDescriptorSetLayoutCreateInfo + VkDescriptorSetLayoutBinding. */
    typedef struct { U32 binding, type, count, stage; const Handle *samplers; } Binding;
    typedef struct { Header h; U32 flags, count; const Binding *bindings; } LayoutInfo;
    _Static_assert(sizeof(Binding) == 24, "descriptor binding ABI");
    (void)alloc;
    VkResult r = create(d, SET_LAYOUT, out);
    if (!r && ci) {
        const LayoutInfo *info = ci;
        Slot *s = lookup(d, *out, SET_LAYOUT);
        for (U32 i = 0; info->bindings && i < info->count; i++) {
            const Binding *b = info->bindings + i;
            DescEntry *e = desc_upsert(&s->data.desc.head, &s->data.desc.count,
                                       b->binding, 0);
            if (!e) break;
            U32 next = e->next;
            *e = (DescEntry){.binding = b->binding, .type = b->type,
                             .stage = b->stage, .count = b->count,
                             .sampler = b->samplers && b->count ? b->samplers[0] : 0,
                             .next = next};
        }
    }
    return r;
}

EXPORT void CALL vkDestroyDescriptorSetLayout(VkDevice d, Handle id,
    const VkAllocationCallbacks *alloc)
{
    (void)alloc;
    release(lookup(d, id, SET_LAYOUT));
}

EXPORT VkResult CALL vkCreateDescriptorPool(VkDevice d, const VkDescriptorPoolCreateInfo *ci,
    const VkAllocationCallbacks *alloc, Handle *out)
{
    (void)alloc;
    VkResult r = create(d, DESCRIPTOR_POOL, out);
    if (!r && ci) {
        Slot *s = lookup(d, *out, DESCRIPTOR_POOL);
        s->size = ci->maxSets;
        const U32 *sizes = ci->pPoolSizes; /* VkDescriptorPoolSize pairs */
        for (U32 i = 0; sizes && i < ci->poolSizeCount; i++)
            if (sizes[2 * i] < LENGTH(s->data.pool.type_counts))
                s->data.pool.type_counts[sizes[2 * i]] += sizes[2 * i + 1];
    }
    return r;
}

EXPORT void CALL vkDestroyDescriptorPool(VkDevice d, Handle id, const VkAllocationCallbacks *alloc)
{
    (void)alloc;
    vkResetDescriptorPool(d, id, 0);
    release(lookup(d, id, DESCRIPTOR_POOL));
}

EXPORT VkResult CALL vkCreatePipelineLayout(VkDevice d, const void *ci,
    const VkAllocationCallbacks *alloc, Handle *out)
{
    /* VkPipelineLayoutCreateInfo; first 8 sets kept (measured M2
       maxBoundDescriptorSets), total records the declared count. */
    typedef struct { U32 stage, offset, size; } PushRange;
    typedef struct {
        Header h; U32 flags, count; const Handle *sets;
        U32 push_count; const PushRange *push;
    } LayoutInfo;
    (void)alloc;
    VkResult r = create(d, PIPELINE_LAYOUT, out);
    if (!r && ci) {
        const LayoutInfo *info = ci;
        Slot *s = lookup(d, *out, PIPELINE_LAYOUT);
        s->data.pipe_layout.total = info->count;
        s->data.pipe_layout.count =
            info->count < LENGTH(s->data.pipe_layout.sets)
                ? info->count : LENGTH(s->data.pipe_layout.sets);
        for (U32 i = 0; info->sets && i < s->data.pipe_layout.count; i++)
            s->data.pipe_layout.sets[i] = info->sets[i];
        s->data.pipe_layout.push_count =
            info->push_count < LENGTH(s->data.pipe_layout.push)
                ? info->push_count : LENGTH(s->data.pipe_layout.push);
        for (U32 i = 0; info->push && i < s->data.pipe_layout.push_count; i++) {
            s->data.pipe_layout.push[i].stage = info->push[i].stage;
            s->data.pipe_layout.push[i].offset = info->push[i].offset;
            s->data.pipe_layout.push[i].size = info->push[i].size;
        }
    }
    return r;
}

EXPORT void CALL vkDestroyPipelineLayout(VkDevice d, Handle id, const VkAllocationCallbacks *alloc)
{
    (void)alloc;
    release(lookup(d, id, PIPELINE_LAYOUT));
}

EXPORT void CALL vkDestroyShaderModule(VkDevice d, Handle id, const VkAllocationCallbacks *alloc)
{
    (void)alloc;
    release(lookup(d, id, SHADER));
}

EXPORT void CALL vkDestroyPipeline(VkDevice d, Handle id, const VkAllocationCallbacks *alloc)
{
    (void)alloc;
    release(lookup(d, id, PIPELINE));
}

EXPORT VkResult CALL vkCreatePipelineCache(VkDevice d, const void *ci,
    const VkAllocationCallbacks *alloc, Handle *out)
{
    (void)alloc;
    (void)ci;
    return create(d, CACHE, out);
}

EXPORT void CALL vkDestroyPipelineCache(VkDevice d, Handle id, const VkAllocationCallbacks *alloc)
{
    (void)alloc;
    release(lookup(d, id, CACHE));
}

static int depth_format(U32 format)
{
    /* D16, X8_D24, D32, D16S8, D24S8, D32S8 (not S8 alone). */
    return format == 124 || format == 125 || format == 126 ||
           format == 128 || format == 129 || format == 130;
}

EXPORT VkResult CALL vkCreateRenderPass(VkDevice d, const void *ci, const VkAllocationCallbacks *alloc,
    Handle *out)
{
    /* VkRenderPassCreateInfo (sType 38) and VkRenderPassCreateInfo2
       (sType 1000109000, forwarded by vkCreateRenderPass2). Only the
       attachment formats are read: a depth-format attachment is the
       evidence for the pipeline DEPTH flag. */
    typedef struct { U32 flags, format, rest[7]; } Attachment;
    typedef struct { Header h; U32 flags, format, rest[7]; } Attachment2;
    typedef struct {
        Header h; U32 flags, count; const Attachment *attachments;
    } PassInfo;
    typedef struct {
        Header h; U32 flags, count; const Attachment2 *attachments;
    } PassInfo2;
    _Static_assert(sizeof(Attachment) == 36 && sizeof(Attachment2) == 56,
                   "attachment ABI");
    (void)alloc;
    VkResult r = create(d, RENDER_PASS, out);
    if (!r && ci) {
        Slot *s = lookup(d, *out, RENDER_PASS);
        const Header *h = ci;
        if (h->sType == 1000109000) {
            const PassInfo2 *info = ci;
            s->data.renderpass.attachments = info->count;
            for (U32 i = 0; info->attachments && i < info->count; i++)
                if (depth_format(info->attachments[i].format))
                    s->data.renderpass.depth_format = info->attachments[i].format;
        } else {
            const PassInfo *info = ci;
            s->data.renderpass.attachments = info->count;
            for (U32 i = 0; info->attachments && i < info->count; i++)
                if (depth_format(info->attachments[i].format))
                    s->data.renderpass.depth_format = info->attachments[i].format;
        }
    }
    return r;
}

EXPORT void CALL vkDestroyRenderPass(VkDevice d, Handle id, const VkAllocationCallbacks *alloc)
{
    (void)alloc;
    release(lookup(d, id, RENDER_PASS));
}

EXPORT VkResult CALL vkCreateFramebuffer(VkDevice d, const void *ci,
    const VkAllocationCallbacks *alloc, Handle *out)
{
    (void)alloc;
    (void)ci;
    return create(d, FRAMEBUFFER, out);
}

EXPORT void CALL vkDestroyFramebuffer(VkDevice d, Handle id, const VkAllocationCallbacks *alloc)
{
    (void)alloc;
    release(lookup(d, id, FRAMEBUFFER));
}

EXPORT VkResult CALL vkCreateQueryPool(VkDevice d, const void *ci, const VkAllocationCallbacks *alloc,
    Handle *out)
{
    (void)alloc;
    (void)ci;
    return create(d, QUERY, out);
}

EXPORT void CALL vkDestroyQueryPool(VkDevice d, Handle id, const VkAllocationCallbacks *alloc)
{
    (void)alloc;
    release(lookup(d, id, QUERY));
}

EXPORT VkResult CALL vkCreateCommandPool(VkDevice d, const void *ci,
    const VkAllocationCallbacks *alloc, Handle *out)
{
    (void)alloc;
    (void)ci;
    return create(d, COMMAND_POOL, out);
}

EXPORT VkResult CALL vkCreateFence(VkDevice d, const VkFenceCreateInfo *ci,
    const VkAllocationCallbacks *alloc, Handle *out)
{
    (void)alloc;
    VkResult r = create(d, FENCE, out);
    if (!r) lookup(d, *out, FENCE)->value = ci && (ci->flags & 1);
    return r;
}

EXPORT void CALL vkDestroyFence(VkDevice d, Handle id, const VkAllocationCallbacks *alloc)
{
    (void)alloc;
    release(lookup(d, id, FENCE));
}

EXPORT void CALL vkDestroySemaphore(VkDevice d, Handle id, const VkAllocationCallbacks *alloc)
{
    (void)alloc;
    release(lookup(d, id, SEMAPHORE));
}

EXPORT VkResult CALL vkCreateEvent(VkDevice d, const void *ci, const VkAllocationCallbacks *alloc,
    Handle *out)
{
    (void)alloc;
    (void)ci;
    return create(d, EVENT, out);
}

EXPORT void CALL vkDestroyEvent(VkDevice d, Handle id, const VkAllocationCallbacks *alloc)
{
    (void)alloc;
    release(lookup(d, id, EVENT));
}

EXPORT VkResult CALL vkCreateWin32SurfaceKHR(VkInstance d, const void *ci,
    const VkAllocationCallbacks *alloc, Handle *out)
{
    (void)alloc;
    (void)ci;
    return create(d, SURFACE, out);
}

EXPORT void CALL vkDestroySurfaceKHR(VkInstance d, Handle id, const VkAllocationCallbacks *alloc)
{
    (void)alloc;
    release(lookup(d, id, SURFACE));
}

EXPORT VkResult CALL vkCreateDebugUtilsMessengerEXT(VkInstance d, const void *ci,
    const VkAllocationCallbacks *alloc, Handle *out)
{
    (void)alloc;
    (void)ci;
    return create(d, MESSENGER, out);
}

EXPORT void CALL vkDestroyDebugUtilsMessengerEXT(VkInstance d, Handle id,
    const VkAllocationCallbacks *alloc)
{
    (void)alloc;
    release(lookup(d, id, MESSENGER));
}

EXPORT VkResult CALL vkCreateDescriptorUpdateTemplate(VkDevice d, const void *ci,
    const VkAllocationCallbacks *alloc, Handle *out)
{
    /* VkDescriptorUpdateTemplateCreateInfo + entries; entry offset/
       stride are kept in the DescEntry offset/range fields. */
    typedef struct {
        U32 binding, element, count, type;
        Size offset, stride;
    } TemplateEntry;
    typedef struct {
        Header h; U32 flags, count; const TemplateEntry *entries;
        Handle set_layout; U32 bind_point; Handle pipe_layout; U32 set;
    } TemplateInfo;
    _Static_assert(sizeof(TemplateEntry) == 32, "template entry ABI");
    (void)alloc;
    VkResult r = create(d, UPDATE_TEMPLATE, out);
    if (!r && ci) {
        const TemplateInfo *info = ci;
        Slot *s = lookup(d, *out, UPDATE_TEMPLATE);
        s->parent = info->set_layout;
        for (U32 i = 0; info->entries && i < info->count; i++) {
            const TemplateEntry *t = info->entries + i;
            U32 at = desc_alloc(); /* append: entries may share a binding */
            if (!at) break;
            desc_pool[at - 1] = (DescEntry){
                .binding = t->binding, .type = t->type,
                .element = t->element, .count = t->count,
                .offset = t->offset, .range = t->stride,
                .next = s->data.desc.head};
            s->data.desc.head = at;
            s->data.desc.count++;
        }
    }
    return r;
}

EXPORT void CALL vkDestroyDescriptorUpdateTemplate(VkDevice d, Handle id,
    const VkAllocationCallbacks *alloc)
{
    (void)alloc;
    release(lookup(d, id, UPDATE_TEMPLATE));
}

EXPORT void CALL vkGetBufferMemoryRequirements(VkDevice d, Handle id, VkMemoryRequirements *out)
{
    Slot *s = lookup(d, id, BUFFER);
    *out = requirements(s ? s->size : 0);
}

EXPORT void CALL vkGetBufferMemoryRequirements2(VkDevice d, const ObjectInfo *info,
    VkMemoryRequirements2 *out)
{
    vkGetBufferMemoryRequirements(d, info->object, &out->memoryRequirements);
}

EXPORT void CALL vkGetDeviceBufferMemoryRequirements(VkDevice d,
    const VkDeviceBufferMemoryRequirements *info, VkMemoryRequirements2 *out)
{
    (void)d;
    out->memoryRequirements = requirements(info->pCreateInfo->size);
}

EXPORT VkResult CALL vkBindBufferMemory(VkDevice d, Handle id, Handle mem, Size offset)
{
    return bind_memory(d, BUFFER, id, mem, offset);
}

EXPORT VkResult CALL vkBindBufferMemory2(VkDevice d, U32 n, const BindInfo *infos)
{
    return bind_many(d, BUFFER, n, infos);
}

EXPORT void CALL vkGetImageMemoryRequirements(VkDevice d, Handle id, VkMemoryRequirements *out)
{
    Slot *s = lookup(d, id, IMAGE);
    *out = requirements(s ? s->size : 0);
}

EXPORT void CALL vkGetImageMemoryRequirements2(VkDevice d, const ObjectInfo *info,
    VkMemoryRequirements2 *out)
{
    vkGetImageMemoryRequirements(d, info->object, &out->memoryRequirements);
}

EXPORT void CALL vkGetDeviceImageMemoryRequirements(VkDevice d,
    const VkDeviceImageMemoryRequirements *info, VkMemoryRequirements2 *out)
{
    (void)d;
    out->memoryRequirements = requirements(image_size(info->pCreateInfo));
}

EXPORT VkResult CALL vkBindImageMemory(VkDevice d, Handle id, Handle mem, Size offset)
{
    return bind_memory(d, IMAGE, id, mem, offset);
}

EXPORT VkResult CALL vkBindImageMemory2(VkDevice d, U32 n, const BindInfo *infos)
{
    return bind_many(d, IMAGE, n, infos);
}

/* VK_EXT_pipeline_creation_feedback is declared (measured), so a
   chained VkPipelineCreationFeedbackCreateInfo must be answered:
   valid bit set, zero duration (creation is a local allocation;
   real compile time happens on the Mac and is not measured here). */
static void pipeline_feedback(const void *chain)
{
    typedef struct { Header h; void *feedback; U32 stage_count; void *stages; } Info;
    const Info *info = find_node(chain, 1000192000);
    if (!info) return;
    if (info->feedback) {
        put_u32(info->feedback, 0, 1);   /* VALID bit */
        put_u64(info->feedback, 8, 0);   /* duration */
    }
    for (U32 i = 0; info->stages && i < info->stage_count; i++) {
        unsigned char *stage = (unsigned char *)info->stages + i * 16;
        put_u32(stage, 0, 1);
        put_u64(stage, 8, 0);
    }
}

EXPORT VkResult CALL vkCreateGraphicsPipelines(VkDevice d, Handle cache, U32 n, const void *infos,
    const VkAllocationCallbacks *alloc, Handle *out)
{
    /* x64 Vulkan ABI (VkGraphicsPipelineCreateInfo). */
    typedef struct { Header h; U32 flags, stage; Handle module; const void *name, *spec; } Stage;
    typedef struct { U32 binding, stride, rate; } Binding;
    typedef struct { Header h; U32 flags, count; const Binding *bindings; } VertexInput;
    typedef struct { Header h; U32 flags, depth_test, depth_write; } DepthStencil;
    typedef struct {
        Header h; U32 flags, count; const Stage *stages; const VertexInput *input;
        const void *assembly, *tessellation, *viewport, *rasterization, *multisample;
        const DepthStencil *depth_stencil;
        const void *blend, *dynamic;
        Handle layout, render_pass;
        U32 subpass;
        Handle base_pipeline;
        int32_t base_index;
    } Graphics;
    _Static_assert(sizeof(Graphics) == 144 && sizeof(Stage) == 48 &&
                   offsetof(Graphics, layout) == 104 &&
                   offsetof(Graphics, render_pass) == 112, "graphics ABI");
    (void)alloc;
    if (cache && !lookup(d, cache, CACHE)) return VK_ERROR_INITIALIZATION_FAILED;
    VkResult result = allocate_many(d, PIPELINE, 0, n, out);
    if (result || !infos) return result;
    for (U32 i = 0; i < n; ++i) {
        const Graphics *ci = (const Graphics *)infos + i;
        pipeline_feedback(ci->h.pNext);
        Slot *p = lookup(d, out[i], PIPELINE);
        if (ci->input && ci->input->count && ci->input->bindings)
            p->data.pipeline.stride = ci->input->bindings[0].stride;
        p->data.pipeline.layout = ci->layout;
        /* Derive the receiver's fixed-layout pipeline flags
           (commands.py: TEXTURED=1, UNIFORM_MVP=2, DEPTH=4) from the
           declared interfaces, since the receiver builds exactly one
           descriptor layout: set 0 binding 0 = uniform buffer,
           binding 1 = combined/sampled image. Evidence:
           - UNIFORM_MVP: set 0 layout declares a uniform buffer
             (type 6/8) at binding 0.
           - TEXTURED: set 0 layout declares a combined image sampler
             or sampled image (type 1/2) at binding 1. Storage/input
             images and other bindings do not match the receiver
             shader interface, so they do not set the flag.
           - DEPTH: the render pass has a depth-format attachment, or
             dynamic rendering declares a depth attachment format, or
             depth test is enabled with such an attachment. Depth
             state alone without an attachment is not evidence.
           The receiver vertex layout is pos2 (+z) (+uv2), so a flag
           is dropped when the declared stride cannot carry it
           (textured needs 16, depth 12, both 20); drawing then
           degrades instead of failing pipeline setup. */
        U32 flags = 0;
        Slot *layout = lookup(d, ci->layout, PIPELINE_LAYOUT);
        if (layout && layout->data.pipe_layout.count) {
            Slot *set0 = lookup(d, layout->data.pipe_layout.sets[0], SET_LAYOUT);
            if (set0)
                for (U32 at = set0->data.desc.head; at; at = desc_pool[at - 1].next) {
                    DescEntry *e = &desc_pool[at - 1];
                    if (!e->count) continue;
                    if (e->binding == 0 && (e->type == 6 || e->type == 8))
                        flags |= 2;
                    if (e->binding == 1 && (e->type == 1 || e->type == 2))
                        flags |= 1;
                }
        }
        Slot *pass = lookup(d, ci->render_pass, RENDER_PASS);
        int depth_attachment = pass && pass->data.renderpass.depth_format;
        /* VkPipelineRenderingCreateInfo in the pNext chain. */
        typedef struct {
            Header h; U32 view_mask, color_count; const U32 *colors;
            U32 depth_format, stencil_format;
        } RenderingInfo;
        const RenderingInfo *rendering = find_node(ci->h.pNext, 1000044002);
        if (rendering && depth_format(rendering->depth_format))
            depth_attachment = 1;
        if (depth_attachment &&
            (!ci->depth_stencil || ci->depth_stencil->depth_test))
            flags |= 4;
        U32 stride = p->data.pipeline.stride;
        if (flags & 1 && stride < ((flags & 4) ? 20u : 16u)) flags &= ~4u;
        if (flags & 1 && stride < 16) flags &= ~1u;
        if (flags & 4 && stride < 12) flags &= ~4u;
        p->data.pipeline.flags = flags;
        for (U32 j = 0; ci->stages && j < ci->count; ++j) {
            const Stage *stage = ci->stages + j;
            if (stage->stage != 1 && stage->stage != 16) continue;
            ShaderCopy **dest = stage->stage == 1 ? &p->data.pipeline.vertex : &p->data.pipeline.fragment;
            if (!*dest)
                *dest = retain_stage_shader(d, stage->module, stage->h.pNext);
        }
    }
    return VK_SUCCESS;
}

EXPORT VkResult CALL vkCreateComputePipelines(VkDevice d, Handle cache, U32 n, const void *infos,
    const VkAllocationCallbacks *alloc, Handle *out)
{
    /* x64 Vulkan ABI (VkComputePipelineCreateInfo, 96 bytes):
       header, flags, embedded VkPipelineShaderStageCreateInfo
       (48 bytes at offset 24), layout at 72, base pipeline/index. */
    typedef struct { Header h; U32 flags, stage; Handle module; const char *name; const void *spec; } Stage;
    typedef struct {
        Header h; U32 flags; Stage stage; Handle layout;
        Handle base_pipeline; int32_t base_index;
    } Compute;
    _Static_assert(sizeof(Compute) == 96 && sizeof(Stage) == 48 &&
                   offsetof(Compute, layout) == 72, "compute ABI");
    (void)alloc;
    if (cache && !lookup(d, cache, CACHE)) return VK_ERROR_INITIALIZATION_FAILED;
    VkResult result = allocate_many(d, PIPELINE, 0, n, out);
    if (result || !infos) return result;
    for (U32 i = 0; i < n; i++) {
        const Compute *ci = (const Compute *)infos + i;
        pipeline_feedback(ci->h.pNext);
        Slot *p = lookup(d, out[i], PIPELINE);
        if (!p) continue;
        p->data.pipeline.is_compute = 1;
        p->data.pipeline.layout = ci->layout;
        /* Specialization constants are not transferred; flag it so
           the receiver skips the dispatch instead of running with
           wrong constants. */
        if (ci->stage.spec) p->data.pipeline.compute_flags |= 1;
        p->data.pipeline.compute =
            retain_stage_shader(d, ci->stage.module, ci->stage.h.pNext);
        const char *name = ci->stage.name ? ci->stage.name : "main";
        U32 len = 0;
        while (name[len] && len < sizeof p->data.pipeline.entry - 1) len++;
        memcpy(p->data.pipeline.entry, name, len);
        p->data.pipeline.entry[len] = 0;
    }
    return VK_SUCCESS;
}
EXPORT VkResult CALL vkSetDebugUtilsObjectNameEXT(VkDevice d, const void *info)
{
    (void)d; (void)info;
    return VK_SUCCESS;
}

EXPORT VkResult CALL vkSetDebugUtilsObjectTagEXT(VkDevice d, const void *info)
{
    (void)d; (void)info;
    return VK_SUCCESS;
}

EXPORT void CALL vkSubmitDebugUtilsMessageEXT(VkInstance instance, U32 severity, U32 types,
    const void *data)
{
    (void)instance; (void)severity; (void)types; (void)data;
}

EXPORT void CALL vkQueueBeginDebugUtilsLabelEXT(VkQueue obj, const void *info)
{
    (void)obj; (void)info;
}

EXPORT void CALL vkQueueInsertDebugUtilsLabelEXT(VkQueue obj, const void *info)
{
    (void)obj; (void)info;
}

EXPORT void CALL vkQueueEndDebugUtilsLabelEXT(VkQueue obj)
{
    (void)obj;
}

EXPORT void CALL vkCmdBeginDebugUtilsLabelEXT(VkCommandBuffer obj, const void *info)
{
    (void)obj; (void)info;
}

EXPORT void CALL vkCmdInsertDebugUtilsLabelEXT(VkCommandBuffer obj, const void *info)
{
    (void)obj; (void)info;
}

EXPORT void CALL vkCmdEndDebugUtilsLabelEXT(VkCommandBuffer obj)
{
    (void)obj;
}

EXPORT void CALL vkGetImageSparseMemoryRequirements(VkDevice d, Handle image, U32 *count, void *out)
{
    (void)d; (void)image; (void)out;
    *count = 0;
}

EXPORT void CALL vkGetImageSparseMemoryRequirements2(VkDevice d, const void *image, U32 *count,
    void *out)
{
    (void)d; (void)image; (void)out;
    *count = 0;
}

EXPORT void CALL vkGetRenderAreaGranularity(VkDevice d, Handle pass, VkExtent2D *out)
{
    (void)d; (void)pass;
    *out = (VkExtent2D){1, 1};
}

/* Approximate tightly-packed subresource layout. DXVK queries this
   (maintenance5 form) for directly-mapped images; offset is the sum
   of preceding mip levels, pitches follow the format's texel size.
   Unmeasured placeholder like the rest of the memory model. */
static void subresource_layout(U32 format, U32 width, U32 height, U32 depth,
    U32 layers, U32 mip, Size *out)
{
    int bc = format >= 131 && format <= 146;
    U32 bytes = bc ? ((format <= 134 || format == 139 || format == 140) ? 8 : 16)
        : format >= 9 && format <= 15 ? 1
        : (format >= 16 && format <= 22) || (format >= 70 && format <= 76) ||
          format == 124 ? 2
        : (format >= 91 && format <= 97) || (format >= 101 && format <= 103) ||
          format == 130 ? 8
        : format >= 107 && format <= 109 ? 16 : 4;
    Size offset = 0;
    U32 w = width, h = height, z = depth;
    for (U32 i = 0; i < mip; i++) {
        Size plane = bc ? ((w + 3) / 4) * ((h + 3) / 4) : (Size)w * h;
        offset += plane * z * bytes * layers;
        if (w > 1) w >>= 1;
        if (h > 1) h >>= 1;
        if (z > 1) z >>= 1;
    }
    Size row = bc ? ((w + 3) / 4) * bytes : (Size)w * bytes;
    Size plane_rows = bc ? (h + 3) / 4 : h;
    out[0] = offset;                 /* offset */
    out[1] = row * plane_rows * z;   /* size (one layer) */
    out[2] = row;                    /* rowPitch */
    out[3] = row * plane_rows * z;   /* arrayPitch */
    out[4] = row * plane_rows;       /* depthPitch */
}

EXPORT void CALL vkGetImageSubresourceLayout(VkDevice d, Handle image, const void *sub, Size *out)
{
    Slot *s = lookup(d, image, IMAGE);
    memset(out, 0, 5 * sizeof *out);
    if (!s) return;
    U32 mip = sub ? ((const U32 *)sub)[1] : 0;
    subresource_layout(s->data.image.format, s->data.image.width,
                       s->data.image.height, s->data.image.depth,
                       s->data.image.layers, mip, out);
}

EXPORT void CALL vkGetDeviceImageSubresourceLayout(VkDevice d, const void *info, void *out)
{
    (void)d;
    /* VkDeviceImageSubresourceLayout: header, pCreateInfo, pSubresource.
       VkSubresourceLayout2: header, VkSubresourceLayout. */
    const unsigned char *p = info;
    const VkImageCreateInfo *ci;
    const unsigned char *sub;
    memcpy(&ci, p + 16, sizeof ci);
    memcpy(&sub, p + 24, sizeof sub);
    Size layout[5] = {0};
    if (ci)
        subresource_layout(ci->format, ci->extent.width, ci->extent.height,
                           ci->extent.depth, ci->arrayLayers,
                           sub ? ((const U32 *)(sub + 16))[1] : 0, layout);
    memcpy((unsigned char *)out + 16, layout, sizeof layout);
}
EXPORT void CALL vkGetDeviceImageSubresourceLayoutKHR(VkDevice d, const void *info, void *out)
{
    vkGetDeviceImageSubresourceLayout(d, info, out);
}

EXPORT VkResult CALL vkCreateRenderPass2(VkDevice d, const void *ci,
    const VkAllocationCallbacks *alloc, Handle *out)
{
    return vkCreateRenderPass(d, ci, alloc, out);
}

EXPORT void CALL vkGetPhysicalDeviceExternalSemaphoreProperties(VkPhysicalDevice p, const void *info,
    Header *out)
{
    (void)p; (void)info;
    memset((unsigned char *)out + 16, 0, 12);
}

/* Wire opcode 32: generic dynamic state (state id = local opcode,
   four raw u32 values, floats bit-cast by the caller layout). The
   receiver currently skips these; recording them keeps the submit
   stream complete instead of silently dropping state changes. */
static void wire_dynamic(VkCommandBuffer b, U32 state, U32 a, U32 c, U32 d, U32 e)
{
    WIRE(32, ARG(state), ARG(a), ARG(c), ARG(d), ARG(e));
}
static U32 float_bits(float value)
{
    U32 bits;
    memcpy(&bits, &value, 4);
    return bits;
}

EXPORT void CALL vkCmdBeginRenderPass(VkCommandBuffer b, const VkRenderPassBeginInfo *info,
    U32 contents)
{
    RECORD(1, ARG(*info), ARG(contents), ARRAY(info->pClearValues, info->clearValueCount, 16));
    static const U32 black[4] = {0, 0, 0, 0x3f800000};
    const void *clear = info->clearValueCount && info->pClearValues ? info->pClearValues : black;
    WIRE(1, ARRAY(clear, 1, 16), ARG(info->renderArea));
}

EXPORT void CALL vkCmdEndRenderPass(VkCommandBuffer b)
{
    record(b, 2, NULL, 0);
    wire_record(b, 2, NULL, 0);
}

EXPORT void CALL vkCmdBeginRendering(VkCommandBuffer b, const VkRenderingInfo *info)
{
    RECORD(3, ARG(*info),
           ARRAY(info->pColorAttachments, info->colorAttachmentCount, sizeof(VkRenderingAttachmentInfo)),
           OPTIONAL(info->pDepthAttachment, 1, sizeof(VkRenderingAttachmentInfo)), OPTIONAL(info->pStencilAttachment, 1, sizeof(VkRenderingAttachmentInfo)));
    wire_rendering(b, info);
}

EXPORT void CALL vkCmdEndRendering(VkCommandBuffer b)
{
    record(b, 4, NULL, 0);
    wire_record(b, 14, NULL, 0);
}

EXPORT void CALL vkCmdBindPipeline(VkCommandBuffer b, U32 point, Handle pipeline)
{
    RECORD(5, ARG(point), ARG(pipeline));
    WIRE(3, ARG(pipeline), ARG(point));
}

EXPORT void CALL vkCmdBindDescriptorSets(VkCommandBuffer b, U32 point, Handle layout, U32 first,
    U32 count, const Handle *sets, U32 n, const U32 *offsets)
{
    RECORD(6, ARG(point), ARG(layout), ARG(first), ARG(count), ARRAY(sets, count, 8),
           ARG(n), ARRAY(offsets, n, 4));
    WIRE(11, ARG(point), ARG(layout), ARG(first), ARG(count), ARRAY(sets, count, 8),
           ARG(n), ARRAY(offsets, n, 4));
}

EXPORT void CALL vkCmdBindVertexBuffers(VkCommandBuffer b, U32 first, U32 count, const Handle *buffers,
    const Size *offsets)
{
    RECORD(7, ARG(first), ARG(count), ARRAY(buffers, count, 8), ARRAY(offsets, count, 8));
    WIRE(4, ARG(first), ARG(count), ARRAY(buffers, count, 8), ARRAY(offsets, count, 8));
}

EXPORT void CALL vkCmdBindIndexBuffer(VkCommandBuffer b, Handle buffer, Size offset, U32 type)
{
    RECORD(8, ARG(buffer), ARG(offset), ARG(type));
    if (type == 1000265000u) type = 2;
    WIRE(5, ARG(buffer), ARG(offset), ARG(type));
}

EXPORT void CALL vkCmdBindVertexBuffers2(VkCommandBuffer b, U32 first, U32 count,
    const Handle *buffers, const Size *offsets, const Size *sizes, const Size *strides)
{
    RECORD(9, ARG(first), ARG(count), ARRAY(buffers, count, 8), ARRAY(offsets, count, 8),
           OPTIONAL(sizes, count, 8), OPTIONAL(strides, count, 8));
    WIRE(4, ARG(first), ARG(count), ARRAY(buffers, count, 8), ARRAY(offsets, count, 8));
}

EXPORT void CALL vkCmdBindIndexBuffer2(VkCommandBuffer b, Handle buffer, Size offset, Size size,
    U32 type)
{
    RECORD(10, ARG(buffer), ARG(offset), ARG(size), ARG(type));
    if (type == 1000265000u) type = 2;
    WIRE(5, ARG(buffer), ARG(offset), ARG(type));
}

EXPORT void CALL vkCmdDraw(VkCommandBuffer b, U32 vertices, U32 instances, U32 first,
    U32 firstInstance)
{
    RECORD(11, ARG(vertices), ARG(instances), ARG(first), ARG(firstInstance));
    WIRE(6, ARG(vertices), ARG(instances), ARG(first), ARG(firstInstance));
}

EXPORT void CALL vkCmdDrawIndexed(VkCommandBuffer b, U32 indices, U32 instances, U32 first,
    int32_t base, U32 firstInstance)
{
    RECORD(12, ARG(indices), ARG(instances), ARG(first), ARG(base), ARG(firstInstance));
    WIRE(7, ARG(indices), ARG(instances), ARG(first), ARG(base), ARG(firstInstance));
}

EXPORT void CALL vkCmdDrawIndirect(VkCommandBuffer b, Handle buffer, Size offset, U32 count,
    U32 stride)
{
    RECORD(13, ARG(buffer), ARG(offset), ARG(count), ARG(stride));
    WIRE(27, ARG(buffer), ARG(offset), ARG(count), ARG(stride));
}

EXPORT void CALL vkCmdDrawIndirectCount(VkCommandBuffer b, Handle buffer, Size offset, Handle counts,
    Size countOffset, U32 maxCount, U32 stride)
{
    RECORD(14, ARG(buffer), ARG(offset), ARG(counts), ARG(countOffset), ARG(maxCount), ARG(stride));
    WIRE(40, ARG(buffer), ARG(offset), ARG(counts), ARG(countOffset), ARG(maxCount), ARG(stride));
}

EXPORT void CALL vkCmdDrawIndexedIndirect(VkCommandBuffer b, Handle buffer, Size offset, U32 count,
    U32 stride)
{
    RECORD(15, ARG(buffer), ARG(offset), ARG(count), ARG(stride));
    WIRE(28, ARG(buffer), ARG(offset), ARG(count), ARG(stride));
}

EXPORT void CALL vkCmdDrawIndexedIndirectCount(VkCommandBuffer b, Handle buffer, Size offset,
    Handle counts, Size countOffset, U32 maxCount, U32 stride)
{
    RECORD(16, ARG(buffer), ARG(offset), ARG(counts), ARG(countOffset), ARG(maxCount), ARG(stride));
    WIRE(41, ARG(buffer), ARG(offset), ARG(counts), ARG(countOffset), ARG(maxCount), ARG(stride));
}

EXPORT void CALL vkCmdDispatch(VkCommandBuffer b, U32 x, U32 y, U32 z)
{
    RECORD(17, ARG(x), ARG(y), ARG(z));
    WIRE(18, ARG(x), ARG(y), ARG(z));
}

EXPORT void CALL vkCmdDispatchIndirect(VkCommandBuffer b, Handle buffer, Size offset)
{
    RECORD(18, ARG(buffer), ARG(offset));
    WIRE(29, ARG(buffer), ARG(offset));
}

EXPORT void CALL vkCmdCopyBuffer(VkCommandBuffer b, Handle src, Handle dst, U32 n, const void *regions)
{
    RECORD(19, ARG(src), ARG(dst), ARG(n), ARRAY(regions, n, 24));
    WIRE(15, ARG(src), ARG(dst), ARG(n), ARRAY(regions, n, 24));
}

EXPORT void CALL vkCmdCopyImage(VkCommandBuffer b, Handle src, U32 srcLayout, Handle dst,
    U32 dstLayout, U32 n, const void *regions)
{
    RECORD(20, ARG(src), ARG(srcLayout), ARG(dst), ARG(dstLayout), ARG(n), ARRAY(regions, n, 68));
    WIRE(23, ARG(src), ARG(srcLayout), ARG(dst), ARG(dstLayout), ARG(n), ARRAY(regions, n, 68));
}

EXPORT void CALL vkCmdCopyBufferToImage(VkCommandBuffer b, Handle src, Handle dst, U32 dstLayout,
    U32 n, const void *regions)
{
    RECORD(21, ARG(src), ARG(dst), ARG(dstLayout), ARG(n), ARRAY(regions, n, 56));
    WIRE(20, ARG(src), ARG(dst), ARG(dstLayout), ARG(n), ARRAY(regions, n, 56));
}

EXPORT void CALL vkCmdCopyImageToBuffer(VkCommandBuffer b, Handle src, U32 srcLayout, Handle dst,
    U32 n, const void *regions)
{
    RECORD(22, ARG(src), ARG(srcLayout), ARG(dst), ARG(n), ARRAY(regions, n, 56));
    WIRE(24, ARG(src), ARG(srcLayout), ARG(dst), ARG(n), ARRAY(regions, n, 56));
}

EXPORT void CALL vkCmdBlitImage(VkCommandBuffer b, Handle src, U32 srcLayout, Handle dst,
    U32 dstLayout, U32 n, const void *regions, U32 filter)
{
    RECORD(23, ARG(src), ARG(srcLayout), ARG(dst), ARG(dstLayout), ARG(n), ARRAY(regions, n, 80), ARG(filter));
    WIRE(25, ARG(src), ARG(srcLayout), ARG(dst), ARG(dstLayout), ARG(n), ARRAY(regions, n, 80), ARG(filter));
}

EXPORT void CALL vkCmdResolveImage(VkCommandBuffer b, Handle src, U32 srcLayout, Handle dst,
    U32 dstLayout, U32 n, const void *regions)
{
    RECORD(24, ARG(src), ARG(srcLayout), ARG(dst), ARG(dstLayout), ARG(n), ARRAY(regions, n, 68));
    WIRE(26, ARG(src), ARG(srcLayout), ARG(dst), ARG(dstLayout), ARG(n), ARRAY(regions, n, 68));
}

EXPORT void CALL vkCmdClearColorImage(VkCommandBuffer b, Handle image, U32 layout, const void *value,
    U32 n, const void *ranges)
{
    RECORD(25, ARG(image), ARG(layout), ARRAY(value, 1, 16), ARG(n), ARRAY(ranges, n, 20));
    WIRE(19, ARG(image), ARG(layout), ARRAY(value, 1, 16), ARG(n), ARRAY(ranges, n, 20));
}

EXPORT void CALL vkCmdClearDepthStencilImage(VkCommandBuffer b, Handle image, U32 layout,
    const void *value, U32 n, const void *ranges)
{
    RECORD(26, ARG(image), ARG(layout), ARRAY(value, 1, 8), ARG(n), ARRAY(ranges, n, 20));
    WIRE(21, ARG(image), ARG(layout), ARRAY(value, 1, 8), ARG(n), ARRAY(ranges, n, 20));
}

EXPORT void CALL vkCmdClearAttachments(VkCommandBuffer b, U32 n, const void *attachments, U32 count,
    const void *rects)
{
    RECORD(27, ARG(n), ARRAY(attachments, n, 24), ARG(count), ARRAY(rects, count, 24));
    WIRE(22, ARG(n), ARRAY(attachments, n, 24), ARG(count), ARRAY(rects, count, 24));
}

EXPORT void CALL vkCmdFillBuffer(VkCommandBuffer b, Handle buffer, Size offset, Size size, U32 data)
{
    RECORD(28, ARG(buffer), ARG(offset), ARG(size), ARG(data));
    WIRE(17, ARG(buffer), ARG(offset), ARG(size), ARG(data));
}

EXPORT void CALL vkCmdUpdateBuffer(VkCommandBuffer b, Handle buffer, Size offset, Size size,
    const void *data)
{
    RECORD(29, ARG(buffer), ARG(offset), ARG(size), ARRAY(data, size, 1));
    WIRE(16, ARG(buffer), ARG(offset), ARG(size), ARRAY(data, size, 1));
}

EXPORT void CALL vkCmdPipelineBarrier(VkCommandBuffer b, U32 src, U32 dst, U32 flags, U32 m,
    const void *memory, U32 n, const void *buffers, U32 k, const void *images)
{
    RECORD(30, ARG(src), ARG(dst), ARG(flags), ARG(m), ARRAY(memory, m, 24),
           ARG(n), ARRAY(buffers, n, 56), ARG(k), ARRAY(images, k, 72));
    WIRE(12, ARG(src), ARG(dst), ARG(flags), ARG(m), ARG(n), ARG(k));
}

EXPORT void CALL vkCmdPipelineBarrier2(VkCommandBuffer b, const VkDependencyInfo *info)
{
    RECORD(31, DEPENDENCY(info));
    /* Counts only, like the v1 barrier wire record; the receiver
       treats barriers as no-ops in its single-queue model. */
    WIRE(30, ARG(info->dependencyFlags), ARG(info->memoryBarrierCount),
         ARG(info->bufferMemoryBarrierCount), ARG(info->imageMemoryBarrierCount));
}

EXPORT void CALL vkCmdSetViewport(VkCommandBuffer b, U32 first, U32 n, const void *values)
{
    RECORD(32, ARG(first), ARG(n), ARRAY(values, n, 24));
    WIRE(8, ARG(first), ARG(n), ARRAY(values, n, 24));
}

EXPORT void CALL vkCmdSetViewportWithCount(VkCommandBuffer b, U32 n, const void *values)
{
    RECORD(33, ARG(n), ARRAY(values, n, 24));
    U32 first = 0;
    WIRE(8, ARG(first), ARG(n), ARRAY(values, n, 24));
}

EXPORT void CALL vkCmdSetScissor(VkCommandBuffer b, U32 first, U32 n, const void *values)
{
    RECORD(34, ARG(first), ARG(n), ARRAY(values, n, 16));
    WIRE(9, ARG(first), ARG(n), ARRAY(values, n, 16));
}

EXPORT void CALL vkCmdSetScissorWithCount(VkCommandBuffer b, U32 n, const void *values)
{
    RECORD(35, ARG(n), ARRAY(values, n, 16));
    U32 first = 0;
    WIRE(9, ARG(first), ARG(n), ARRAY(values, n, 16));
}

EXPORT void CALL vkCmdSetLineWidth(VkCommandBuffer b, float width)
{
    RECORD(36, ARG(width));
    wire_dynamic(b, 36, float_bits(width), 0, 0, 0);
}

EXPORT void CALL vkCmdSetDepthBias(VkCommandBuffer b, float constant, float clamp, float slope)
{
    RECORD(37, ARG(constant), ARG(clamp), ARG(slope));
    wire_dynamic(b, 37, float_bits(constant), float_bits(clamp), float_bits(slope), 0);
}

EXPORT void CALL vkCmdSetBlendConstants(VkCommandBuffer b, const float *values)
{
    RECORD(38, ARRAY(values, 4, 4));
    wire_dynamic(b, 38, float_bits(values[0]), float_bits(values[1]),
                 float_bits(values[2]), float_bits(values[3]));
}

EXPORT void CALL vkCmdSetDepthBounds(VkCommandBuffer b, float min, float max)
{
    RECORD(39, ARG(min), ARG(max));
    wire_dynamic(b, 39, float_bits(min), float_bits(max), 0, 0);
}

EXPORT void CALL vkCmdSetStencilCompareMask(VkCommandBuffer b, U32 face, U32 value)
{
    RECORD(40, ARG(face), ARG(value));
    wire_dynamic(b, 40, face, value, 0, 0);
}

EXPORT void CALL vkCmdSetStencilWriteMask(VkCommandBuffer b, U32 face, U32 value)
{
    RECORD(41, ARG(face), ARG(value));
    wire_dynamic(b, 41, face, value, 0, 0);
}

EXPORT void CALL vkCmdSetStencilReference(VkCommandBuffer b, U32 face, U32 value)
{
    RECORD(42, ARG(face), ARG(value));
    wire_dynamic(b, 42, face, value, 0, 0);
}

EXPORT void CALL vkCmdPushConstants(VkCommandBuffer b, Handle layout, U32 stages, U32 offset, U32 size,
    const void *data)
{
    RECORD(43, ARG(layout), ARG(stages), ARG(offset), ARG(size), ARRAY(data, size, 1));
    WIRE(10, ARG(layout), ARG(stages), ARG(offset), ARG(size), ARRAY(data, size, 1));
}

EXPORT void CALL vkCmdSetCullMode(VkCommandBuffer b, U32 value)
{
    RECORD(44, ARG(value));
    wire_dynamic(b, 44, value, 0, 0, 0);
}

EXPORT void CALL vkCmdSetFrontFace(VkCommandBuffer b, U32 value)
{
    RECORD(45, ARG(value));
    wire_dynamic(b, 45, value, 0, 0, 0);
}

EXPORT void CALL vkCmdSetPrimitiveTopology(VkCommandBuffer b, U32 value)
{
    RECORD(46, ARG(value));
    wire_dynamic(b, 46, value, 0, 0, 0);
}

EXPORT void CALL vkCmdSetDepthTestEnable(VkCommandBuffer b, U32 value)
{
    RECORD(47, ARG(value));
    wire_dynamic(b, 47, value, 0, 0, 0);
}

EXPORT void CALL vkCmdSetDepthWriteEnable(VkCommandBuffer b, U32 value)
{
    RECORD(48, ARG(value));
    wire_dynamic(b, 48, value, 0, 0, 0);
}

EXPORT void CALL vkCmdSetDepthCompareOp(VkCommandBuffer b, U32 value)
{
    RECORD(49, ARG(value));
    wire_dynamic(b, 49, value, 0, 0, 0);
}

EXPORT void CALL vkCmdSetStencilTestEnable(VkCommandBuffer b, U32 value)
{
    RECORD(50, ARG(value));
    wire_dynamic(b, 50, value, 0, 0, 0);
}

EXPORT void CALL vkCmdSetRasterizerDiscardEnable(VkCommandBuffer b, U32 value)
{
    RECORD(51, ARG(value));
    wire_dynamic(b, 51, value, 0, 0, 0);
}

EXPORT void CALL vkCmdSetDepthBiasEnable(VkCommandBuffer b, U32 value)
{
    RECORD(52, ARG(value));
    wire_dynamic(b, 52, value, 0, 0, 0);
}

EXPORT void CALL vkCmdSetPrimitiveRestartEnable(VkCommandBuffer b, U32 value)
{
    RECORD(53, ARG(value));
    wire_dynamic(b, 53, value, 0, 0, 0);
}

EXPORT void CALL vkCmdSetDepthBoundsTestEnable(VkCommandBuffer b, U32 value)
{
    RECORD(54, ARG(value));
    wire_dynamic(b, 54, value, 0, 0, 0);
}

EXPORT void CALL vkCmdSetStencilOp(VkCommandBuffer b, U32 face, U32 fail, U32 pass, U32 depthFail,
    U32 compare)
{
    RECORD(55, ARG(face), ARG(fail), ARG(pass), ARG(depthFail), ARG(compare));
    wire_dynamic(b, 55, face, fail, pass, depthFail);
}

EXPORT void CALL vkCmdExecuteCommands(VkCommandBuffer b, U32 n, const VkCommandBuffer *buffers)
{
    RECORD(56, ARG(n), ARRAY(buffers, n, 8));
    /* Secondary command buffers are not expanded yet; the count is
       sent so the receiver can log the skip instead of guessing. */
    WIRE(37, ARG(n));
}

EXPORT void CALL vkCmdResetQueryPool(VkCommandBuffer b, Handle pool, U32 first, U32 count)
{
    RECORD(57, ARG(pool), ARG(first), ARG(count));
    WIRE(33, ARG(pool), ARG(first), ARG(count));
}

EXPORT void CALL vkCmdWriteTimestamp(VkCommandBuffer b, U32 stages, Handle pool, U32 query)
{
    RECORD(58, ARG(stages), ARG(pool), ARG(query));
    Size stage_bits = stages;
    WIRE(34, ARG(stage_bits), ARG(pool), ARG(query));
}

EXPORT void CALL vkCmdWriteTimestamp2(VkCommandBuffer b, Size stages, Handle pool, U32 query)
{
    RECORD(59, ARG(stages), ARG(pool), ARG(query));
    WIRE(34, ARG(stages), ARG(pool), ARG(query));
}

EXPORT void CALL vkCmdBeginQuery(VkCommandBuffer b, Handle pool, U32 index, U32 flags)
{
    RECORD(60, ARG(pool), ARG(index), ARG(flags));
    WIRE(35, ARG(pool), ARG(index), ARG(flags));
}

EXPORT void CALL vkCmdEndQuery(VkCommandBuffer b, Handle pool, U32 index)
{
    RECORD(61, ARG(pool), ARG(index));
    WIRE(36, ARG(pool), ARG(index));
}

EXPORT void CALL vkCmdCopyQueryPoolResults(VkCommandBuffer b, Handle pool, U32 first, U32 count,
    Handle buffer, Size offset, Size stride, U32 flags)
{
    RECORD(62, ARG(pool), ARG(first), ARG(count), ARG(buffer), ARG(offset), ARG(stride), ARG(flags));
    WIRE(47, ARG(pool), ARG(first), ARG(count), ARG(buffer), ARG(offset), ARG(stride), ARG(flags));
}

EXPORT void CALL vkCmdSetEvent(VkCommandBuffer b, Handle event, U32 stages)
{
    RECORD(63, ARG(event), ARG(stages));
    U32 kind = 0;
    Size stage_bits = stages;
    WIRE(48, ARG(kind), ARG(event), ARG(stage_bits));
}

EXPORT void CALL vkCmdResetEvent(VkCommandBuffer b, Handle event, U32 stages)
{
    RECORD(64, ARG(event), ARG(stages));
    U32 kind = 1;
    Size stage_bits = stages;
    WIRE(48, ARG(kind), ARG(event), ARG(stage_bits));
}

EXPORT void CALL vkCmdWaitEvents(VkCommandBuffer b, U32 count, const Handle *events, U32 src, U32 dst,
    U32 m, const void *memory, U32 n, const void *buffers, U32 k, const void *images)
{
    RECORD(65, ARG(count), ARRAY(events, count, 8), ARG(src), ARG(dst), ARG(m), ARRAY(memory, m, 24),
           ARG(n), ARRAY(buffers, n, 56), ARG(k), ARRAY(images, k, 72));
}

EXPORT void CALL vkCmdWaitEvents2(VkCommandBuffer b, U32 count, const Handle *events,
    const VkDependencyInfo *deps)
{
    /* Bound the scratch array separately from the stream. */
    if (!b || !b->device || b->state != 1) return;
    if (count > 32) { b->overflow = 1; return; }
    Part parts[2 + 4 * 32] = {ARG(count), ARRAY(events, count, 8)};
    for (U32 i = 0; i < count; i++) {
        const Part fields[] = {DEPENDENCY(&deps[i])};
        memcpy(parts + 2 + 4 * i, fields, sizeof fields);
    }
    record(b, 66, parts, 2 + 4 * count);
}

EXPORT void CALL vkCmdSetEvent2(VkCommandBuffer b, Handle event, const VkDependencyInfo *info)
{
    RECORD(67, ARG(event), DEPENDENCY(info));
}

EXPORT void CALL vkCmdResetEvent2(VkCommandBuffer b, Handle event, Size stages)
{
    RECORD(68, ARG(event), ARG(stages));
}

EXPORT void CALL vkCmdBindDescriptorSets2(VkCommandBuffer b, const VkBindDescriptorSetsInfo *info)
{
    RECORD(69, ARG(*info), ARRAY(info->pDescriptorSets, info->descriptorSetCount, 8),
           ARRAY(info->pDynamicOffsets, info->dynamicOffsetCount, 4));
    /* stageFlags replaces bindPoint here; only a pure compute bind
       is treated as compute, everything else as graphics. */
    U32 point = info->stageFlags == 0x20 ? 1 : 0;
    WIRE(11, ARG(point), ARG(info->layout), ARG(info->firstSet),
         ARG(info->descriptorSetCount),
         ARRAY(info->pDescriptorSets, info->descriptorSetCount, 8),
         ARG(info->dynamicOffsetCount),
         ARRAY(info->pDynamicOffsets, info->dynamicOffsetCount, 4));
}

EXPORT void CALL vkCmdPushConstants2(VkCommandBuffer b, const VkPushConstantsInfo *info)
{
    RECORD(70, ARG(*info), ARRAY(info->pValues, info->size, 1));
    WIRE(10, ARG(info->layout), ARG(info->stageFlags), ARG(info->offset),
         ARG(info->size), ARRAY(info->pValues, info->size, 1));
}

EXPORT void CALL vkCmdNextSubpass(VkCommandBuffer b, U32 contents)
{
    RECORD(71, ARG(contents));
    WIRE(31, ARG(contents));
}

EXPORT void CALL vkCmdBeginRenderPass2(VkCommandBuffer b, const VkRenderPassBeginInfo *info,
    const void *sub)
{
    RECORD(72, ARG(*info), ARRAY(info->pClearValues, info->clearValueCount, 16), ARRAY(sub, 1, 24));
    /* Same begin info as v1; emit the v1 wire record so clear/present
       paths work identically. */
    static const float black[4] = {0, 0, 0, 1};
    const void *clear = info->clearValueCount ? info->pClearValues : black;
    WIRE(1, ARRAY(clear, 1, 16), ARG(info->renderArea));
}

EXPORT void CALL vkCmdEndRenderPass2(VkCommandBuffer b, const void *sub)
{
    RECORD(73, ARRAY(sub, 1, 16));
    wire_record(b, 2, NULL, 0);
}

EXPORT void CALL vkCmdNextSubpass2(VkCommandBuffer b, const void *begin, const void *end)
{
    (void)end;
    RECORD(74, ARRAY(begin, 1, 24), ARRAY(end, 1, 16));
    U32 contents = 0;
    WIRE(31, ARG(contents));
}

EXPORT void CALL vkCmdCopyBuffer2(VkCommandBuffer b, const VkCopyBufferInfo2 *info)
{
    RECORD(75, ARG(*info), ARRAY(info->pRegions, info->regionCount, 40));
    WIRE(42, ARG(info->src), ARG(info->dst), ARG(info->regionCount),
         ARRAY(info->pRegions, info->regionCount, 40));
}

EXPORT void CALL vkCmdCopyImage2(VkCommandBuffer b, const VkCopyImageInfo2 *info)
{
    RECORD(76, ARG(*info), ARRAY(info->pRegions, info->regionCount, 88));
    WIRE(43, ARG(info->src), ARG(info->srcLayout), ARG(info->dst),
         ARG(info->dstLayout), ARG(info->regionCount),
         ARRAY(info->pRegions, info->regionCount, 88));
}

EXPORT void CALL vkCmdCopyBufferToImage2(VkCommandBuffer b, const VkCopyBufferToImageInfo2 *info)
{
    RECORD(77, ARG(*info), ARRAY(info->pRegions, info->regionCount, 72));
    /* VkBufferImageCopy2 is a Header plus the VkBufferImageCopy
       fields; emit one wire record per region in the v1 shape. */
    U32 one = 1;
    for (U32 i = 0; i < info->regionCount; i++) {
        const unsigned char *region =
            (const unsigned char *)info->pRegions + i * 72 + 16;
        WIRE(20, ARG(info->src), ARG(info->dst), ARG(info->dstLayout),
             ARG(one), ARRAY(region, 1, 56));
    }
}

EXPORT void CALL vkCmdCopyImageToBuffer2(VkCommandBuffer b, const VkCopyImageToBufferInfo2 *info)
{
    RECORD(78, ARG(*info), ARRAY(info->pRegions, info->regionCount, 72));
    WIRE(44, ARG(info->src), ARG(info->srcLayout), ARG(info->dst),
         ARG(info->regionCount), ARRAY(info->pRegions, info->regionCount, 72));
}

EXPORT void CALL vkCmdBlitImage2(VkCommandBuffer b, const VkBlitImageInfo2 *info)
{
    RECORD(79, ARG(*info), ARRAY(info->pRegions, info->regionCount, 96));
    WIRE(45, ARG(info->src), ARG(info->srcLayout), ARG(info->dst),
         ARG(info->dstLayout), ARG(info->regionCount),
         ARRAY(info->pRegions, info->regionCount, 96), ARG(info->filter));
}

EXPORT void CALL vkCmdResolveImage2(VkCommandBuffer b, const VkResolveImageInfo2 *info)
{
    RECORD(80, ARG(*info), ARRAY(info->pRegions, info->regionCount, 88));
    WIRE(46, ARG(info->src), ARG(info->srcLayout), ARG(info->dst),
         ARG(info->dstLayout), ARG(info->regionCount),
         ARRAY(info->pRegions, info->regionCount, 88));
}

/* ---- Additional command entry points (local opcodes 81+).
   Push-descriptor and extended-dynamic-state-3 features stay
   disabled in the declaration, so DXVK gates these off; the entry
   points exist so probing clients record instead of crashing. ---- */

EXPORT void CALL vkCmdDispatchBase(VkCommandBuffer b, U32 base_x, U32 base_y, U32 base_z,
    U32 x, U32 y, U32 z)
{
    RECORD(81, ARG(base_x), ARG(base_y), ARG(base_z), ARG(x), ARG(y), ARG(z));
    WIRE(39, ARG(base_x), ARG(base_y), ARG(base_z), ARG(x), ARG(y), ARG(z));
}
EXPORT void CALL vkCmdSetDeviceMask(VkCommandBuffer b, U32 mask)
{
    RECORD(82, ARG(mask));
    wire_dynamic(b, 82, mask, 0, 0, 0);
}
EXPORT void CALL vkCmdSetDeviceMaskKHR(VkCommandBuffer b, U32 mask)
{
    vkCmdSetDeviceMask(b, mask);
}
EXPORT void CALL vkCmdPushDescriptorSetKHR(VkCommandBuffer b, U32 point, Handle layout,
    U32 set, U32 count, const void *writes)
{
    RECORD(83, ARG(point), ARG(layout), ARG(set), ARG(count),
           ARRAY(writes, count, 64));
    WIRE(38, ARG(point), ARG(layout), ARG(set), ARG(count));
}
EXPORT void CALL vkCmdPushDescriptorSetWithTemplateKHR(VkCommandBuffer b, Handle tpl,
    Handle layout, U32 set, const void *data)
{
    (void)data;
    RECORD(84, ARG(tpl), ARG(layout), ARG(set));
    U32 point = 0, count = 0;
    WIRE(38, ARG(point), ARG(layout), ARG(set), ARG(count));
}
EXPORT void CALL vkCmdPushDescriptorSet2KHR(VkCommandBuffer b, const void *info)
{
    /* VkPushDescriptorSetInfoKHR: header, stageFlags, layout, set,
       descriptorWriteCount, pDescriptorWrites. */
    const unsigned char *p = info;
    U32 stages, set, count;
    Handle layout;
    memcpy(&stages, p + 16, 4);
    memcpy(&layout, p + 24, 8);
    memcpy(&set, p + 32, 4);
    memcpy(&count, p + 36, 4);
    RECORD(85, ARG(stages), ARG(layout), ARG(set), ARG(count));
    U32 point = stages == 0x20 ? 1 : 0;
    WIRE(38, ARG(point), ARG(layout), ARG(set), ARG(count));
}
EXPORT void CALL vkCmdPushDescriptorSetWithTemplate2KHR(VkCommandBuffer b, const void *info)
{
    /* VkPushDescriptorSetWithTemplateInfoKHR: header, template,
       layout, set, pData. */
    const unsigned char *p = info;
    Handle tpl, layout;
    U32 set;
    memcpy(&tpl, p + 16, 8);
    memcpy(&layout, p + 24, 8);
    memcpy(&set, p + 32, 4);
    RECORD(86, ARG(tpl), ARG(layout), ARG(set));
    U32 point = 0, count = 0;
    WIRE(38, ARG(point), ARG(layout), ARG(set), ARG(count));
}
EXPORT void CALL vkCmdSetDepthClipEnableEXT(VkCommandBuffer b, U32 value)
{
    RECORD(87, ARG(value));
    wire_dynamic(b, 87, value, 0, 0, 0);
}

/* Extended dynamic state 3 setters: single-value forms. */
#define EDS3_SETTER(name, op) \
    EXPORT void CALL name(VkCommandBuffer b, U32 value) \
    { \
        RECORD(op, ARG(value)); \
        wire_dynamic(b, op, value, 0, 0, 0); \
    }
EDS3_SETTER(vkCmdSetAlphaToCoverageEnableEXT, 88)
EDS3_SETTER(vkCmdSetAlphaToOneEnableEXT, 89)
EDS3_SETTER(vkCmdSetDepthClampEnableEXT, 90)
EDS3_SETTER(vkCmdSetLogicOpEnableEXT, 91)
EDS3_SETTER(vkCmdSetPolygonModeEXT, 92)
EDS3_SETTER(vkCmdSetRasterizationSamplesEXT, 93)
EDS3_SETTER(vkCmdSetSampleLocationsEnableEXT, 94)
EDS3_SETTER(vkCmdSetTessellationDomainOriginEXT, 95)
EDS3_SETTER(vkCmdSetConservativeRasterizationModeEXT, 96)
EDS3_SETTER(vkCmdSetExtraPrimitiveOverestimationSizeEXT, 97)
EDS3_SETTER(vkCmdSetLineRasterizationModeEXT, 98)
EDS3_SETTER(vkCmdSetLineStippleEnableEXT, 99)
EDS3_SETTER(vkCmdSetPatchControlPointsEXT, 105)
EDS3_SETTER(vkCmdSetLogicOpEXT, 106)
EDS3_SETTER(vkCmdSetRasterizationStreamEXT, 107)
EDS3_SETTER(vkCmdSetProvokingVertexModeEXT, 108)
EDS3_SETTER(vkCmdSetDepthClipNegativeOneToOneEXT, 109)
EDS3_SETTER(vkCmdSetViewportWScalingEnableNV, 110)
EDS3_SETTER(vkCmdSetCoverageToColorEnableNV, 111)
EDS3_SETTER(vkCmdSetCoverageToColorLocationNV, 112)
EDS3_SETTER(vkCmdSetCoverageModulationModeNV, 113)
EDS3_SETTER(vkCmdSetCoverageModulationTableEnableNV, 114)
EDS3_SETTER(vkCmdSetShadingRateImageEnableNV, 115)
EDS3_SETTER(vkCmdSetRepresentativeFragmentTestEnableNV, 116)
EDS3_SETTER(vkCmdSetCoverageReductionModeNV, 117)
#undef EDS3_SETTER

EXPORT void CALL vkCmdSetColorBlendEnableEXT(VkCommandBuffer b, U32 first, U32 count,
    const U32 *values)
{
    RECORD(100, ARG(first), ARG(count), ARRAY(values, count, 4));
    wire_dynamic(b, 100, first, count, count ? values[0] : 0, 0);
}
EXPORT void CALL vkCmdSetColorWriteMaskEXT(VkCommandBuffer b, U32 first, U32 count,
    const U32 *values)
{
    RECORD(101, ARG(first), ARG(count), ARRAY(values, count, 4));
    wire_dynamic(b, 101, first, count, count ? values[0] : 0, 0);
}
EXPORT void CALL vkCmdSetSampleMaskEXT(VkCommandBuffer b, U32 samples, const U32 *mask)
{
    RECORD(102, ARG(samples), ARRAY(mask, 1, 4));
    wire_dynamic(b, 102, samples, mask ? mask[0] : 0, 0, 0);
}
EXPORT void CALL vkCmdSetColorBlendEquationEXT(VkCommandBuffer b, U32 first, U32 count,
    const void *equations)
{
    RECORD(103, ARG(first), ARG(count), ARRAY(equations, count, 24));
    wire_dynamic(b, 103, first, count, 0, 0);
}
EXPORT void CALL vkCmdSetDepthBias2EXT(VkCommandBuffer b, const void *info)
{
    (void)info;
    RECORD(104, ARRAY(info, 1, 32));
    wire_dynamic(b, 104, 0, 0, 0, 0);
}

EXPORT void CALL vkCmdSetLineStippleEXT(VkCommandBuffer b, U32 factor, U32 pattern)
{
    RECORD(118, ARG(factor), ARG(pattern));
    wire_dynamic(b, 118, factor, pattern, 0, 0);
}
EXPORT void CALL vkCmdSetLineStippleKHR(VkCommandBuffer b, U32 factor, U32 pattern)
{
    vkCmdSetLineStippleEXT(b, factor, pattern);
}
EXPORT void CALL vkCmdSetViewportSwizzleNV(VkCommandBuffer b, U32 first, U32 count,
    const void *swizzles)
{
    RECORD(119, ARG(first), ARG(count), ARRAY(swizzles, count, 16));
    wire_dynamic(b, 119, first, count, 0, 0);
}
EXPORT void CALL vkCmdSetCoverageModulationTableNV(VkCommandBuffer b, U32 count,
    const float *table)
{
    RECORD(120, ARG(count), ARRAY(table, count, 4));
    wire_dynamic(b, 120, count, count ? float_bits(table[0]) : 0, 0, 0);
}
EXPORT void CALL vkCmdSetColorBlendAdvancedEXT(VkCommandBuffer b, U32 first, U32 count,
    const void *equations)
{
    RECORD(121, ARG(first), ARG(count), ARRAY(equations, count, 20));
    wire_dynamic(b, 121, first, count, 0, 0);
}
EXPORT void CALL vkCmdSetSampleLocationsEXT(VkCommandBuffer b, const void *info)
{
    typedef struct { Header h; U32 samples, width, height, count; const void *locations; } Locations;
    const Locations *p = info;
    RECORD(122, ARG(p->samples), ARG(p->width), ARG(p->height), ARG(p->count),
           ARRAY(p->locations, p->count, 8));
    wire_dynamic(b, 122, p->samples, p->width, p->height, p->count);
}
EXPORT void CALL vkCmdSetRenderingAttachmentLocationsKHR(VkCommandBuffer b, const void *info)
{
    U32 count;
    memcpy(&count, (const unsigned char *)info + 16, sizeof count);
    RECORD(123, ARG(count));
    wire_dynamic(b, 123, count, 0, 0, 0);
}
EXPORT void CALL vkCmdSetRenderingInputAttachmentIndicesKHR(VkCommandBuffer b, const void *info)
{
    U32 count;
    memcpy(&count, (const unsigned char *)info + 16, sizeof count);
    RECORD(124, ARG(count));
    wire_dynamic(b, 124, count, 0, 0, 0);
}
EXPORT void CALL vkCmdSetDescriptorBufferOffsets2EXT(VkCommandBuffer b, const void *info)
{
    RECORD(125, ARRAY(info, 1, 16));
    wire_dynamic(b, 125, 0, 0, 0, 0);
}
EXPORT void CALL vkCmdBindDescriptorBufferEmbeddedSamplers2EXT(VkCommandBuffer b, const void *info)
{
    RECORD(126, ARRAY(info, 1, 16));
    wire_dynamic(b, 126, 0, 0, 0, 0);
}

EXPORT Size CALL vkGetBufferDeviceAddressEXT(VkDevice d, const ObjectInfo *info)
{
    return vkGetBufferDeviceAddress(d, info);
}
EXPORT void CALL vkCmdDispatchBaseKHR(VkCommandBuffer b, U32 base_x, U32 base_y, U32 base_z,
    U32 x, U32 y, U32 z)
{
    vkCmdDispatchBase(b, base_x, base_y, base_z, x, y, z);
}

EXPORT VkResult CALL vkDebugMarkerSetObjectTagEXT(VkDevice d, const void *info)
{
    (void)d; (void)info;
    return VK_SUCCESS;
}
EXPORT VkResult CALL vkDebugMarkerSetObjectNameEXT(VkDevice d, const void *info)
{
    (void)d; (void)info;
    return VK_SUCCESS;
}
EXPORT void CALL vkCmdDebugMarkerBeginEXT(VkCommandBuffer b, const void *info)
{
    (void)b; (void)info;
}
EXPORT void CALL vkCmdDebugMarkerEndEXT(VkCommandBuffer b)
{
    (void)b;
}
EXPORT void CALL vkCmdDebugMarkerInsertEXT(VkCommandBuffer b, const void *info)
{
    (void)b; (void)info;
}

EXPORT VkResult CALL vkGetPhysicalDeviceCalibrateableTimeDomainsKHR(VkPhysicalDevice physical,
    U32 *count, U32 *domains)
{
    (void)physical;
    static const U32 supported[] = {1, 4};
    return enumerate(count, domains, supported, LENGTH(supported), sizeof *domains);
}
EXPORT VkResult CALL vkGetPhysicalDeviceCalibrateableTimeDomainsEXT(VkPhysicalDevice physical,
    U32 *count, U32 *domains)
{
    return vkGetPhysicalDeviceCalibrateableTimeDomainsKHR(physical, count, domains);
}
EXPORT VkResult CALL vkGetCalibratedTimestampsKHR(VkDevice d, U32 count, const void *infos,
    Size *timestamps, Size *maxDeviation)
{
    (void)d; (void)infos;
    /* Both virtual domains use the same millisecond clock, expressed in ns. */
    Size now = plat_now_ms() * 1000000;
    for (U32 i = 0; i < count; i++) timestamps[i] = now;
    *maxDeviation = 1000000;
    return VK_SUCCESS;
}
EXPORT VkResult CALL vkGetCalibratedTimestampsEXT(VkDevice d, U32 count, const void *infos,
    Size *timestamps, Size *maxDeviation)
{
    return vkGetCalibratedTimestampsKHR(d, count, infos, timestamps, maxDeviation);
}

EXPORT VkResult CALL vkWaitForPresentKHR(VkDevice d, Handle swapchain, Size presentId, Size timeout)
{
    (void)presentId; (void)timeout;
    return lookup(d, swapchain, SWAPCHAIN) ? VK_SUCCESS : VK_ERROR_INITIALIZATION_FAILED;
}
EXPORT VkResult CALL vkWaitForPresent2KHR(VkDevice d, Handle swapchain, const void *info)
{
    (void)info;
    return vkWaitForPresentKHR(d, swapchain, 0, 0);
}
EXPORT void CALL vkSetHdrMetadataEXT(VkDevice d, U32 count, const Handle *swapchains,
    const void *metadata)
{
    (void)d; (void)count; (void)swapchains; (void)metadata;
}
EXPORT VkResult CALL vkGetRefreshCycleDurationGOOGLE(VkDevice d, Handle swapchain, void *out)
{
    if (!lookup(d, swapchain, SWAPCHAIN)) return VK_ERROR_INITIALIZATION_FAILED;
    /* Unmeasured placeholder for a nominal 60 Hz virtual presenter. */
    put_u64(out, 0, 16666667);
    return VK_SUCCESS;
}
EXPORT VkResult CALL vkGetPastPresentationTimingGOOGLE(VkDevice d, Handle swapchain,
    U32 *count, void *timings)
{
    (void)timings;
    if (!lookup(d, swapchain, SWAPCHAIN)) return VK_ERROR_INITIALIZATION_FAILED;
    *count = 0;
    return VK_SUCCESS;
}

EXPORT VkResult CALL vkCreateDeferredOperationKHR(VkDevice d, const VkAllocationCallbacks *alloc,
    Handle *out)
{
    (void)alloc;
    return create(d, DEFERRED_OPERATION, out);
}
EXPORT void CALL vkDestroyDeferredOperationKHR(VkDevice d, Handle op, const VkAllocationCallbacks *alloc)
{
    (void)alloc;
    release(lookup(d, op, DEFERRED_OPERATION));
}
EXPORT U32 CALL vkGetDeferredOperationMaxConcurrencyKHR(VkDevice d, Handle op)
{
    (void)d; (void)op;
    return 1;
}
EXPORT VkResult CALL vkGetDeferredOperationResultKHR(VkDevice d, Handle op)
{
    (void)d; (void)op;
    return VK_SUCCESS;
}
EXPORT VkResult CALL vkDeferredOperationJoinKHR(VkDevice d, Handle op)
{
    return vkGetDeferredOperationResultKHR(d, op);
}

EXPORT void CALL vkGetDeviceGroupPeerMemoryFeaturesKHR(VkDevice d, U32 heap,
    U32 localDevice, U32 remoteDevice, U32 *features)
{
    (void)d; (void)heap; (void)localDevice; (void)remoteDevice;
    *features = 0;
}
EXPORT void CALL vkGetDeviceImageSparseMemoryRequirementsKHR(VkDevice d, const void *info,
    U32 *count, void *out)
{
    (void)d; (void)info; (void)out;
    *count = 0;
}
/* Core-name alias: VKD3D-Proton resolves this name during device
   proc-table initialization and fails D3D12CreateDevice on NULL,
   even for titles that never use sparse resources. */
EXPORT void CALL vkGetDeviceImageSparseMemoryRequirements(VkDevice d, const void *info,
    U32 *count, void *out)
{
    vkGetDeviceImageSparseMemoryRequirementsKHR(d, info, count, out);
}
EXPORT void CALL vkGetRenderingAreaGranularityKHR(VkDevice d, const void *info, void *out)
{
    (void)d; (void)info;
    put_u32(out, 0, 1);
    put_u32(out, 4, 1);
}
EXPORT void CALL vkGetPhysicalDeviceMultisamplePropertiesEXT(VkPhysicalDevice physical,
    U32 samples, void *out)
{
    (void)physical; (void)samples;
    put_u32(out, 16, 1);
    put_u32(out, 20, 1);
}
EXPORT void CALL vkGetImageSubresourceLayout2KHR(VkDevice d, const void *info, void *out)
{
    typedef struct { Header h; Handle image; const unsigned char *sub; } ImageInfo;
    const ImageInfo *p = info;
    Size layout[5];
    vkGetImageSubresourceLayout(d, p->image, p->sub ? p->sub + 16 : NULL, layout);
    memcpy((unsigned char *)out + 16, layout, sizeof layout);
}
EXPORT void CALL vkGetImageSubresourceLayout2EXT(VkDevice d, const void *info, void *out)
{
    vkGetImageSubresourceLayout2KHR(d, info, out);
}

EXPORT VkResult CALL vkGetMemoryHostPointerPropertiesEXT(VkDevice d, U32 handleType,
    const void *hostPointer, void *out)
{
    (void)d; (void)hostPointer;
    /* Host-pointer import is not transported. Only report the virtual
       host-visible memory types (0 and 1) for the property query. */
    U32 bits = handleType == 0x80 || handleType == 0x100 ? 3 : 0;
    put_u32(out, 16, bits);
    return bits ? VK_SUCCESS : -129; /* VK_ERROR_INVALID_EXTERNAL_HANDLE */
}

/* Host image copy is declared from measurement. The transport cannot
   perform these operations yet, so report failure using an allowed error. */
static VkResult host_copy_unavailable(VkDevice d)
{
    if (!d) return VK_ERROR_INITIALIZATION_FAILED;
    return VK_ERROR_OUT_OF_HOST_MEMORY;
}
EXPORT VkResult CALL vkCopyMemoryToImageEXT(VkDevice d, const void *info)
{
    (void)info;
    return host_copy_unavailable(d);
}
EXPORT VkResult CALL vkCopyImageToMemoryEXT(VkDevice d, const void *info)
{
    (void)info;
    return host_copy_unavailable(d);
}
EXPORT VkResult CALL vkCopyImageToImageEXT(VkDevice d, const void *info)
{
    (void)info;
    return host_copy_unavailable(d);
}
EXPORT VkResult CALL vkTransitionImageLayoutEXT(VkDevice d, U32 count, const void *info)
{
    (void)count; (void)info;
    return host_copy_unavailable(d);
}

EXPORT VkResult CALL vkMapMemory2KHR(VkDevice d, const void *info, void **out)
{
    typedef struct { Header h; U32 flags; Handle memory; Size offset, size; } MapInfo;
    const MapInfo *p = info;
    return vkMapMemory(d, p->memory, p->offset, p->size, 0, out);
}
EXPORT VkResult CALL vkUnmapMemory2KHR(VkDevice d, const void *info)
{
    typedef struct { Header h; U32 flags; Handle memory; } UnmapInfo;
    const UnmapInfo *p = info;
    vkUnmapMemory(d, p->memory);
    return VK_SUCCESS;
}

/* ---- Coverage additions: core/declared-extension entry points that
   DXVK (and later VKD3D) may resolve during initialization, device
   creation or swapchain handling. Optional-extension functions whose
   extension is not declared stay absent on purpose, so feature checks
   in the client keep gating them off. ---- */

EXPORT VkResult CALL vkEnumeratePhysicalDeviceGroups(VkInstance instance, U32 *count,
    void *out)
{
    if (!instance) return VK_ERROR_INITIALIZATION_FAILED;
    if (!out) { *count = 1; return VK_SUCCESS; }
    if (!*count) return VK_INCOMPLETE;
    /* VkPhysicalDeviceGroupProperties: one group, one device,
       subsetAllocation false (single virtual GPU). */
    unsigned char *group = out;
    memset(group + 16, 0, 288 - 16);
    put_u32(group, 16, 1);
    VkPhysicalDevice physical = &instance->physical;
    memcpy(group + 24, &physical, sizeof physical);
    *count = 1;
    return VK_SUCCESS;
}
EXPORT VkResult CALL vkEnumeratePhysicalDeviceGroupsKHR(VkInstance instance, U32 *count,
    void *out)
{
    return vkEnumeratePhysicalDeviceGroups(instance, count, out);
}

EXPORT VkResult CALL vkGetPhysicalDeviceToolProperties(VkPhysicalDevice physical, U32 *count,
    void *out)
{
    (void)physical; (void)out;
    *count = 0;
    return VK_SUCCESS;
}
EXPORT VkResult CALL vkGetPhysicalDeviceToolPropertiesEXT(VkPhysicalDevice physical, U32 *count,
    void *out)
{
    return vkGetPhysicalDeviceToolProperties(physical, count, out);
}

/* External fence/buffer: no external handle types are supported, so
   every feature/compatibility field is zero. */
EXPORT void CALL vkGetPhysicalDeviceExternalFenceProperties(VkPhysicalDevice physical,
    const void *info, Header *out)
{
    (void)physical; (void)info;
    memset((unsigned char *)out + 16, 0, 32 - 16);
}
EXPORT void CALL vkGetPhysicalDeviceExternalFencePropertiesKHR(VkPhysicalDevice physical,
    const void *info, Header *out)
{
    vkGetPhysicalDeviceExternalFenceProperties(physical, info, out);
}
EXPORT void CALL vkGetPhysicalDeviceExternalBufferProperties(VkPhysicalDevice physical,
    const void *info, Header *out)
{
    (void)physical; (void)info;
    memset((unsigned char *)out + 16, 0, 32 - 16);
}
EXPORT void CALL vkGetPhysicalDeviceExternalBufferPropertiesKHR(VkPhysicalDevice physical,
    const void *info, Header *out)
{
    vkGetPhysicalDeviceExternalBufferProperties(physical, info, out);
}

EXPORT VkResult CALL vkGetPhysicalDevicePresentRectanglesKHR(VkPhysicalDevice physical,
    Handle surface, U32 *count, void *out)
{
    (void)physical;
    if (!lookup(NULL, surface, SURFACE)) return VK_ERROR_INITIALIZATION_FAILED;
    if (!out) { *count = 1; return VK_SUCCESS; }
    if (!*count) return VK_INCOMPLETE;
    /* One VkRectLayerKHR covering the virtual display. */
    uint32_t rect[5] = {0, 0, 1280, 1024, 0};
    memcpy(out, rect, sizeof rect);
    *count = 1;
    return VK_SUCCESS;
}

EXPORT void CALL vkTrimCommandPool(VkDevice device, Handle pool, U32 flags)
{
    (void)device; (void)pool; (void)flags;
}
EXPORT void CALL vkTrimCommandPoolKHR(VkDevice device, Handle pool, U32 flags)
{
    vkTrimCommandPool(device, pool, flags);
}

EXPORT VkResult CALL vkCreateSamplerYcbcrConversion(VkDevice device, const void *info,
    const VkAllocationCallbacks *alloc, Handle *out)
{
    (void)info; (void)alloc;
    return create(device, YCBCR_CONVERSION, out);
}
EXPORT VkResult CALL vkCreateSamplerYcbcrConversionKHR(VkDevice device, const void *info,
    const VkAllocationCallbacks *alloc, Handle *out)
{
    return vkCreateSamplerYcbcrConversion(device, info, alloc, out);
}
EXPORT void CALL vkDestroySamplerYcbcrConversion(VkDevice device, Handle id,
    const VkAllocationCallbacks *alloc)
{
    (void)alloc;
    release(lookup(device, id, YCBCR_CONVERSION));
}
EXPORT void CALL vkDestroySamplerYcbcrConversionKHR(VkDevice device, Handle id,
    const VkAllocationCallbacks *alloc)
{
    vkDestroySamplerYcbcrConversion(device, id, alloc);
}

/* Private data: small fixed table keyed by (object, slot). The
   privateData feature stays disabled in the declaration; these entry
   points exist so clients that probe them do not crash. */
struct PrivateData { Handle object, slot; Size value; };
static struct PrivateData private_data[256];

EXPORT VkResult CALL vkCreatePrivateDataSlot(VkDevice device, const void *info,
    const VkAllocationCallbacks *alloc, Handle *out)
{
    (void)info; (void)alloc;
    return create(device, PRIVATE_DATA_SLOT, out);
}
EXPORT VkResult CALL vkCreatePrivateDataSlotEXT(VkDevice device, const void *info,
    const VkAllocationCallbacks *alloc, Handle *out)
{
    return vkCreatePrivateDataSlot(device, info, alloc, out);
}
EXPORT void CALL vkDestroyPrivateDataSlot(VkDevice device, Handle id,
    const VkAllocationCallbacks *alloc)
{
    (void)alloc;
    for (unsigned i = 0; i < LENGTH(private_data); i++)
        if (private_data[i].slot == id) private_data[i].slot = 0;
    release(lookup(device, id, PRIVATE_DATA_SLOT));
}
EXPORT void CALL vkDestroyPrivateDataSlotEXT(VkDevice device, Handle id,
    const VkAllocationCallbacks *alloc)
{
    vkDestroyPrivateDataSlot(device, id, alloc);
}
EXPORT VkResult CALL vkSetPrivateData(VkDevice device, U32 object_type, Handle object,
    Handle slot, Size value)
{
    (void)object_type;
    if (!lookup(device, slot, PRIVATE_DATA_SLOT))
        return VK_ERROR_INITIALIZATION_FAILED;
    unsigned free_at = LENGTH(private_data);
    for (unsigned i = 0; i < LENGTH(private_data); i++) {
        if (private_data[i].slot == slot && private_data[i].object == object) {
            private_data[i].value = value;
            return VK_SUCCESS;
        }
        if (!private_data[i].slot && free_at == LENGTH(private_data)) free_at = i;
    }
    if (free_at == LENGTH(private_data)) return VK_ERROR_OUT_OF_HOST_MEMORY;
    private_data[free_at] = (struct PrivateData){object, slot, value};
    return VK_SUCCESS;
}
EXPORT VkResult CALL vkSetPrivateDataEXT(VkDevice device, U32 object_type, Handle object,
    Handle slot, Size value)
{
    return vkSetPrivateData(device, object_type, object, slot, value);
}
EXPORT void CALL vkGetPrivateData(VkDevice device, U32 object_type, Handle object,
    Handle slot, Size *out)
{
    (void)device; (void)object_type;
    *out = 0;
    for (unsigned i = 0; i < LENGTH(private_data); i++)
        if (private_data[i].slot == slot && private_data[i].object == object)
            *out = private_data[i].value;
}
EXPORT void CALL vkGetPrivateDataEXT(VkDevice device, U32 object_type, Handle object,
    Handle slot, Size *out)
{
    vkGetPrivateData(device, object_type, object, slot, out);
}

EXPORT Size CALL vkGetBufferOpaqueCaptureAddress(VkDevice device, const ObjectInfo *info)
{
    return vkGetBufferDeviceAddress(device, info);
}
EXPORT Size CALL vkGetBufferOpaqueCaptureAddressKHR(VkDevice device, const ObjectInfo *info)
{
    return vkGetBufferOpaqueCaptureAddress(device, info);
}
EXPORT Size CALL vkGetDeviceMemoryOpaqueCaptureAddress(VkDevice device, const ObjectInfo *info)
{
    (void)device; (void)info;
    return 0;
}
EXPORT Size CALL vkGetDeviceMemoryOpaqueCaptureAddressKHR(VkDevice device, const ObjectInfo *info)
{
    return vkGetDeviceMemoryOpaqueCaptureAddress(device, info);
}

EXPORT VkResult CALL vkGetDeviceGroupPresentCapabilitiesKHR(VkDevice device, Header *out)
{
    (void)device;
    /* presentMask[0] = 1, modes = LOCAL only. */
    unsigned char *p = (unsigned char *)out;
    memset(p + 16, 0, 152 - 16);
    put_u32(p, 16, 1);
    put_u32(p, 16 + 32 * 4, 1);
    return VK_SUCCESS;
}
EXPORT VkResult CALL vkGetDeviceGroupSurfacePresentModesKHR(VkDevice device, Handle surface,
    U32 *modes)
{
    (void)device;
    if (!lookup(NULL, surface, SURFACE)) return VK_ERROR_INITIALIZATION_FAILED;
    *modes = 1; /* VK_DEVICE_GROUP_PRESENT_MODE_LOCAL_BIT_KHR */
    return VK_SUCCESS;
}
EXPORT VkResult CALL vkGetSwapchainStatusKHR(VkDevice device, Handle swapchain)
{
    return lookup(device, swapchain, SWAPCHAIN) ? VK_SUCCESS
                                                : VK_ERROR_INITIALIZATION_FAILED;
}
EXPORT VkResult CALL vkReleaseSwapchainImagesKHR(VkDevice device, const void *info)
{
    /* VkReleaseSwapchainImagesInfoKHR: header, swapchain, count, indices. */
    const unsigned char *p = info;
    Handle swapchain;
    U32 count;
    const U32 *indices;
    memcpy(&swapchain, p + 16, 8);
    memcpy(&count, p + 24, 4);
    memcpy(&indices, p + 32, 8);
    Slot *s = lookup(device, swapchain, SWAPCHAIN);
    if (!s) return VK_ERROR_INITIALIZATION_FAILED;
    for (U32 i = 0; i < count; i++)
        if (indices[i] < s->size)
            s->data.swap.acquired &= ~(1u << indices[i]);
    return VK_SUCCESS;
}
EXPORT VkResult CALL vkReleaseSwapchainImagesEXT(VkDevice device, const void *info)
{
    return vkReleaseSwapchainImagesKHR(device, info);
}

EXPORT void CALL vkGetPhysicalDeviceFeatures2KHR(VkPhysicalDevice physical,
    VkPhysicalDeviceFeatures2 *out)
{
    vkGetPhysicalDeviceFeatures2(physical, out);
}

EXPORT void CALL vkGetPhysicalDeviceProperties2KHR(VkPhysicalDevice physical,
    VkPhysicalDeviceProperties2 *out)
{
    vkGetPhysicalDeviceProperties2(physical, out);
}

EXPORT void CALL vkGetPhysicalDeviceMemoryProperties2KHR(VkPhysicalDevice physical,
    VkPhysicalDeviceMemoryProperties2 *out)
{
    vkGetPhysicalDeviceMemoryProperties2(physical, out);
}

EXPORT void CALL vkGetPhysicalDeviceQueueFamilyProperties2KHR(VkPhysicalDevice physical,
    uint32_t *count, VkQueueFamilyProperties2 *out)
{
    vkGetPhysicalDeviceQueueFamilyProperties2(physical, count, out);
}

EXPORT VkResult CALL vkGetPhysicalDeviceImageFormatProperties2KHR(VkPhysicalDevice physical,
    const VkPhysicalDeviceImageFormatInfo2 *info, VkImageFormatProperties2 *out)
{
    return vkGetPhysicalDeviceImageFormatProperties2(physical, info, out);
}

EXPORT void CALL vkGetPhysicalDeviceFormatProperties2KHR(VkPhysicalDevice physical, VkFormat format,
    VkFormatProperties2 *out)
{
    vkGetPhysicalDeviceFormatProperties2(physical, format, out);
}

EXPORT void CALL vkGetPhysicalDeviceSparseImageFormatProperties2KHR(VkPhysicalDevice physical,
    const VkPhysicalDeviceSparseImageFormatInfo2 *info, uint32_t *count,
    VkSparseImageFormatProperties2 *out)
{
    vkGetPhysicalDeviceSparseImageFormatProperties2(physical, info, count, out);
}

EXPORT void CALL vkGetPhysicalDeviceExternalSemaphorePropertiesKHR(VkPhysicalDevice p,
    const void *info, Header *out)
{
    vkGetPhysicalDeviceExternalSemaphoreProperties(p, info, out);
}

EXPORT VkResult CALL vkBindBufferMemory2KHR(VkDevice d, U32 n, const BindInfo *infos)
{
    return vkBindBufferMemory2(d, n, infos);
}

EXPORT VkResult CALL vkBindImageMemory2KHR(VkDevice d, U32 n, const BindInfo *infos)
{
    return vkBindImageMemory2(d, n, infos);
}

EXPORT void CALL vkGetBufferMemoryRequirements2KHR(VkDevice d, const ObjectInfo *info,
    VkMemoryRequirements2 *out)
{
    vkGetBufferMemoryRequirements2(d, info, out);
}

EXPORT void CALL vkGetImageMemoryRequirements2KHR(VkDevice d, const ObjectInfo *info,
    VkMemoryRequirements2 *out)
{
    vkGetImageMemoryRequirements2(d, info, out);
}

EXPORT void CALL vkGetDeviceBufferMemoryRequirementsKHR(VkDevice d,
    const VkDeviceBufferMemoryRequirements *info, VkMemoryRequirements2 *out)
{
    vkGetDeviceBufferMemoryRequirements(d, info, out);
}

EXPORT void CALL vkGetDeviceImageMemoryRequirementsKHR(VkDevice d,
    const VkDeviceImageMemoryRequirements *info, VkMemoryRequirements2 *out)
{
    vkGetDeviceImageMemoryRequirements(d, info, out);
}

EXPORT void CALL vkGetImageSparseMemoryRequirements2KHR(VkDevice d, const void *image, U32 *count,
    void *out)
{
    vkGetImageSparseMemoryRequirements2(d, image, count, out);
}

EXPORT Size CALL vkGetBufferDeviceAddressKHR(VkDevice d, const ObjectInfo *info)
{
    return vkGetBufferDeviceAddress(d, info);
}

EXPORT void CALL vkGetDescriptorSetLayoutSupportKHR(VkDevice d, const void *ci,
    VkDescriptorSetLayoutSupport *out)
{
    vkGetDescriptorSetLayoutSupport(d, ci, out);
}

EXPORT VkResult CALL vkGetSemaphoreCounterValueKHR(VkDevice d, Handle id, Size *out)
{
    return vkGetSemaphoreCounterValue(d, id, out);
}

EXPORT VkResult CALL vkWaitSemaphoresKHR(VkDevice d, const VkSemaphoreWaitInfo *info, Size timeout)
{
    return vkWaitSemaphores(d, info, timeout);
}

EXPORT VkResult CALL vkSignalSemaphoreKHR(VkDevice d, const VkSemaphoreSignalInfo *info)
{
    return vkSignalSemaphore(d, info);
}

EXPORT VkResult CALL vkQueueSubmit2KHR(VkQueue q, U32 n, const VkSubmitInfo2 *infos, Handle fence)
{
    return vkQueueSubmit2(q, n, infos, fence);
}

EXPORT VkResult CALL vkCreateRenderPass2KHR(VkDevice d, const void *ci,
    const VkAllocationCallbacks *alloc, Handle *out)
{
    return vkCreateRenderPass2(d, ci, alloc, out);
}

EXPORT VkResult CALL vkCreateDescriptorUpdateTemplateKHR(VkDevice d, const void *ci,
    const VkAllocationCallbacks *alloc, Handle *out)
{
    return vkCreateDescriptorUpdateTemplate(d, ci, alloc, out);
}

EXPORT void CALL vkDestroyDescriptorUpdateTemplateKHR(VkDevice d, Handle id,
    const VkAllocationCallbacks *alloc)
{
    vkDestroyDescriptorUpdateTemplate(d, id, alloc);
}

EXPORT void CALL vkUpdateDescriptorSetWithTemplateKHR(VkDevice d, Handle id, Handle tpl,
    const void *data)
{
    vkUpdateDescriptorSetWithTemplate(d, id, tpl, data);
}

EXPORT void CALL vkCmdBeginRenderingKHR(VkCommandBuffer b, const VkRenderingInfo *info)
{
    vkCmdBeginRendering(b, info);
}

EXPORT void CALL vkCmdEndRenderingKHR(VkCommandBuffer b)
{
    vkCmdEndRendering(b);
}

EXPORT void CALL vkCmdDrawIndirectCountKHR(VkCommandBuffer b, Handle buffer, Size offset,
    Handle counts, Size countOffset, U32 maxCount, U32 stride)
{
    vkCmdDrawIndirectCount(b, buffer, offset, counts, countOffset, maxCount, stride);
}

EXPORT void CALL vkCmdDrawIndexedIndirectCountKHR(VkCommandBuffer b, Handle buffer, Size offset,
    Handle counts, Size countOffset, U32 maxCount, U32 stride)
{
    vkCmdDrawIndexedIndirectCount(b, buffer, offset, counts, countOffset, maxCount, stride);
}

EXPORT void CALL vkCmdBindIndexBuffer2KHR(VkCommandBuffer b, Handle buffer, Size offset, Size size,
    U32 type)
{
    vkCmdBindIndexBuffer2(b, buffer, offset, size, type);
}

EXPORT void CALL vkCmdPipelineBarrier2KHR(VkCommandBuffer b, const VkDependencyInfo *info)
{
    vkCmdPipelineBarrier2(b, info);
}

EXPORT void CALL vkCmdWriteTimestamp2KHR(VkCommandBuffer b, Size stages, Handle pool, U32 query)
{
    vkCmdWriteTimestamp2(b, stages, pool, query);
}

EXPORT void CALL vkCmdWaitEvents2KHR(VkCommandBuffer b, U32 count, const Handle *events,
    const VkDependencyInfo *deps)
{
    vkCmdWaitEvents2(b, count, events, deps);
}

EXPORT void CALL vkCmdSetEvent2KHR(VkCommandBuffer b, Handle event, const VkDependencyInfo *info)
{
    vkCmdSetEvent2(b, event, info);
}

EXPORT void CALL vkCmdResetEvent2KHR(VkCommandBuffer b, Handle event, Size stages)
{
    vkCmdResetEvent2(b, event, stages);
}

EXPORT void CALL vkCmdBindDescriptorSets2KHR(VkCommandBuffer b, const VkBindDescriptorSetsInfo *info)
{
    vkCmdBindDescriptorSets2(b, info);
}

EXPORT void CALL vkCmdPushConstants2KHR(VkCommandBuffer b, const VkPushConstantsInfo *info)
{
    vkCmdPushConstants2(b, info);
}

EXPORT void CALL vkCmdBeginRenderPass2KHR(VkCommandBuffer b, const VkRenderPassBeginInfo *info,
    const void *sub)
{
    vkCmdBeginRenderPass2(b, info, sub);
}

EXPORT void CALL vkCmdEndRenderPass2KHR(VkCommandBuffer b, const void *sub)
{
    vkCmdEndRenderPass2(b, sub);
}

EXPORT void CALL vkCmdNextSubpass2KHR(VkCommandBuffer b, const void *begin, const void *end)
{
    vkCmdNextSubpass2(b, begin, end);
}

EXPORT void CALL vkCmdCopyBuffer2KHR(VkCommandBuffer b, const VkCopyBufferInfo2 *info)
{
    vkCmdCopyBuffer2(b, info);
}

EXPORT void CALL vkCmdCopyImage2KHR(VkCommandBuffer b, const VkCopyImageInfo2 *info)
{
    vkCmdCopyImage2(b, info);
}

EXPORT void CALL vkCmdCopyBufferToImage2KHR(VkCommandBuffer b, const VkCopyBufferToImageInfo2 *info)
{
    vkCmdCopyBufferToImage2(b, info);
}

EXPORT void CALL vkCmdCopyImageToBuffer2KHR(VkCommandBuffer b, const VkCopyImageToBufferInfo2 *info)
{
    vkCmdCopyImageToBuffer2(b, info);
}

EXPORT void CALL vkCmdBlitImage2KHR(VkCommandBuffer b, const VkBlitImageInfo2 *info)
{
    vkCmdBlitImage2(b, info);
}

EXPORT void CALL vkCmdResolveImage2KHR(VkCommandBuffer b, const VkResolveImageInfo2 *info)
{
    vkCmdResolveImage2(b, info);
}

EXPORT void CALL vkCmdSetCullModeEXT(VkCommandBuffer b, U32 value)
{
    vkCmdSetCullMode(b, value);
}

EXPORT void CALL vkCmdSetFrontFaceEXT(VkCommandBuffer b, U32 value)
{
    vkCmdSetFrontFace(b, value);
}

EXPORT void CALL vkCmdSetPrimitiveTopologyEXT(VkCommandBuffer b, U32 value)
{
    vkCmdSetPrimitiveTopology(b, value);
}

EXPORT void CALL vkCmdSetDepthTestEnableEXT(VkCommandBuffer b, U32 value)
{
    vkCmdSetDepthTestEnable(b, value);
}

EXPORT void CALL vkCmdSetDepthWriteEnableEXT(VkCommandBuffer b, U32 value)
{
    vkCmdSetDepthWriteEnable(b, value);
}

EXPORT void CALL vkCmdSetDepthCompareOpEXT(VkCommandBuffer b, U32 value)
{
    vkCmdSetDepthCompareOp(b, value);
}

EXPORT void CALL vkCmdSetStencilTestEnableEXT(VkCommandBuffer b, U32 value)
{
    vkCmdSetStencilTestEnable(b, value);
}

EXPORT void CALL vkCmdSetRasterizerDiscardEnableEXT(VkCommandBuffer b, U32 value)
{
    vkCmdSetRasterizerDiscardEnable(b, value);
}

EXPORT void CALL vkCmdSetDepthBiasEnableEXT(VkCommandBuffer b, U32 value)
{
    vkCmdSetDepthBiasEnable(b, value);
}

EXPORT void CALL vkCmdSetPrimitiveRestartEnableEXT(VkCommandBuffer b, U32 value)
{
    vkCmdSetPrimitiveRestartEnable(b, value);
}

EXPORT void CALL vkCmdSetDepthBoundsTestEnableEXT(VkCommandBuffer b, U32 value)
{
    vkCmdSetDepthBoundsTestEnable(b, value);
}

EXPORT void CALL vkCmdSetStencilOpEXT(VkCommandBuffer b, U32 face, U32 fail, U32 pass, U32 depthFail,
    U32 compare)
{
    vkCmdSetStencilOp(b, face, fail, pass, depthFail, compare);
}

EXPORT void CALL vkCmdSetViewportWithCountEXT(VkCommandBuffer b, U32 n, const void *values)
{
    vkCmdSetViewportWithCount(b, n, values);
}

EXPORT void CALL vkCmdSetScissorWithCountEXT(VkCommandBuffer b, U32 n, const void *values)
{
    vkCmdSetScissorWithCount(b, n, values);
}

EXPORT void CALL vkCmdBindVertexBuffers2EXT(VkCommandBuffer b, U32 first, U32 count,
    const Handle *buffers, const Size *offsets, const Size *sizes, const Size *strides)
{
    vkCmdBindVertexBuffers2(b, first, count, buffers, offsets, sizes, strides);
}

EXPORT void CALL vkResetQueryPoolEXT(VkDevice d, Handle pool, U32 first, U32 n)
{
    vkResetQueryPool(d, pool, first, n);
}

enum Scope { GLOBAL = 1, INSTANCE = 2, PHYSICAL = 4, DEVICE = 8 };
typedef struct { const char *name; PFN_vkVoidFunction function; unsigned scope; } Entry;
#define ENTRY(scope, fn) {#fn, (PFN_vkVoidFunction)fn, scope}
static const Entry entries[] = {
    ENTRY(GLOBAL, vkCreateInstance),
    ENTRY(GLOBAL, vkEnumerateInstanceExtensionProperties),
    ENTRY(GLOBAL, vkEnumerateInstanceLayerProperties),
    ENTRY(GLOBAL, vkEnumerateInstanceVersion),
    ENTRY(GLOBAL, vkGetInstanceProcAddr),
    ENTRY(INSTANCE, vkCreateDebugUtilsMessengerEXT),
    ENTRY(INSTANCE, vkCreateWin32SurfaceKHR),
    ENTRY(INSTANCE, vkDestroyDebugUtilsMessengerEXT),
    ENTRY(INSTANCE, vkDestroyInstance),
    ENTRY(INSTANCE, vkDestroySurfaceKHR),
    ENTRY(INSTANCE, vkEnumeratePhysicalDeviceGroups),
    ENTRY(INSTANCE, vkEnumeratePhysicalDeviceGroupsKHR),
    ENTRY(INSTANCE, vkSubmitDebugUtilsMessageEXT),
    ENTRY(PHYSICAL, vkCreateDevice),
    ENTRY(PHYSICAL, vkEnumerateDeviceExtensionProperties),
    ENTRY(PHYSICAL, vkEnumerateDeviceLayerProperties),
    ENTRY(PHYSICAL, vkEnumeratePhysicalDevices),
    ENTRY(PHYSICAL, vkGetPhysicalDeviceCalibrateableTimeDomainsEXT),
    ENTRY(PHYSICAL, vkGetPhysicalDeviceCalibrateableTimeDomainsKHR),
    ENTRY(PHYSICAL, vkGetPhysicalDeviceExternalBufferProperties),
    ENTRY(PHYSICAL, vkGetPhysicalDeviceExternalBufferPropertiesKHR),
    ENTRY(PHYSICAL, vkGetPhysicalDeviceExternalFenceProperties),
    ENTRY(PHYSICAL, vkGetPhysicalDeviceExternalFencePropertiesKHR),
    ENTRY(PHYSICAL, vkGetPhysicalDeviceExternalSemaphoreProperties),
    ENTRY(PHYSICAL, vkGetPhysicalDeviceExternalSemaphorePropertiesKHR),
    ENTRY(PHYSICAL, vkGetPhysicalDeviceFeatures),
    ENTRY(PHYSICAL, vkGetPhysicalDeviceFeatures2),
    ENTRY(PHYSICAL, vkGetPhysicalDeviceFeatures2KHR),
    ENTRY(PHYSICAL, vkGetPhysicalDeviceFormatProperties),
    ENTRY(PHYSICAL, vkGetPhysicalDeviceFormatProperties2),
    ENTRY(PHYSICAL, vkGetPhysicalDeviceFormatProperties2KHR),
    ENTRY(PHYSICAL, vkGetPhysicalDeviceImageFormatProperties),
    ENTRY(PHYSICAL, vkGetPhysicalDeviceImageFormatProperties2),
    ENTRY(PHYSICAL, vkGetPhysicalDeviceImageFormatProperties2KHR),
    ENTRY(PHYSICAL, vkGetPhysicalDeviceMemoryProperties),
    ENTRY(PHYSICAL, vkGetPhysicalDeviceMemoryProperties2),
    ENTRY(PHYSICAL, vkGetPhysicalDeviceMemoryProperties2KHR),
    ENTRY(PHYSICAL, vkGetPhysicalDeviceMultisamplePropertiesEXT),
    ENTRY(PHYSICAL, vkGetPhysicalDeviceProperties),
    ENTRY(PHYSICAL, vkGetPhysicalDeviceProperties2),
    ENTRY(PHYSICAL, vkGetPhysicalDeviceProperties2KHR),
    ENTRY(PHYSICAL, vkGetPhysicalDeviceQueueFamilyProperties),
    ENTRY(PHYSICAL, vkGetPhysicalDeviceQueueFamilyProperties2),
    ENTRY(PHYSICAL, vkGetPhysicalDeviceQueueFamilyProperties2KHR),
    ENTRY(PHYSICAL, vkGetPhysicalDeviceSparseImageFormatProperties),
    ENTRY(PHYSICAL, vkGetPhysicalDeviceSparseImageFormatProperties2),
    ENTRY(PHYSICAL, vkGetPhysicalDeviceSparseImageFormatProperties2KHR),
    ENTRY(PHYSICAL, vkGetPhysicalDeviceSurfaceCapabilities2KHR),
    ENTRY(PHYSICAL, vkGetPhysicalDeviceSurfaceCapabilitiesKHR),
    ENTRY(PHYSICAL, vkGetPhysicalDeviceSurfaceFormats2KHR),
    ENTRY(PHYSICAL, vkGetPhysicalDeviceSurfaceFormatsKHR),
    ENTRY(PHYSICAL, vkGetPhysicalDeviceSurfacePresentModesKHR),
    ENTRY(PHYSICAL, vkGetPhysicalDevicePresentRectanglesKHR),
    ENTRY(PHYSICAL, vkGetPhysicalDeviceSurfaceSupportKHR),
    ENTRY(PHYSICAL, vkGetPhysicalDeviceToolProperties),
    ENTRY(PHYSICAL, vkGetPhysicalDeviceToolPropertiesEXT),
    ENTRY(PHYSICAL, vkGetPhysicalDeviceWin32PresentationSupportKHR),
    ENTRY(DEVICE, vkAcquireNextImage2KHR),
    ENTRY(DEVICE, vkAcquireNextImageKHR),
    ENTRY(DEVICE, vkAllocateCommandBuffers),
    ENTRY(DEVICE, vkAllocateDescriptorSets),
    ENTRY(DEVICE, vkAllocateMemory),
    ENTRY(DEVICE, vkBeginCommandBuffer),
    ENTRY(DEVICE, vkBindBufferMemory),
    ENTRY(DEVICE, vkBindBufferMemory2),
    ENTRY(DEVICE, vkBindBufferMemory2KHR),
    ENTRY(DEVICE, vkBindImageMemory),
    ENTRY(DEVICE, vkBindImageMemory2),
    ENTRY(DEVICE, vkBindImageMemory2KHR),
    ENTRY(DEVICE, vkCmdBeginDebugUtilsLabelEXT),
    ENTRY(DEVICE, vkCmdBeginQuery),
    ENTRY(DEVICE, vkCmdBeginRenderPass),
    ENTRY(DEVICE, vkCmdBeginRenderPass2),
    ENTRY(DEVICE, vkCmdBeginRenderPass2KHR),
    ENTRY(DEVICE, vkCmdBeginRendering),
    ENTRY(DEVICE, vkCmdBeginRenderingKHR),
    ENTRY(DEVICE, vkCmdBindDescriptorBufferEmbeddedSamplers2EXT),
    ENTRY(DEVICE, vkCmdBindDescriptorSets),
    ENTRY(DEVICE, vkCmdBindDescriptorSets2),
    ENTRY(DEVICE, vkCmdBindDescriptorSets2KHR),
    ENTRY(DEVICE, vkCmdBindIndexBuffer),
    ENTRY(DEVICE, vkCmdBindIndexBuffer2),
    ENTRY(DEVICE, vkCmdBindIndexBuffer2KHR),
    ENTRY(DEVICE, vkCmdBindPipeline),
    ENTRY(DEVICE, vkCmdBindVertexBuffers),
    ENTRY(DEVICE, vkCmdBindVertexBuffers2),
    ENTRY(DEVICE, vkCmdBindVertexBuffers2EXT),
    ENTRY(DEVICE, vkCmdBlitImage),
    ENTRY(DEVICE, vkCmdBlitImage2),
    ENTRY(DEVICE, vkCmdBlitImage2KHR),
    ENTRY(DEVICE, vkCmdClearAttachments),
    ENTRY(DEVICE, vkCmdClearColorImage),
    ENTRY(DEVICE, vkCmdClearDepthStencilImage),
    ENTRY(DEVICE, vkCmdCopyBuffer),
    ENTRY(DEVICE, vkCmdCopyBuffer2),
    ENTRY(DEVICE, vkCmdCopyBuffer2KHR),
    ENTRY(DEVICE, vkCmdCopyBufferToImage),
    ENTRY(DEVICE, vkCmdCopyBufferToImage2),
    ENTRY(DEVICE, vkCmdCopyBufferToImage2KHR),
    ENTRY(DEVICE, vkCmdCopyImage),
    ENTRY(DEVICE, vkCmdCopyImage2),
    ENTRY(DEVICE, vkCmdCopyImage2KHR),
    ENTRY(DEVICE, vkCmdCopyImageToBuffer),
    ENTRY(DEVICE, vkCmdCopyImageToBuffer2),
    ENTRY(DEVICE, vkCmdCopyImageToBuffer2KHR),
    ENTRY(DEVICE, vkCmdCopyQueryPoolResults),
    ENTRY(DEVICE, vkCmdDebugMarkerBeginEXT),
    ENTRY(DEVICE, vkCmdDebugMarkerEndEXT),
    ENTRY(DEVICE, vkCmdDebugMarkerInsertEXT),
    ENTRY(DEVICE, vkCmdDispatch),
    ENTRY(DEVICE, vkCmdDispatchIndirect),
    ENTRY(DEVICE, vkCmdDraw),
    ENTRY(DEVICE, vkCmdDrawIndexed),
    ENTRY(DEVICE, vkCmdDrawIndexedIndirect),
    ENTRY(DEVICE, vkCmdDrawIndexedIndirectCount),
    ENTRY(DEVICE, vkCmdDrawIndexedIndirectCountKHR),
    ENTRY(DEVICE, vkCmdDrawIndirect),
    ENTRY(DEVICE, vkCmdDrawIndirectCount),
    ENTRY(DEVICE, vkCmdDrawIndirectCountKHR),
    ENTRY(DEVICE, vkCmdEndDebugUtilsLabelEXT),
    ENTRY(DEVICE, vkCmdEndQuery),
    ENTRY(DEVICE, vkCmdEndRenderPass),
    ENTRY(DEVICE, vkCmdEndRenderPass2),
    ENTRY(DEVICE, vkCmdEndRenderPass2KHR),
    ENTRY(DEVICE, vkCmdEndRendering),
    ENTRY(DEVICE, vkCmdEndRenderingKHR),
    ENTRY(DEVICE, vkCmdExecuteCommands),
    ENTRY(DEVICE, vkCmdFillBuffer),
    ENTRY(DEVICE, vkCmdInsertDebugUtilsLabelEXT),
    ENTRY(DEVICE, vkCmdNextSubpass),
    ENTRY(DEVICE, vkCmdNextSubpass2),
    ENTRY(DEVICE, vkCmdNextSubpass2KHR),
    ENTRY(DEVICE, vkCmdPipelineBarrier),
    ENTRY(DEVICE, vkCmdPipelineBarrier2),
    ENTRY(DEVICE, vkCmdPipelineBarrier2KHR),
    ENTRY(DEVICE, vkCmdPushConstants),
    ENTRY(DEVICE, vkCmdPushConstants2),
    ENTRY(DEVICE, vkCmdPushConstants2KHR),
    ENTRY(DEVICE, vkCmdResetEvent),
    ENTRY(DEVICE, vkCmdResetEvent2),
    ENTRY(DEVICE, vkCmdResetEvent2KHR),
    ENTRY(DEVICE, vkCmdResetQueryPool),
    ENTRY(DEVICE, vkCmdResolveImage),
    ENTRY(DEVICE, vkCmdResolveImage2),
    ENTRY(DEVICE, vkCmdResolveImage2KHR),
    ENTRY(DEVICE, vkCmdSetBlendConstants),
    ENTRY(DEVICE, vkCmdSetColorBlendAdvancedEXT),
    ENTRY(DEVICE, vkCmdSetCullMode),
    ENTRY(DEVICE, vkCmdSetCullModeEXT),
    ENTRY(DEVICE, vkCmdSetDepthBias),
    ENTRY(DEVICE, vkCmdSetDepthBiasEnable),
    ENTRY(DEVICE, vkCmdSetDepthBiasEnableEXT),
    ENTRY(DEVICE, vkCmdSetDepthBounds),
    ENTRY(DEVICE, vkCmdSetDepthBoundsTestEnable),
    ENTRY(DEVICE, vkCmdSetDepthBoundsTestEnableEXT),
    ENTRY(DEVICE, vkCmdSetDepthCompareOp),
    ENTRY(DEVICE, vkCmdSetDepthCompareOpEXT),
    ENTRY(DEVICE, vkCmdSetDepthTestEnable),
    ENTRY(DEVICE, vkCmdSetDepthTestEnableEXT),
    ENTRY(DEVICE, vkCmdSetDepthWriteEnable),
    ENTRY(DEVICE, vkCmdSetDepthWriteEnableEXT),
    ENTRY(DEVICE, vkCmdSetDescriptorBufferOffsets2EXT),
    ENTRY(DEVICE, vkCmdSetEvent),
    ENTRY(DEVICE, vkCmdSetEvent2),
    ENTRY(DEVICE, vkCmdSetEvent2KHR),
    ENTRY(DEVICE, vkCmdSetFrontFace),
    ENTRY(DEVICE, vkCmdSetFrontFaceEXT),
    ENTRY(DEVICE, vkCmdSetLineWidth),
    ENTRY(DEVICE, vkCmdSetLogicOpEXT),
    ENTRY(DEVICE, vkCmdSetPrimitiveRestartEnable),
    ENTRY(DEVICE, vkCmdSetPrimitiveRestartEnableEXT),
    ENTRY(DEVICE, vkCmdSetPrimitiveTopology),
    ENTRY(DEVICE, vkCmdSetPrimitiveTopologyEXT),
    ENTRY(DEVICE, vkCmdSetProvokingVertexModeEXT),
    ENTRY(DEVICE, vkCmdSetRasterizerDiscardEnable),
    ENTRY(DEVICE, vkCmdSetRasterizerDiscardEnableEXT),
    ENTRY(DEVICE, vkCmdSetRenderingAttachmentLocationsKHR),
    ENTRY(DEVICE, vkCmdSetRenderingInputAttachmentIndicesKHR),
    ENTRY(DEVICE, vkCmdSetRepresentativeFragmentTestEnableNV),
    ENTRY(DEVICE, vkCmdSetSampleLocationsEXT),
    ENTRY(DEVICE, vkCmdSetScissor),
    ENTRY(DEVICE, vkCmdSetScissorWithCount),
    ENTRY(DEVICE, vkCmdSetScissorWithCountEXT),
    ENTRY(DEVICE, vkCmdSetShadingRateImageEnableNV),
    ENTRY(DEVICE, vkCmdSetStencilCompareMask),
    ENTRY(DEVICE, vkCmdSetStencilOp),
    ENTRY(DEVICE, vkCmdSetStencilOpEXT),
    ENTRY(DEVICE, vkCmdSetStencilReference),
    ENTRY(DEVICE, vkCmdSetStencilTestEnable),
    ENTRY(DEVICE, vkCmdSetStencilTestEnableEXT),
    ENTRY(DEVICE, vkCmdSetStencilWriteMask),
    ENTRY(DEVICE, vkCmdSetViewport),
    ENTRY(DEVICE, vkCmdSetViewportSwizzleNV),
    ENTRY(DEVICE, vkCmdSetViewportWScalingEnableNV),
    ENTRY(DEVICE, vkCmdSetViewportWithCount),
    ENTRY(DEVICE, vkCmdSetViewportWithCountEXT),
    ENTRY(DEVICE, vkCmdUpdateBuffer),
    ENTRY(DEVICE, vkCmdWaitEvents),
    ENTRY(DEVICE, vkCmdWaitEvents2),
    ENTRY(DEVICE, vkCmdWaitEvents2KHR),
    ENTRY(DEVICE, vkCmdWriteTimestamp),
    ENTRY(DEVICE, vkCmdWriteTimestamp2),
    ENTRY(DEVICE, vkCmdWriteTimestamp2KHR),
    ENTRY(DEVICE, vkCopyImageToImageEXT),
    ENTRY(DEVICE, vkCopyImageToMemoryEXT),
    ENTRY(DEVICE, vkCopyMemoryToImageEXT),
    ENTRY(DEVICE, vkCreateBuffer),
    ENTRY(DEVICE, vkCreateBufferView),
    ENTRY(DEVICE, vkCreateCommandPool),
    ENTRY(DEVICE, vkCreateComputePipelines),
    ENTRY(DEVICE, vkCreateDeferredOperationKHR),
    ENTRY(DEVICE, vkCreateDescriptorPool),
    ENTRY(DEVICE, vkCreateDescriptorSetLayout),
    ENTRY(DEVICE, vkCreateDescriptorUpdateTemplate),
    ENTRY(DEVICE, vkCreateDescriptorUpdateTemplateKHR),
    ENTRY(DEVICE, vkCreateEvent),
    ENTRY(DEVICE, vkCreateFence),
    ENTRY(DEVICE, vkCreateFramebuffer),
    ENTRY(DEVICE, vkCreateGraphicsPipelines),
    ENTRY(DEVICE, vkCreateImage),
    ENTRY(DEVICE, vkCreateImageView),
    ENTRY(DEVICE, vkCreatePipelineCache),
    ENTRY(DEVICE, vkCreatePipelineLayout),
    ENTRY(DEVICE, vkCreateQueryPool),
    ENTRY(DEVICE, vkCreateRenderPass),
    ENTRY(DEVICE, vkCreateRenderPass2),
    ENTRY(DEVICE, vkCreateRenderPass2KHR),
    ENTRY(DEVICE, vkCreateSampler),
    ENTRY(DEVICE, vkCreateSemaphore),
    ENTRY(DEVICE, vkCreateShaderModule),
    ENTRY(DEVICE, vkCreateSwapchainKHR),
    ENTRY(DEVICE, vkDebugMarkerSetObjectNameEXT),
    ENTRY(DEVICE, vkDebugMarkerSetObjectTagEXT),
    ENTRY(DEVICE, vkDeferredOperationJoinKHR),
    ENTRY(DEVICE, vkDestroyBuffer),
    ENTRY(DEVICE, vkDestroyBufferView),
    ENTRY(DEVICE, vkDestroyCommandPool),
    ENTRY(DEVICE, vkDestroyDeferredOperationKHR),
    ENTRY(DEVICE, vkDestroyDescriptorPool),
    ENTRY(DEVICE, vkDestroyDescriptorSetLayout),
    ENTRY(DEVICE, vkDestroyDescriptorUpdateTemplate),
    ENTRY(DEVICE, vkDestroyDescriptorUpdateTemplateKHR),
    ENTRY(DEVICE, vkDestroyDevice),
    ENTRY(DEVICE, vkDestroyEvent),
    ENTRY(DEVICE, vkDestroyFence),
    ENTRY(DEVICE, vkDestroyFramebuffer),
    ENTRY(DEVICE, vkDestroyImage),
    ENTRY(DEVICE, vkDestroyImageView),
    ENTRY(DEVICE, vkDestroyPipeline),
    ENTRY(DEVICE, vkDestroyPipelineCache),
    ENTRY(DEVICE, vkDestroyPipelineLayout),
    ENTRY(DEVICE, vkDestroyQueryPool),
    ENTRY(DEVICE, vkDestroyRenderPass),
    ENTRY(DEVICE, vkDestroySampler),
    ENTRY(DEVICE, vkDestroySemaphore),
    ENTRY(DEVICE, vkDestroyShaderModule),
    ENTRY(DEVICE, vkDestroySwapchainKHR),
    ENTRY(DEVICE, vkDeviceWaitIdle),
    ENTRY(DEVICE, vkEndCommandBuffer),
    ENTRY(DEVICE, vkFlushMappedMemoryRanges),
    ENTRY(DEVICE, vkFreeCommandBuffers),
    ENTRY(DEVICE, vkFreeDescriptorSets),
    ENTRY(DEVICE, vkFreeMemory),
    ENTRY(DEVICE, vkGetBufferDeviceAddress),
    ENTRY(DEVICE, vkGetBufferDeviceAddressEXT),
    ENTRY(DEVICE, vkGetBufferDeviceAddressKHR),
    ENTRY(DEVICE, vkGetBufferMemoryRequirements),
    ENTRY(DEVICE, vkGetBufferMemoryRequirements2),
    ENTRY(DEVICE, vkGetBufferMemoryRequirements2KHR),
    ENTRY(DEVICE, vkGetDescriptorSetLayoutSupport),
    ENTRY(DEVICE, vkGetDescriptorSetLayoutSupportKHR),
    ENTRY(DEVICE, vkGetDeviceBufferMemoryRequirements),
    ENTRY(DEVICE, vkGetDeviceBufferMemoryRequirementsKHR),
    ENTRY(DEVICE, vkGetDeviceGroupPeerMemoryFeaturesKHR),
    ENTRY(DEVICE, vkGetDeviceImageMemoryRequirements),
    ENTRY(DEVICE, vkGetDeviceImageMemoryRequirementsKHR),
    ENTRY(DEVICE, vkGetDeviceImageSparseMemoryRequirements),
    ENTRY(DEVICE, vkGetDeviceImageSparseMemoryRequirementsKHR),
    ENTRY(DEVICE, vkGetDeviceMemoryCommitment),
    ENTRY(DEVICE, vkGetDeviceProcAddr),
    ENTRY(DEVICE, vkGetDeviceQueue),
    ENTRY(DEVICE, vkGetDeviceQueue2),
    ENTRY(DEVICE, vkGetEventStatus),
    ENTRY(DEVICE, vkGetFenceStatus),
    ENTRY(DEVICE, vkGetImageMemoryRequirements),
    ENTRY(DEVICE, vkGetImageMemoryRequirements2),
    ENTRY(DEVICE, vkGetImageMemoryRequirements2KHR),
    ENTRY(DEVICE, vkGetImageSparseMemoryRequirements),
    ENTRY(DEVICE, vkGetImageSparseMemoryRequirements2),
    ENTRY(DEVICE, vkGetImageSparseMemoryRequirements2KHR),
    ENTRY(DEVICE, vkGetDeviceImageSubresourceLayout),
    ENTRY(DEVICE, vkGetDeviceImageSubresourceLayoutKHR),
    ENTRY(DEVICE, vkGetImageSubresourceLayout),
    ENTRY(DEVICE, vkGetImageSubresourceLayout2EXT),
    ENTRY(DEVICE, vkGetImageSubresourceLayout2KHR),
    ENTRY(DEVICE, vkGetMemoryHostPointerPropertiesEXT),
    ENTRY(DEVICE, vkGetPastPresentationTimingGOOGLE),
    ENTRY(DEVICE, vkGetPipelineCacheData),
    ENTRY(DEVICE, vkGetQueryPoolResults),
    ENTRY(DEVICE, vkGetRefreshCycleDurationGOOGLE),
    ENTRY(DEVICE, vkGetRenderAreaGranularity),
    ENTRY(DEVICE, vkGetRenderingAreaGranularityKHR),
    ENTRY(DEVICE, vkGetSemaphoreCounterValue),
    ENTRY(DEVICE, vkGetSemaphoreCounterValueKHR),
    ENTRY(DEVICE, vkGetSwapchainImagesKHR),
    ENTRY(DEVICE, vkInvalidateMappedMemoryRanges),
    ENTRY(DEVICE, vkMapMemory),
    ENTRY(DEVICE, vkMapMemory2KHR),
    ENTRY(DEVICE, vkMergePipelineCaches),
    ENTRY(DEVICE, vkQueueBeginDebugUtilsLabelEXT),
    ENTRY(DEVICE, vkQueueBindSparse),
    ENTRY(DEVICE, vkQueueEndDebugUtilsLabelEXT),
    ENTRY(DEVICE, vkQueueInsertDebugUtilsLabelEXT),
    ENTRY(DEVICE, vkQueuePresentKHR),
    ENTRY(DEVICE, vkQueueSubmit),
    ENTRY(DEVICE, vkQueueSubmit2),
    ENTRY(DEVICE, vkQueueSubmit2KHR),
    ENTRY(DEVICE, vkQueueWaitIdle),
    ENTRY(DEVICE, vkResetCommandBuffer),
    ENTRY(DEVICE, vkResetCommandPool),
    ENTRY(DEVICE, vkResetDescriptorPool),
    ENTRY(DEVICE, vkResetEvent),
    ENTRY(DEVICE, vkResetFences),
    ENTRY(DEVICE, vkResetQueryPool),
    ENTRY(DEVICE, vkResetQueryPoolEXT),
    ENTRY(DEVICE, vkSetDebugUtilsObjectNameEXT),
    ENTRY(DEVICE, vkSetDebugUtilsObjectTagEXT),
    ENTRY(DEVICE, vkSetEvent),
    ENTRY(DEVICE, vkSetHdrMetadataEXT),
    ENTRY(DEVICE, vkSignalSemaphore),
    ENTRY(DEVICE, vkSignalSemaphoreKHR),
    ENTRY(DEVICE, vkTransitionImageLayoutEXT),
    ENTRY(DEVICE, vkUnmapMemory),
    ENTRY(DEVICE, vkUnmapMemory2KHR),
    ENTRY(DEVICE, vkUpdateDescriptorSetWithTemplate),
    ENTRY(DEVICE, vkUpdateDescriptorSetWithTemplateKHR),
    ENTRY(DEVICE, vkUpdateDescriptorSets),
    ENTRY(DEVICE, vkWaitForFences),
    ENTRY(DEVICE, vkWaitForPresent2KHR),
    ENTRY(DEVICE, vkWaitForPresentKHR),
    ENTRY(DEVICE, vkWaitSemaphores),
    ENTRY(DEVICE, vkWaitSemaphoresKHR),
    ENTRY(DEVICE, vkCmdDispatchBase),
    ENTRY(DEVICE, vkCmdDispatchBaseKHR),
    ENTRY(DEVICE, vkCmdPushDescriptorSet2KHR),
    ENTRY(DEVICE, vkCmdPushDescriptorSetKHR),
    ENTRY(DEVICE, vkCmdPushDescriptorSetWithTemplate2KHR),
    ENTRY(DEVICE, vkCmdPushDescriptorSetWithTemplateKHR),
    ENTRY(DEVICE, vkCmdSetAlphaToCoverageEnableEXT),
    ENTRY(DEVICE, vkCmdSetAlphaToOneEnableEXT),
    ENTRY(DEVICE, vkCmdSetColorBlendEnableEXT),
    ENTRY(DEVICE, vkCmdSetColorBlendEquationEXT),
    ENTRY(DEVICE, vkCmdSetColorWriteMaskEXT),
    ENTRY(DEVICE, vkCmdSetConservativeRasterizationModeEXT),
    ENTRY(DEVICE, vkCmdSetCoverageModulationModeNV),
    ENTRY(DEVICE, vkCmdSetCoverageModulationTableEnableNV),
    ENTRY(DEVICE, vkCmdSetCoverageModulationTableNV),
    ENTRY(DEVICE, vkCmdSetCoverageReductionModeNV),
    ENTRY(DEVICE, vkCmdSetCoverageToColorEnableNV),
    ENTRY(DEVICE, vkCmdSetCoverageToColorLocationNV),
    ENTRY(DEVICE, vkCmdSetDepthBias2EXT),
    ENTRY(DEVICE, vkCmdSetDepthClampEnableEXT),
    ENTRY(DEVICE, vkCmdSetDepthClipEnableEXT),
    ENTRY(DEVICE, vkCmdSetDepthClipNegativeOneToOneEXT),
    ENTRY(DEVICE, vkCmdSetDeviceMask),
    ENTRY(DEVICE, vkCmdSetDeviceMaskKHR),
    ENTRY(DEVICE, vkCmdSetExtraPrimitiveOverestimationSizeEXT),
    ENTRY(DEVICE, vkCmdSetLineRasterizationModeEXT),
    ENTRY(DEVICE, vkCmdSetLineStippleEXT),
    ENTRY(DEVICE, vkCmdSetLineStippleEnableEXT),
    ENTRY(DEVICE, vkCmdSetLineStippleKHR),
    ENTRY(DEVICE, vkCmdSetLogicOpEnableEXT),
    ENTRY(DEVICE, vkCmdSetPatchControlPointsEXT),
    ENTRY(DEVICE, vkCmdSetPolygonModeEXT),
    ENTRY(DEVICE, vkCmdSetRasterizationSamplesEXT),
    ENTRY(DEVICE, vkCmdSetRasterizationStreamEXT),
    ENTRY(DEVICE, vkCmdSetSampleLocationsEnableEXT),
    ENTRY(DEVICE, vkCmdSetSampleMaskEXT),
    ENTRY(DEVICE, vkCmdSetTessellationDomainOriginEXT),
    ENTRY(DEVICE, vkCreatePrivateDataSlot),
    ENTRY(DEVICE, vkCreatePrivateDataSlotEXT),
    ENTRY(DEVICE, vkCreateSamplerYcbcrConversion),
    ENTRY(DEVICE, vkCreateSamplerYcbcrConversionKHR),
    ENTRY(DEVICE, vkDestroyPrivateDataSlot),
    ENTRY(DEVICE, vkDestroyPrivateDataSlotEXT),
    ENTRY(DEVICE, vkDestroySamplerYcbcrConversion),
    ENTRY(DEVICE, vkDestroySamplerYcbcrConversionKHR),
    ENTRY(DEVICE, vkGetBufferOpaqueCaptureAddress),
    ENTRY(DEVICE, vkGetBufferOpaqueCaptureAddressKHR),
    ENTRY(DEVICE, vkGetCalibratedTimestampsEXT),
    ENTRY(DEVICE, vkGetCalibratedTimestampsKHR),
    ENTRY(DEVICE, vkGetDeferredOperationMaxConcurrencyKHR),
    ENTRY(DEVICE, vkGetDeferredOperationResultKHR),
    ENTRY(DEVICE, vkGetDeviceGroupPresentCapabilitiesKHR),
    ENTRY(DEVICE, vkGetDeviceGroupSurfacePresentModesKHR),
    ENTRY(DEVICE, vkGetDeviceMemoryOpaqueCaptureAddress),
    ENTRY(DEVICE, vkGetDeviceMemoryOpaqueCaptureAddressKHR),
    ENTRY(DEVICE, vkGetPrivateData),
    ENTRY(DEVICE, vkGetPrivateDataEXT),
    ENTRY(DEVICE, vkGetSwapchainStatusKHR),
    ENTRY(DEVICE, vkReleaseSwapchainImagesEXT),
    ENTRY(DEVICE, vkReleaseSwapchainImagesKHR),
    ENTRY(DEVICE, vkSetPrivateData),
    ENTRY(DEVICE, vkSetPrivateDataEXT),
    ENTRY(DEVICE, vkTrimCommandPool),
    ENTRY(DEVICE, vkTrimCommandPoolKHR),
};

static PFN_vkVoidFunction proc(const char *name, unsigned scope)
{
    if (name)
        for (unsigned i = 0; i < LENGTH(entries); i++)
            if ((entries[i].scope & scope) && !strcmp(entries[i].name, name))
                return entries[i].function;
    return NULL;
}

EXPORT PFN_vkVoidFunction CALL vkGetInstanceProcAddr(VkInstance instance, const char *name)
{
    return proc(name, instance ? GLOBAL | INSTANCE | PHYSICAL | DEVICE : GLOBAL);
}
EXPORT PFN_vkVoidFunction CALL vk_icdGetInstanceProcAddr(VkInstance instance, const char *name)
{
    return proc(name, instance ? GLOBAL | INSTANCE | PHYSICAL | DEVICE : GLOBAL);
}
EXPORT PFN_vkVoidFunction CALL vkGetDeviceProcAddr(VkDevice device, const char *name)
{
    return device ? proc(name, DEVICE) : NULL;
}
EXPORT PFN_vkVoidFunction CALL vk_icdGetPhysicalDeviceProcAddr(VkInstance instance, const char *name)
{
    return instance ? proc(name, PHYSICAL) : NULL;
}
