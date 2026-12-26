"""Windows Explorer folder dialog. Run only in the dedicated picker process."""
import ctypes as c
import os
import uuid
from ctypes import wintypes as w


def choose(initial):
    user = c.WinDLL('user32', use_last_error=True)
    ole = c.OleDLL('ole32')
    shell = c.OleDLL('shell32')
    ptr = c.c_void_p
    def api(name, result, *args):
        fn = getattr(user, name); fn.restype = result; fn.argtypes = args
        return fn
    if hasattr(user, 'SetProcessDpiAwarenessContext'):
        api('SetProcessDpiAwarenessContext', w.BOOL, ptr)(-4)
    else:
        user.SetProcessDPIAware()
    foreground = api('GetForegroundWindow', w.HWND)()
    position = api('SetWindowPos', w.BOOL, w.HWND, w.HWND, c.c_int, c.c_int, c.c_int, c.c_int, w.UINT)
    activate = api('SetForegroundWindow', w.BOOL, w.HWND)
    clsname = api('GetClassNameW', c.c_int, w.HWND, w.LPWSTR, c.c_int)
    callback = c.WINFUNCTYPE(None, ptr, w.DWORD, w.HWND, w.LONG, w.LONG, w.DWORD, w.DWORD)
    @callback
    def shown(hook, event, hwnd, obj, child, thread, stamp):
        if not hwnd or obj != 0 or child != 0: return
        cls = c.create_unicode_buffer(64); clsname(hwnd, cls, 64)
        if cls.value == '#32770':
            position(hwnd, -1, 0, 0, 0, 0, 0x0003)
            activate(hwnd)
    def guid(s): return c.create_string_buffer(uuid.UUID(s).bytes_le, 16)
    def method(obj, index, *types):
        table = c.cast(obj, c.POINTER(c.POINTER(ptr))).contents
        return c.WINFUNCTYPE(c.c_long, ptr, *types)(table[index])
    def check(hr):
        if hr < 0: raise OSError('Windows folder dialog: 0x%08X' % (hr & 0xffffffff))
    ole.CoInitializeEx(None, 2)
    dialog, folder, item, text = ptr(), ptr(), ptr(), ptr()
    hook = None
    try:
        ole.CoCreateInstance(guid('dc1c5a9c-e88a-4dde-a5a1-60f82a20aef7'), None, 1,
                             guid('d57c7288-d4ad-4768-be02-9d969532d960'), c.byref(dialog))
        opts = w.DWORD(); check(method(dialog, 10, ptr)(dialog, c.byref(opts)))
        check(method(dialog, 9, w.DWORD)(dialog, opts.value | 0x20 | 0x40 | 0x800))
        if initial.is_dir():
            shell.SHCreateItemFromParsingName(c.c_wchar_p(str(initial.resolve())), None,
                                              guid('43826d1e-e718-42ee-bc55-a1e261c37bfe'), c.byref(folder))
            check(method(dialog, 12, ptr)(dialog, folder))
        check(method(dialog, 17, w.LPCWSTR)(dialog, '选择保存目录'))
        hook = api('SetWinEventHook', ptr, w.DWORD, w.DWORD, ptr, callback, w.DWORD, w.DWORD, w.DWORD)(
            0x8002, 0x8002, None, shown, os.getpid(), 0, 0)
        if not hook: raise c.WinError(c.get_last_error())
        hr = method(dialog, 3, w.HWND)(dialog, foreground)
        if hr & 0xffffffff == 0x800704c7: return ''
        check(hr); check(method(dialog, 20, ptr)(dialog, c.byref(item)))
        check(method(item, 5, w.DWORD, ptr)(item, 0x80058000, c.byref(text)))
        return c.wstring_at(text)
    finally:
        if hook: api('UnhookWinEvent', w.BOOL, ptr)(hook)
        if text: ole.CoTaskMemFree(text)
        for obj in (item, folder, dialog):
            if obj: method(obj, 2)(obj)
        ole.CoUninitialize()


if __name__ == '__main__':
    import json
    import sys
    from pathlib import Path
    print(json.dumps({'folder': choose(Path(json.load(sys.stdin) or Path.home()))}))
