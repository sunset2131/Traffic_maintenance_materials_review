"""Run one Word/Excel conversion without attaching to a user's Office instance."""
from __future__ import annotations

import ctypes
import json
import os
import sys
import uuid
from contextlib import contextmanager
from ctypes import wintypes
from pathlib import Path


class OfficeConversionError(RuntimeError):
    pass


def _describe_error(stage: str, error: Exception) -> str:
    parts = [f"stage={stage}", f"type={type(error).__name__}"]
    hresult = getattr(error, "hresult", None)
    if isinstance(hresult, int):
        parts.append(f"HRESULT=0x{hresult & 0xFFFFFFFF:08X}")
    info = getattr(error, "excepinfo", None)
    if isinstance(info, tuple) and len(info) >= 6:
        if isinstance(info[5], int):
            parts.append(f"SCODE=0x{info[5] & 0xFFFFFFFF:08X}")
        if isinstance(info[2], str) and info[2].strip():
            parts.append("message=" + " ".join(info[2].split())[:350])
    elif isinstance(error, (RuntimeError, OSError)):
        parts.append("message=" + " ".join(str(error).split())[:350])
    return "; ".join(parts)


@contextmanager
def _process_handle(process_id: int):
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel.GetProcessTimes.argtypes = [wintypes.HANDLE, *([ctypes.POINTER(wintypes.FILETIME)] * 4)]
    kernel.QueryFullProcessImageNameW.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)]
    kernel.TerminateProcess.argtypes = [wintypes.HANDLE, wintypes.UINT]
    kernel.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    handle = kernel.OpenProcess(0x1000 | 0x0001 | 0x100000, False, process_id)
    try:
        yield kernel, handle
    finally:
        if handle:
            kernel.CloseHandle(handle)


def _process_identity(kernel, handle) -> dict:
    created, exited, kernel_time, user_time = (wintypes.FILETIME() for _index in range(4))
    if not kernel.GetProcessTimes(handle, ctypes.byref(created), ctypes.byref(exited), ctypes.byref(kernel_time), ctypes.byref(user_time)):
        raise OSError("cannot read Office process creation time")
    buffer = ctypes.create_unicode_buffer(32768)
    size = wintypes.DWORD(len(buffer))
    if not kernel.QueryFullProcessImageNameW(handle, 0, buffer, ctypes.byref(size)):
        raise OSError("cannot identify Office executable")
    return {"created": (created.dwHighDateTime << 32) | created.dwLowDateTime, "executable": Path(buffer.value).name.casefold()}


def _register_application(window_handle: int, previous_processes: set[int], identity_path: Path, kind: str) -> None:
    import win32process

    _thread_id, process_id = win32process.GetWindowThreadProcessId(window_handle)
    if process_id in previous_processes:
        raise RuntimeError("Office reused an existing process; conversion refused")
    with _process_handle(process_id) as (kernel, handle):
        if not handle:
            raise OSError("cannot open owned Office process")
        identity = _process_identity(kernel, handle)
    expected = "winword.exe" if kind == "word" else "excel.exe"
    if identity["executable"] != expected:
        raise RuntimeError("unexpected Office executable")
    identity["pid"] = process_id
    temporary = identity_path.with_suffix(".tmp")
    temporary.write_text(json.dumps(identity), encoding="utf-8")
    temporary.replace(identity_path)
    owner_job = os.environ.get("REVIEW_OWNER_JOB")
    if owner_job:
        import win32api
        import win32job
        job = win32job.OpenJobObject(win32job.JOB_OBJECT_ASSIGN_PROCESS, False, owner_job)
        process = win32api.OpenProcess(0x0100 | 0x0001, False, process_id)
        try:
            win32job.AssignProcessToJobObject(job, process)
        finally:
            process.Close()
            job.Close()


