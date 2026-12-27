/* WinRT in Wine supplies a dummy voice and silent streams. Keep its voice list,
 * options and async operations, but also read the text through Linda. */
#define COBJMACROS
#define INITGUID
#define WIDL_using_Windows_Media_SpeechSynthesis
#include <windows.h>
#include <winstring.h>
#include <activation.h>
#include <windows.media.speechsynthesis.h>
#include <stdio.h>

static SRWLOCK lock = SRWLOCK_INIT;
extern IMAGE_DOS_HEADER __ImageBase;
static HMODULE client;

static HMODULE load_client(void)
{
    WCHAR path[MAX_PATH];
    DWORD n = GetModuleFileNameW((HMODULE)&__ImageBase, path, MAX_PATH);
    if (!n || n >= MAX_PATH) return NULL;
    WCHAR *name = wcsrchr(path, '\\');
    if (!name || ++name - path + ARRAYSIZE(L"nvdaControllerClient64.dll") > MAX_PATH) return NULL;
    wcscpy(name, L"nvdaControllerClient64.dll");
    return LoadLibraryW(path);
}

static DWORD (WINAPI *speak)(const WCHAR *);

/* Strip SSML markup, including quoted attributes. Decode once, after recognizing tags. */
static void plain(WCHAR *s)
{
    WCHAR *out = s, *start = s;
    while (*s) {
        if (*s == '<') {
            WCHAR quote = 0;
            while (*++s) {
                if (quote) {
                    if (*s == quote) quote = 0;
                } else if (*s == '"' || *s == 39) quote = *s;
                else if (*s == '>') break;
            }
            if (*s) s++;
            if (out > start && out[-1] != ' ') *out++ = ' ';
        } else if (*s == '&') {
            static const WCHAR *names[] = {L"&amp;", L"&lt;", L"&gt;", L"&quot;", L"&apos;"};
            unsigned i;
            for (i = 0; i < ARRAYSIZE(names); ++i) {
                size_t n = wcslen(names[i]);
                if (!wcsncmp(s, names[i], n)) {
                    *out++ = L"&<>\"'"[i];
                    s += n;
                    break;
                }
            }
            if (i == ARRAYSIZE(names)) *out++ = *s++;
        } else *out++ = *s++;
    }
    while (out > start && out[-1] == ' ') --out;
    *out = 0;
}

static void read_text(HSTRING value, BOOL xml)
{
    const WCHAR *text = WindowsGetStringRawBuffer(value, NULL);
    WCHAR *copy = xml && text ? _wcsdup(text) : NULL;
    if (xml && !copy) return;
    if (copy) {
        plain(copy);
        text = copy + wcsspn(copy, L" \r\n\t");
    }
    if (text && *text) {
        AcquireSRWLockExclusive(&lock);
        if (!client) {
            client = load_client();
            if (client) speak = (void *)GetProcAddress(client, "nvdaController_speakText");
        }
        static int previous = -1;
        int delivered = speak && !speak(text);
        if (previous != delivered) {
            fprintf(stderr, "Forza WinRT speech: %s\n", delivered ? "accepted by Linda" : "Linda unavailable");
            previous = delivered;
        }
        ReleaseSRWLockExclusive(&lock);
    }
    free(copy);
}

/* Both WinRT interfaces start with IInspectable. Each wrapper owns one
 * reference to Wine's original interface. Delegate secondary interfaces. */
