// Native x64 entry point. Run only the isolated runtime shipped next to this EXE.
#define WIN32_LEAN_AND_MEAN
#define _WIN32_WINNT 0x0A00
#include <windows.h>
#include <string>
#include <vector>
#include <cwchar>

static int fail(const std::wstring& reason) {
    MessageBoxW(nullptr, (reason + L"\n请完整解压工作台压缩包，保留程序旁的运行库文件夹。").c_str(),
                L"灵巧手工作台", MB_ICONERROR | MB_OK);
    return 1;
}

int WINAPI wWinMain(HINSTANCE, HINSTANCE, wchar_t* arguments, int) {
    wchar_t path[32768] = {};
    auto size = GetModuleFileNameW(nullptr, path, 32768);
    if (!size || size >= 32768) return fail(L"无法确定启动位置。");
    std::wstring exe(path);
    auto base = exe.substr(0, exe.find_last_of(L"\\/"));
    auto home = base + L"\\_runtime";
    auto script = home + L"\\studio\\start_desktop.py";
    if (GetFileAttributesW(script.c_str()) == INVALID_FILE_ATTRIBUTES)
        return fail(L"找不到程序文件。请勿在压缩包内直接运行或单独移动启动图标。");
    if (GetFileAttributesW((home + L"\\studio\\models\\hand_landmarker.task").c_str()) == INVALID_FILE_ATTRIBUTES)
        return fail(L"找不到随软件提供的手部识别模型。");
    if (!SetCurrentDirectoryW(base.c_str()) ||
        !SetDefaultDllDirectories(LOAD_LIBRARY_SEARCH_DEFAULT_DIRS) ||
        !AddDllDirectory(home.c_str()) ||
        !AddDllDirectory((home + L"\\DLLs").c_str()))
        return fail(L"无法载入运行库目录。");
    SetEnvironmentVariableW(L"TCL_LIBRARY", (home + L"\\tcl\\tcl8.6").c_str());
    SetEnvironmentVariableW(L"TK_LIBRARY", (home + L"\\tcl\\tk8.6").c_str());
    SetEnvironmentVariableW(L"MPLBACKEND", L"Agg");
    auto py = LoadLibraryExW((home + L"\\python310.dll").c_str(), nullptr,
                             LOAD_LIBRARY_SEARCH_DLL_LOAD_DIR | LOAD_LIBRARY_SEARCH_DEFAULT_DIRS);
    if (!py) return fail(L"无法加载 64 位运行库。");
    using Main = int (__cdecl *)(int, wchar_t**);
    auto run = reinterpret_cast<Main>(GetProcAddress(py, "Py_Main"));
    if (!run) return fail(L"运行库版本不匹配。");
    std::vector<std::wstring> args = {exe, L"-I", L"-B", L"-S", L"-X", L"utf8", script};
    bool verify = std::wcscmp(arguments, L"--verify-package") == 0;
    if (verify) args.emplace_back(L"--verify-package");
    std::vector<wchar_t*> argv;
    for (auto& a : args) argv.push_back(a.data());
    argv.push_back(nullptr);
    int result = run(static_cast<int>(args.size()), argv.data());
    if (result && !verify) return fail(L"启动失败，请查看 data 文件夹中的启动日志。");
    return result;
}
