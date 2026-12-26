/* ZDSRAPI.dll for 32-bit games that speak through Prism. Its bridge to Linux screen readers is 64-bit only, and it
   does not find Linda by itself. It does try the screen reader ZDSR, so this answers as ZDSR and speaks through Linda. */
#include "nvda-client.h"

__declspec(dllexport) int WINAPI InitTTS(int type, const WCHAR *channel, BOOL interrupt) {
	return connect_reader() && !reader_running() ? 0 : 2; /* 2: ZDSR is not running */
}

__declspec(dllexport) void WINAPI StopSpeak(void) {
	if (connect_reader())
		reader_stop();
}

__declspec(dllexport) int WINAPI Speak(const WCHAR *text, BOOL interrupt) {
	if (!connect_reader())
		return 2;
	if (interrupt)
		reader_stop();
	return reader_speak(text) ? 2 : 0;
}

/* 4: nothing is being spoken, because old versions of NVDA's interface do not say whether it speaks. */
__declspec(dllexport) int WINAPI GetSpeakState(void) { return connect_reader() ? 4 : 2; }

__declspec(dllexport) int WINAPI Braille(const WCHAR *text, BOOL flash) { return connect_reader() && !reader_braille(text) ? 0 : 2; }
