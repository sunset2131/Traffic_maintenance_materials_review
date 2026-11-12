"""Run one Word/Excel conversion without attaching to a user's Office instance."""
from __future__ import annotations

import ctypes
import json
import os
import subprocess
import sys
import time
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
    else:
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
    if not handle and ctypes.get_last_error() != 87:
        raise ctypes.WinError(ctypes.get_last_error())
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


def _record_application(process_id: int, identity_path: Path, kind: str) -> None:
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


def terminate_owned_application(identity_path: Path, kind: str) -> str:
    if sys.platform != "win32" or not identity_path.is_file():
        return "not_recorded"
    identity = json.loads(identity_path.read_text(encoding="utf-8"))
    expected = "winword.exe" if kind == "word" else "excel.exe"
    with _process_handle(int(identity["pid"])) as (kernel, handle):
        if not handle:
            return "already_exited"
        if kernel.WaitForSingleObject(handle, 0) == 0:
            return "already_exited"
        try:
            actual = _process_identity(kernel, handle)
        except OSError:
            if kernel.WaitForSingleObject(handle, 1000) == 0:
                return "already_exited"
            raise
        if actual != {"created": identity["created"], "executable": expected}:
            return "identity_mismatch"
        if not kernel.TerminateProcess(handle, 1):
            if kernel.WaitForSingleObject(handle, 1000) == 0:
                return "already_exited"
            raise OSError("cannot terminate owned Office process")
        if kernel.WaitForSingleObject(handle, 5000) != 0:
            raise OSError("owned Office process did not exit after termination")
        return "terminated"


def _office_executable(kind: str) -> str:
    import winreg

    name = "WINWORD.EXE" if kind == "word" else "EXCEL.EXE"
    key_path = rf"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\{name}"
    for root in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        for view in (winreg.KEY_WOW64_64KEY, winreg.KEY_WOW64_32KEY):
            try:
                with winreg.OpenKey(root, key_path, 0, winreg.KEY_READ | view) as key:
                    path = Path(winreg.QueryValueEx(key, "")[0].strip('"'))
                    if path.is_absolute() and path.is_file() and path.name.casefold() == name.casefold():
                        return str(path)
            except OSError:
                continue
    raise FileNotFoundError(f"registered Microsoft Office executable not found: {name}")


def _create_bootstrap(kind: str, directory: Path) -> Path:
    if kind == "word":
        from docx import Document

        path = directory / "bootstrap.docx"
        Document().save(path)
    else:
        from openpyxl import Workbook

        path = directory / "bootstrap.xlsx"
        workbook = Workbook()
        try:
            workbook.save(path)
        finally:
            workbook.close()
    return path


@contextmanager
def _owned_application(kind: str, identity_path: Path):
    import win32con
    import win32event
    import win32job
    import win32process

    executable = _office_executable(kind)
    bootstrap = _create_bootstrap(kind, identity_path.parent)
    job = win32job.CreateJobObject(None, f"Local\\review-office-{uuid.uuid4().hex}")
    process = None
    thread = None
    assigned = False
    try:
        limits = win32job.QueryInformationJobObject(job, win32job.JobObjectExtendedLimitInformation)
        limits["BasicLimitInformation"]["LimitFlags"] |= win32job.JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        win32job.SetInformationJobObject(job, win32job.JobObjectExtendedLimitInformation, limits)
        startup = win32process.STARTUPINFO()
        startup.dwFlags |= win32con.STARTF_USESHOWWINDOW
        startup.wShowWindow = win32con.SW_HIDE
        command = subprocess.list2cmdline([executable, "/x", str(bootstrap)])
        process, thread, process_id, _thread_id = win32process.CreateProcess(
            executable, command, None, None, False,
            win32con.CREATE_SUSPENDED | win32con.CREATE_NO_WINDOW,
            None, str(identity_path.parent), startup,
        )
        win32job.AssignProcessToJobObject(job, process)
        assigned = True
        _record_application(process_id, identity_path, kind)
        win32process.ResumeThread(thread)
        thread.Close()
        thread = None
        yield process_id, process, bootstrap
    finally:
        try:
            if assigned:
                win32job.TerminateJobObject(job, 1)
            elif process is not None and win32event.WaitForSingleObject(process, 0) != win32event.WAIT_OBJECT_0:
                win32process.TerminateProcess(process, 1)
            if process is not None and win32event.WaitForSingleObject(process, 5000) != win32event.WAIT_OBJECT_0:
                raise OSError("owned Office process did not exit")
        finally:
            job.Close()
            if thread is not None:
                thread.Close()
            if process is not None:
                process.Close()


