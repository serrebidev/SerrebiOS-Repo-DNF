/* ZDSRAPI_x64.dll for Prism up to 0.18.2, which has no way to reach a Linux screen reader. It does try the
   screen reader ZDSR, so this answers as ZDSR and speaks through Prism's own Orca bridge, which Linda answers. */
#include <windows.h>
#include <stdbool.h>
#include <stdlib.h>

static bool (*available)(void), (*create)(void **), (*speak)(void *, const char *), (*stop)(void *);
static void *orca;

__declspec(dllexport) int WINAPI InitTTS(int type, const WCHAR *channel, BOOL interrupt) {
	HMODULE bridge = LoadLibraryW(L"prism_orca_bridge.dll");
	if (orca)
		return 0;
	if (!bridge || !(available = (void *)GetProcAddress(bridge, "prism_orca_available")) ||
	    !(create = (void *)GetProcAddress(bridge, "prism_orca_create")) ||
	    !(speak = (void *)GetProcAddress(bridge, "prism_orca_speak")) ||
	    !(stop = (void *)GetProcAddress(bridge, "prism_orca_stop")) || !available() || !create(&orca))
		return 2; /* ZDSR is not running */
	return 0;
}

__declspec(dllexport) void WINAPI StopSpeak(void) {
	if (orca)
		stop(orca);
}

__declspec(dllexport) int WINAPI Speak(const WCHAR *text, BOOL interrupt) {
	int size = WideCharToMultiByte(CP_UTF8, 0, text, -1, NULL, 0, NULL, NULL);
	char *utf8 = orca && size ? malloc(size) : NULL;
	bool spoken;
	if (!utf8)
		return 2;
	WideCharToMultiByte(CP_UTF8, 0, text, -1, utf8, size, NULL, NULL);
	if (interrupt)
		stop(orca);
	spoken = speak(orca, utf8);
	free(utf8);
	return spoken ? 0 : 2;
}

/* 2: not running. 4: nothing is being spoken, because Linda does not say whether she speaks. */
__declspec(dllexport) int WINAPI GetSpeakState(void) { return orca ? 4 : 2; }

/* Linda sends what she speaks to the braille display herself. */
__declspec(dllexport) int WINAPI Braille(const WCHAR *text, BOOL flash) { return 0; }