#define WRAPPER(T) \
typedef struct { T iface; T *inner; LONG refs; } T##Proxy; \
static ULONG WINAPI T##_add(T *self) { return InterlockedIncrement(&((T##Proxy *)self)->refs); } \
static ULONG WINAPI T##_release(T *self) { \
    T##Proxy *p = (T##Proxy *)self; ULONG n = InterlockedDecrement(&p->refs); \
    if (!n) { p->inner->lpVtbl->Release(p->inner); free(p); } return n; \
} \
static HRESULT WINAPI T##_query(T *self, REFIID id, void **out) { \
    T *inner = ((T##Proxy *)self)->inner; \
    if (IsEqualIID(id, &IID_IUnknown) || IsEqualIID(id, &IID_IInspectable) || IsEqualIID(id, &IID_##T)) { \
        T##_add(self); *out = self; return S_OK; \
    } \
    return inner->lpVtbl->QueryInterface(inner, id, out); \
} \
static HRESULT WINAPI T##_ids(T *self, ULONG *n, IID **ids) { \
    T *inner = ((T##Proxy *)self)->inner; return inner->lpVtbl->GetIids(inner, n, ids); \
} \
static HRESULT WINAPI T##_name(T *self, HSTRING *name) { \
    T *inner = ((T##Proxy *)self)->inner; return inner->lpVtbl->GetRuntimeClassName(inner, name); \
} \
static HRESULT WINAPI T##_trust(T *self, TrustLevel *level) { \
    T *inner = ((T##Proxy *)self)->inner; return inner->lpVtbl->GetTrustLevel(inner, level); \
}
#define BASE(T) T##_query, T##_add, T##_release, T##_ids, T##_name, T##_trust
WRAPPER(IActivationFactory)
WRAPPER(ISpeechSynthesizer)

typedef __FIAsyncOperation_1_Windows__CMedia__CSpeechSynthesis__CSpeechSynthesisStream Operation;
static HRESULT WINAPI say(ISpeechSynthesizer *self, HSTRING text, Operation **op)
{
    ISpeechSynthesizer *inner = ((ISpeechSynthesizerProxy *)self)->inner;
    HRESULT hr = inner->lpVtbl->SynthesizeTextToStreamAsync(inner, text, op);
    if (SUCCEEDED(hr)) read_text(text, FALSE);
    return hr;
}
static HRESULT WINAPI ssml(ISpeechSynthesizer *self, HSTRING text, Operation **op)
{
    ISpeechSynthesizer *inner = ((ISpeechSynthesizerProxy *)self)->inner;
    HRESULT hr = inner->lpVtbl->SynthesizeSsmlToStreamAsync(inner, text, op);
    if (SUCCEEDED(hr)) read_text(text, TRUE);
    return hr;
}
static HRESULT WINAPI put(ISpeechSynthesizer *self, IVoiceInformation *voice)
{
    ISpeechSynthesizer *inner = ((ISpeechSynthesizerProxy *)self)->inner;
    return inner->lpVtbl->put_Voice(inner, voice);
}
static HRESULT WINAPI get(ISpeechSynthesizer *self, IVoiceInformation **voice)
{
    ISpeechSynthesizer *inner = ((ISpeechSynthesizerProxy *)self)->inner;
    return inner->lpVtbl->get_Voice(inner, voice);
}
static ISpeechSynthesizerVtbl methods = {BASE(ISpeechSynthesizer), say, ssml, put, get};

static HRESULT WINAPI activate(IActivationFactory *self, IInspectable **out)
{
    IActivationFactory *inner = ((IActivationFactoryProxy *)self)->inner;
    HRESULT hr = inner->lpVtbl->ActivateInstance(inner, out);
    if (FAILED(hr)) return hr;
    ISpeechSynthesizerProxy *p = calloc(1, sizeof(*p));
    if (!p) return hr;
    if (FAILED(IInspectable_QueryInterface(*out, &IID_ISpeechSynthesizer, (void **)&p->inner))) {
        free(p);
        return hr;
    }
    IInspectable_Release(*out);
    p->refs = 1;
    p->iface.lpVtbl = &methods;
    *out = (IInspectable *)p;
    return hr;
}
static IActivationFactoryVtbl factory = {BASE(IActivationFactory), activate};

__declspec(dllexport) HRESULT WINAPI DllGetActivationFactory(HSTRING name, IActivationFactory **out)
{
    HMODULE wine = LoadLibraryW(L"C:\\windows\\system32\\windows.media.speech.dll");
    HRESULT (WINAPI *create)(HSTRING, IActivationFactory **) =
        wine ? (void *)GetProcAddress(wine, "DllGetActivationFactory") : NULL;
    if (!create) return CLASS_E_CLASSNOTAVAILABLE;
    HRESULT hr = create(name, out);
    if (FAILED(hr)) return hr;
    IActivationFactoryProxy *p = calloc(1, sizeof(*p));
    if (!p) return hr;
    p->inner = *out;
    p->refs = 1;
    p->iface.lpVtbl = &factory;
    *out = &p->iface;
    return hr;
}
