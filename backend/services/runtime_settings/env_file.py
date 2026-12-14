import os
import re
import tempfile
from dataclasses import dataclass
from pathlib import Path

from .catalog import SettingsError


_ASSIGNMENT = re.compile(r"^\s*([A-Za-z][A-Za-z0-9_]*)\s*=")


@dataclass(frozen=True)
class EnvFile:
    content: bytes
    values: dict


def parse_env(content):
    try:
        lines = content.decode("utf-8-sig").splitlines()
    except UnicodeDecodeError:
        raise SettingsError(".env 必须是 UTF-8 文件。") from None
    values = {}
    for line_number, line in enumerate(lines, 1):
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        assignment = _ASSIGNMENT.match(line)
        if not assignment:
            raise SettingsError(f".env 第 {line_number} 行不是有效配置。")
        if assignment[1].upper().startswith(("AI_", "AIOS_", "OPENAI_", "HANDOVER_PROFILE_AI_")):
            continue
        value = line[assignment.end():].strip()
        if value.startswith(("'", '"')) and (len(value) < 2 or value[-1] != value[0]):
            raise SettingsError(f".env 第 {line_number} 行引号不完整。")
        values.setdefault(assignment[1], value.strip('"').strip("'"))
    return EnvFile(content, values)


def read_env_file(path):
    try:
        return parse_env(path.read_bytes())
    except FileNotFoundError:
        return EnvFile(b"", {})
    except OSError:
        raise SettingsError("无法读取服务器 .env。", status=503) from None


def update_text(original, fields):
    text = original.content.decode("utf-8-sig")
    ending = "\r\n" if "\r\n" in text else "\n"
    remaining = dict(fields)
    result = []
    for line in text.splitlines(keepends=True):
        assignment = _ASSIGNMENT.match(line)
        key = assignment[1] if assignment else None
        if key not in fields:
            result.append(line)
        elif key in remaining:
            result.append(_line(key, remaining.pop(key), line[len(line.rstrip("\r\n")):] or ending))
    if remaining and result and not result[-1].endswith(("\r", "\n")):
        result[-1] += ending
    result.extend(_line(key, value, ending) for key, value in remaining.items())
    candidate = parse_env("".join(result).encode("utf-8-sig" if original.content.startswith(b"\xef\xbb\xbf") else "utf-8"))
    for key, value in fields.items():
        if candidate.values.get(key) != _env_string(value):
            raise SettingsError("配置值无法写入 .env。", fields={key: "请检查引号或路径格式。"})
    return candidate


def _env_string(value):
    return str(value).lower() if type(value) is bool else str(value)


def _line(key, value, ending):
    return f"{key}={_env_string(value)}{ending}"


def _permissions(temp, path):
    if os.name == "nt":
        import win32api
        import win32con
        import win32security

        flags = win32security.DACL_SECURITY_INFORMATION
        if path is not None and path.exists():
            descriptor = win32security.GetFileSecurity(str(path), flags)
        else:
            token = win32security.OpenProcessToken(win32api.GetCurrentProcess(), win32con.TOKEN_QUERY)
            try:
                user, _ = win32security.GetTokenInformation(token, win32security.TokenUser)
            finally:
                token.Close()
            dacl = win32security.ACL()
            dacl.AddAccessAllowedAce(win32security.ACL_REVISION, win32con.GENERIC_ALL, user)
            descriptor = win32security.SECURITY_DESCRIPTOR()
            descriptor.SetSecurityDescriptorDacl(True, dacl, False)
        win32security.SetFileSecurity(str(temp), flags, descriptor)
    else:
        temp.chmod(0o600)


def _replace(path, data, permissions_from):
    descriptor, name = tempfile.mkstemp(dir=path.parent, prefix=".settings-")
    temp = Path(name)
    try:
        with os.fdopen(descriptor, "wb") as output:
            _permissions(temp, permissions_from)
            output.write(data)
            output.flush()
            os.fsync(output.fileno())
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


def save_env(path, original, candidate):
    backup = path.with_name(".env.settings-backup")
    try:
        if path.is_symlink() or backup.is_symlink():
            raise SettingsError("请在服务器上直接维护链接形式的 .env。", status=409)
        if read_env_file(path).content != original.content:
            raise SettingsError(".env 已被修改，请重新加载后再保存。", status=409)
        if path.is_file():
            _replace(backup, original.content, None)
        if read_env_file(path).content != original.content:
            raise SettingsError(".env 已被修改，请重新加载后再保存。", status=409)
        _replace(path, candidate.content, path)
    except SettingsError:
        raise
    except Exception:
        raise SettingsError("服务器无法写入或备份 .env，请检查文件权限。", status=503) from None
