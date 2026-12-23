/* atmem.exe: starts the Python that sits beside it. With a file named "portable" there, memory stays in this folder. */
#define UNICODE
#define _UNICODE
#include <windows.h>
#include <stdio.h>
#include <stdlib.h>
#include <wchar.h>

static BOOL WINAPI ignore(DWORD event) { (void)event; return TRUE; } /* Ctrl+C belongs to Python. */

int wmain(void) {
    static wchar_t folder[32768], home[32768];
    DWORD length = GetModuleFileNameW(NULL, folder, 32768);
    if (!length || length >= 32768) return 1;
    *wcsrchr(folder, L'\\') = 0;
    swprintf(home, 32768, L"%ls\\portable", folder);
    if (GetFileAttributesW(home) != INVALID_FILE_ATTRIBUTES && !GetEnvironmentVariableW(L"ATMEM_HOME", NULL, 0)) {
        swprintf(home, 32768, L"%ls\\data", folder);
        SetEnvironmentVariableW(L"ATMEM_HOME", home);
    }
    /* Everything after our own name, exactly as it was typed. */
    wchar_t *rest = GetCommandLineW();
    if (*rest == L'"') { rest = wcschr(rest + 1, L'"'); rest = rest ? rest + 1 : L""; }
    else while (*rest && *rest != L' ' && *rest != L'\t') rest++;
    size_t size = wcslen(folder) + wcslen(rest) + 64;
    wchar_t *command = malloc(size * sizeof(wchar_t));
    if (!command) return 1;
    swprintf(command, size, L"\"%ls\\python\\python.exe\" -m atmem.cli%ls", folder, rest);
    STARTUPINFOW start;
    PROCESS_INFORMATION child;
    GetStartupInfoW(&start);
    SetConsoleCtrlHandler(ignore, TRUE);
    if (!CreateProcessW(NULL, command, NULL, NULL, TRUE, 0, NULL, NULL, &start, &child)) {
        fwprintf(stderr, L"AtMem could not start %ls\\python\\python.exe (Windows error %lu).\n", folder, GetLastError());
        return 1;
    }
    WaitForSingleObject(child.hProcess, INFINITE);
    DWORD code = 1;
    GetExitCodeProcess(child.hProcess, &code);
    return (int)code;
}
