/* A voice for Windows' speech system (SAPI 5) that hands every sentence to the screen reader.
 *
 * For games whose mod speaks only through SAPI. Registered in the game's own Wine folder in place of SpVoice.
 * The screen reader's own rate, volume and voice count, so those settings of the game are only remembered.
 */
#define COBJMACROS
#define INITGUID
#include "nvda-client.h"
#include <sapi.h>

static CRITICAL_SECTION lock;
static ULONGLONG done; /* when the sentences so far are probably spoken */
static LONG rate, stream;
static USHORT volume = 100;

static HRESULT WINAPI query(ISpVoice *self, REFIID id, void **out)
{
    *out = NULL;
    if (!IsEqualIID(id, &IID_IUnknown) && !IsEqualIID(id, &IID_ISpNotifySource) && !IsEqualIID(id, &IID_ISpEventSource) && !IsEqualIID(id, &IID_ISpVoice))
        return E_NOINTERFACE;
    *out = self;
    return S_OK;
}
static ULONG WINAPI hold(ISpVoice *self) { return 1; } /* there is one voice, which stays */

static HRESULT WINAPI say(ISpVoice *self, const WCHAR *text, DWORD flags, ULONG *number)
{
    ULONGLONG now = GetTickCount64();
    EnterCriticalSection(&lock);
    bool connected = connect_reader();
    if (flags & SPF_PURGEBEFORESPEAK) {
        if (connected) reader_stop();
        done = now;
    }
    if (text && *text && connected) {
        reader_speak(text);
        reader_braille(text);
        /* shortcut: NVDA's interface does not tell when a sentence ends. Use its SSML marks when a mod needs the exact moment. */
        done = (done > now ? done : now) + 50 * lstrlenW(text);
    }
    if (number) *number = ++stream;
    LeaveCriticalSection(&lock);
    return S_OK;
}
static HRESULT WINAPI get_status(ISpVoice *self, SPVOICESTATUS *status, WCHAR **bookmark)
{
    if (status) {
        ZeroMemory(status, sizeof(*status));
        status->ulCurrentStream = status->ulLastStreamQueued = stream;
        status->dwRunningState = GetTickCount64() < done ? SPRS_IS_SPEAKING : SPRS_DONE;
    }
    if (bookmark) *bookmark = NULL;
    return S_OK;
}
static HRESULT WINAPI wait_done(ISpVoice *self, ULONG most)
{
    ULONGLONG now = GetTickCount64(), left = done > now ? done - now : 0;
    Sleep(left < most ? left : most);
    return left > most ? S_FALSE : S_OK;
}
static HRESULT WINAPI skip(ISpVoice *self, const WCHAR *type, LONG count, ULONG *skipped)
{
    if (skipped) *skipped = count;
    return say(self, NULL, SPF_PURGEBEFORESPEAK, NULL);
}
static HRESULT WINAPI set_rate(ISpVoice *self, LONG value) { rate = value; return S_OK; }
static HRESULT WINAPI get_rate(ISpVoice *self, LONG *value) { *value = rate; return S_OK; }
static HRESULT WINAPI set_volume(ISpVoice *self, USHORT value) { volume = value; return S_OK; }
static HRESULT WINAPI get_volume(ISpVoice *self, USHORT *value) { *value = volume; return S_OK; }
static HRESULT WINAPI set_output(ISpVoice *self, IUnknown *output, WINBOOL change) { return S_OK; }
static HRESULT WINAPI set_voice(ISpVoice *self, ISpObjectToken *token) { return S_OK; }
static HRESULT WINAPI get_voice(ISpVoice *self, ISpObjectToken **token) { *token = NULL; return E_NOTIMPL; }
static HRESULT WINAPI none0(ISpVoice *self) { return S_OK; }
static HRESULT WINAPI none1(ISpVoice *self, void *a) { return E_NOTIMPL; }
static HRESULT WINAPI none3(ISpVoice *self, void *a, void *b, void *c) { return E_NOTIMPL; }
static HRESULT WINAPI none4(ISpVoice *self, void *a, void *b, void *c, void *d) { return E_NOTIMPL; }
static HRESULT WINAPI interest(ISpVoice *self, ULONGLONG events, ULONGLONG queued) { return S_OK; }
static HRESULT WINAPI wait_event(ISpVoice *self, DWORD most) { return wait_done(self, most); }
static HRESULT WINAPI set_number(ISpVoice *self, ULONG value) { return S_OK; }
static HANDLE WINAPI no_handle(ISpVoice *self) { return NULL; }
static HRESULT WINAPI ui(ISpVoice *self, const WCHAR *type, void *data, ULONG size, WINBOOL *supported) { *supported = FALSE; return S_OK; }
static HRESULT WINAPI show(ISpVoice *self, HWND window, const WCHAR *title, const WCHAR *type, void *data, ULONG size) { return E_NOTIMPL; }