def _application_windows(process_id: int, kind: str) -> list[int]:
    import pywintypes
    import win32gui
    import win32process

    windows = []
    expected_class = "_WwG" if kind == "word" else "EXCEL7"

    def collect_child(window_handle, _context):
        try:
            if win32process.GetWindowThreadProcessId(window_handle)[1] == process_id and win32gui.GetClassName(window_handle) == expected_class:
                windows.append(window_handle)
        except pywintypes.error:
            pass

    def collect_parent(window_handle, _context):
        try:
            if win32process.GetWindowThreadProcessId(window_handle)[1] == process_id:
                win32gui.EnumChildWindows(window_handle, collect_child, None)
        except pywintypes.error:
            pass

    win32gui.EnumWindows(collect_parent, None)
    return windows


def _attach_application(process_id: int, process, kind: str):
    import pythoncom
    import pywintypes
    import win32com.client
    import win32con
    import win32event
    import win32gui
    import win32process

    deadline = time.monotonic() + 60
    last_error = None
    while time.monotonic() < deadline:
        if win32event.WaitForSingleObject(process, 0) == win32event.WAIT_OBJECT_0:
            raise RuntimeError("owned Office process exited before automation was ready")
        for window_handle in _application_windows(process_id, kind):
            try:
                if win32process.GetWindowThreadProcessId(window_handle)[1] != process_id:
                    continue
                _status, result = win32gui.SendMessageTimeout(
                    window_handle, win32con.WM_GETOBJECT, 0, -16,
                    win32con.SMTO_ABORTIFHUNG | win32con.SMTO_BLOCK, 1000,
                )
                if result:
                    dispatch = pythoncom.ObjectFromLresult(result, pythoncom.IID_IDispatch, 0)
                    window = win32com.client.Dispatch(dispatch)
                    if win32process.GetWindowThreadProcessId(int(window.Hwnd))[1] != process_id:
                        raise RuntimeError("Office automation window belongs to another process")
                    return window.Application
            except (pywintypes.error, AttributeError) as exc:
                last_error = exc
        time.sleep(0.1)
    raise TimeoutError("owned Office automation window was not available") from last_error


def _convert(kind: str, source: str, target: str, identity_path: Path) -> None:
    stage = "start_owned_application"
    try:
        with _owned_application(kind, identity_path) as (process_id, process, bootstrap):
            stage = "attach_owned_application"
            app = _attach_application(process_id, process, kind)
            stage = "convert_document"
            _convert_document(app, kind, source, target, bootstrap)
            stage = "close_owned_application"
    except OfficeConversionError:
        raise
    except Exception as exc:
        raise OfficeConversionError(_describe_error(stage, exc)) from exc


def _same_file(first: str, second: Path) -> bool:
    if os.path.normcase(first) == os.path.normcase(str(second)):
        return True
    try:
        return os.path.samefile(first, second)
    except OSError:
        return False


def _convert_document(app, kind: str, source: str, target: str, bootstrap: Path) -> None:
    document = None
    stage = "configure_security"
    try:
        app.Visible = False
        app.DisplayAlerts = 0
        app.AutomationSecurity = 3
        password = uuid.uuid4().hex
        if kind == "word":
            app.Options.UpdateLinksAtOpen = False
            app.Options.SaveNormalPrompt = False
            documents = app.Documents
        else:
            app.EnableEvents = False
            app.AskToUpdateLinks = False
            documents = app.Workbooks
        stage = "verify_bootstrap"
        if documents.Count != 1 or not _same_file(str(documents.Item(1).FullName), bootstrap):
            raise RuntimeError("Office instance does not contain only its bootstrap document")
        documents.Item(1).Close(False)
        if kind == "word":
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
            stage = "open_source"
            document = app.Workbooks.Open(
                Filename=source, UpdateLinks=0, ReadOnly=True, Password=password,
                WriteResPassword=password, IgnoreReadOnlyRecommended=True,
                Notify=False, AddToMru=False, CorruptLoad=1,
            )
            stage = "save_converted"
            document.SaveAs(Filename=target, FileFormat=51, Password="", WriteResPassword="", CreateBackup=False)
    except Exception as exc:
        raise OfficeConversionError(_describe_error(stage, exc)) from exc
    finally:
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
