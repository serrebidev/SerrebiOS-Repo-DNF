/* Run inside Forza's Proton session. Only redirect the stock 64-bit WinRT
 * synthesizer, and restore it before returning the game's exit code. */
#include <windows.h>
#include <stdio.h>

static const WCHAR key[] = L"Software\\Microsoft\\WindowsRuntime\\ActivatableClassId\\"
                           L"Windows.Media.SpeechSynthesis.SpeechSynthesizer";
static const WCHAR stock[] = L"C:\\windows\\system32\\windows.media.speech.dll";

static BOOL current(HKEY h, WCHAR *path)
{
    DWORD size = MAX_PATH * sizeof(WCHAR);
    return !RegGetValueW(h, NULL, L"DllPath", RRF_RT_REG_SZ, NULL, path, &size);
}

static BOOL change(HKEY h, const WCHAR *path)
{
    return !RegSetValueExW(h, L"DllPath", 0, REG_SZ, (const BYTE *)path, (wcslen(path)+1)*sizeof(WCHAR));
}

int wmain(int argc, WCHAR **argv)
{
    if (argc < 2) return 1;
    WCHAR dll[MAX_PATH], old[MAX_PATH], check[MAX_PATH];
    HKEY h = NULL;
    BOOL restore = FALSE;
    DWORD length = GetModuleFileNameW(NULL, dll, MAX_PATH);
    if (length && length < MAX_PATH && wcsrchr(dll, '\\') &&
        !wcscpy_s(wcsrchr(dll, '\\') + 1, MAX_PATH - (wcsrchr(dll, '\\') + 1 - dll), L"forza-speech.dll") &&
        !RegOpenKeyExW(HKEY_LOCAL_MACHINE, key, 0, KEY_QUERY_VALUE | KEY_SET_VALUE, &h) && current(h, old)) {
        if (!_wcsicmp(old, dll)) {
            /* A previous run was killed. */
            wcscpy(old, stock);
            restore = TRUE;
        } else if (!_wcsicmp(old, stock) && GetFileAttributesW(dll) != INVALID_FILE_ATTRIBUTES)
            restore = change(h, dll);
    }
    if (!restore) fprintf(stderr, "Forza: leaving speech registration unchanged\n");

    /* Retain Proton's quoting for the game and all its arguments. */
    WCHAR *args = GetCommandLineW();
    BOOL quoted = FALSE;
    while (*args) {
        if (*args == '"') quoted = !quoted;
        if (!quoted && (*args == ' ' || *args == '\t')) break;
        args++;
    }
    args += wcsspn(args, L" \t");
    STARTUPINFOW si = {.cb = sizeof(si)};
    PROCESS_INFORMATION pi;
    DWORD code = 1;
    if (CreateProcessW(argv[1], args, NULL, NULL, TRUE, 0, NULL, NULL, &si, &pi)) {
        CloseHandle(pi.hThread);
        WaitForSingleObject(pi.hProcess, INFINITE);
        GetExitCodeProcess(pi.hProcess, &code);
        CloseHandle(pi.hProcess);
    } else fprintf(stderr, "Forza: CreateProcess failed (%lu)\n", GetLastError());
    if (restore && current(h, check) && !_wcsicmp(check, dll) && !change(h, old))
        fprintf(stderr, "Forza: could not restore speech registration\n");
    if (h) RegCloseKey(h);
    return code;
}