def terminate_owned_application(identity_path: Path, kind: str) -> None:
    if sys.platform != "win32" or not identity_path.is_file():
        return
    identity = json.loads(identity_path.read_text(encoding="utf-8"))
    expected = "winword.exe" if kind == "word" else "excel.exe"
    with _process_handle(int(identity["pid"])) as (kernel, handle):
        if not handle:
            return
        if kernel.WaitForSingleObject(handle, 0) == 0:
            return
        try:
            actual = _process_identity(kernel, handle)
        except OSError:
            if kernel.WaitForSingleObject(handle, 1000) == 0:
                return
            raise
        if actual != {"created": identity["created"], "executable": expected}:
            return
        if not kernel.TerminateProcess(handle, 1):
            raise OSError("cannot terminate owned Office process")
        kernel.WaitForSingleObject(handle, 5000)


def _convert(kind: str, source: str, target: str, identity_path: Path) -> None:
    import win32com.client
    import win32process

    previous_processes = set(win32process.EnumProcesses())
    app = None
    document = None
    blank_document = None
    owned = False
    stage = "create_application"
    try:
        app = win32com.client.DispatchEx("Word.Application" if kind == "word" else "Excel.Application")
        stage = "identify_instance"
        if kind == "word":
            window_handle = app.Hwnd
            _register_application(window_handle, previous_processes, identity_path, kind)
            owned = True
            if app.Documents.Count:
                raise RuntimeError("Word instance already has documents; conversion refused")
            app.Visible = False
            app.AutomationSecurity = 3
        else:
            window_handle = app.Hwnd
            _register_application(window_handle, previous_processes, identity_path, kind)
            owned = True
        if blank_document is not None:
            blank_document.Close(False)
            blank_document = None
        app.Visible = False
        app.DisplayAlerts = 0
        app.AutomationSecurity = 3
        password = uuid.uuid4().hex
        stage = "configure_security"
        if kind == "word":
            app.Options.UpdateLinksAtOpen = False
            app.Options.SaveNormalPrompt = False
            stage = "open_source"
            document = app.Documents.Open(
                FileName=source, ConfirmConversions=False, ReadOnly=True,
                AddToRecentFiles=False, PasswordDocument=password, PasswordTemplate=password,
                WritePasswordDocument=password, WritePasswordTemplate=password,
                Visible=False, OpenAndRepair=True, NoEncodingDialog=True,
            )
            stage = "save_converted"
            document.SaveAs2(FileName=target, FileFormat=12, AddToRecentFiles=False)
        else:
            app.EnableEvents = False
            app.AskToUpdateLinks = False
            stage = "open_source"
            document = app.Workbooks.Open(
                Filename=source, UpdateLinks=0, ReadOnly=True, Password=password,
                WriteResPassword=password, IgnoreReadOnlyRecommended=True,
                Notify=False, AddToMru=False, CorruptLoad=1,
            )
            stage = "save_converted"
            document.SaveAs(Filename=target, FileFormat=51, Password="", WriteResPassword="", CreateBackup=False)
    except Exception as exc:
        if identity_path.exists() and not owned:
            terminate_owned_application(identity_path, kind)
        raise OfficeConversionError(_describe_error(stage, exc)) from exc
    finally:
        if blank_document is not None:
            try:
                blank_document.Close(False)
            except Exception:
                pass
        if owned:
            if document is not None:
                try:
                    document.Close(False)
                except Exception:
                    pass
            try:
                app.Quit(False) if kind == "word" else app.Quit()
            except Exception:
                pass


def main() -> int:
    if len(sys.argv) != 5 or sys.argv[1] not in {"word", "excel"}:
        return 2
    import pythoncom

    pythoncom.CoInitialize()
    try:
        kind, source, target, identity = sys.argv[1:]
        _convert(kind, source, target, Path(identity))
        return 0
    except Exception as exc:
        detail = str(exc) if isinstance(exc, OfficeConversionError) else _describe_error("initialize_worker", exc)
        print(f"Office conversion failed: {detail}", file=sys.stderr)
        return 1
    finally:
        pythoncom.CoUninitialize()


if __name__ == "__main__":
    raise SystemExit(main())