static ISpVoiceVtbl methods = {
    .QueryInterface = query, .AddRef = hold, .Release = hold,
    .SetNotifySink = (void *)none1, .SetNotifyWindowMessage = (void *)none4, .SetNotifyCallbackFunction = (void *)none3,
    .SetNotifyCallbackInterface = (void *)none3, .SetNotifyWin32Event = none0, .WaitForNotifyEvent = wait_event, .GetNotifyEventHandle = no_handle,
    .SetInterest = interest, .GetEvents = (void *)none3, .GetInfo = (void *)none1,
    .SetOutput = set_output, .GetOutputObjectToken = (void *)none1, .GetOutputStream = (void *)none1, .Pause = none0, .Resume = none0,
    .SetVoice = set_voice, .GetVoice = get_voice, .Speak = say, .SpeakStream = (void *)none3, .GetStatus = get_status, .Skip = skip,
    .SetPriority = (void *)set_number, .GetPriority = (void *)none1, .SetAlertBoundary = (void *)set_number, .GetAlertBoundary = (void *)none1,
    .SetRate = set_rate, .GetRate = get_rate, .SetVolume = set_volume, .GetVolume = get_volume, .WaitUntilDone = wait_done,
    .SetSyncSpeakTimeout = set_number, .GetSyncSpeakTimeout = (void *)none1, .SpeakCompleteEvent = no_handle, .IsUISupported = ui, .DisplayUI = show,
};
static ISpVoice voice = {&methods};

static HRESULT WINAPI factory_query(IClassFactory *self, REFIID id, void **out)
{
    *out = IsEqualIID(id, &IID_IUnknown) || IsEqualIID(id, &IID_IClassFactory) ? self : NULL;
    return *out ? S_OK : E_NOINTERFACE;
}
static ULONG WINAPI factory_hold(IClassFactory *self) { return 1; }
static HRESULT WINAPI create(IClassFactory *self, IUnknown *outer, REFIID id, void **out) { return outer ? CLASS_E_NOAGGREGATION : query(&voice, id, out); }
static HRESULT WINAPI lock_server(IClassFactory *self, WINBOOL on) { return S_OK; }
static IClassFactoryVtbl factory_methods = {factory_query, factory_hold, factory_hold, create, lock_server};
static IClassFactory factory = {&factory_methods};

__declspec(dllexport) HRESULT WINAPI DllGetClassObject(REFCLSID class, REFIID id, void **out)
{
    *out = NULL;
    return IsEqualCLSID(class, &CLSID_SpVoice) ? factory_query(&factory, id, out) : CLASS_E_CLASSNOTAVAILABLE;
}
__declspec(dllexport) HRESULT WINAPI DllCanUnloadNow(void) { return S_FALSE; }

BOOL WINAPI DllMain(HINSTANCE self, DWORD reason, void *reserved)
{
    if (reason == DLL_PROCESS_ATTACH) InitializeCriticalSection(&lock);
    return TRUE;
}
