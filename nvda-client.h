/* Linda's 32-bit nvdaControllerClient, which she puts into the Windows folder of every game. */
#include <windows.h>
#include <stdbool.h>

static unsigned long (__stdcall *reader_running)(void), (__stdcall *reader_speak)(const WCHAR *), (__stdcall *reader_stop)(void),
	(__stdcall *reader_braille)(const WCHAR *);

static bool connect_reader(void) {
	static HMODULE client;
	if (client)
		return true;
	client = LoadLibraryW(L"nvdaControllerClient32.dll");
	if (client && (reader_running = (void *)GetProcAddress(client, "nvdaController_testIfRunning")) &&
	    (reader_speak = (void *)GetProcAddress(client, "nvdaController_speakText")) &&
	    (reader_stop = (void *)GetProcAddress(client, "nvdaController_cancelSpeech")) &&
	    (reader_braille = (void *)GetProcAddress(client, "nvdaController_brailleMessage")))
		return true;
	client = NULL;
	return false;
}
