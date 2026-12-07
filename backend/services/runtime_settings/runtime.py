import codecs
import hashlib
import hmac
import json
import os
import secrets
from pathlib import Path
from threading import RLock
from types import MappingProxyType
from urllib.parse import urlsplit, urlunsplit

from . import store
from .boundary import configure_bootstrap_targets, validate_target
from .catalog import FIELDS, GROUPS, SettingsError, configured_value, resolve_values
from .deployment import validate_deployment
from .env_file import read_env_file, save_env, update_text


TARGETS = {
    "AI_BASE_URL": ("AI_API_KEY",),
    "ASSET_QA_AI_BASE_URL": ("ASSET_QA_AI_API_KEY",),
    "SMTP_HOST": ("SMTP_PASSWORD",),
    "HANDOVER_PROFILE_AI_BASE_URL": ("HANDOVER_PROFILE_AI_API_KEY",),
}


def _settings_encryption_key(process_env, file_values):
    return (
        process_env.get("SETTINGS_ENCRYPTION_KEY")
        or os.environ.get("SETTINGS_ENCRYPTION_KEY")
        or file_values.get("SETTINGS_ENCRYPTION_KEY", "")
    )


class SettingsRuntime:
    def __init__(self, session_factory, path, process_env, *, build_path=None):
        self.session_factory = session_factory
        self.path = Path(path)
        self.process_env = dict(process_env)
        self.build_path = build_path
        self.lock = RLock()
        self.token_key = secrets.token_bytes(32)
        self.reload_state = {"status": "ok", "message": ""}
        self.environment = read_env_file(self.path)
        self.encryption_key = _settings_encryption_key(self.process_env, self.environment.values)
        self.attempted_content = self.environment.content
        self.observed_content = self.environment.content
        self.bootstrap, self.bootstrap_sources = resolve_values(self.process_env, self.environment.values, {})
        configure_bootstrap_targets(self.bootstrap)
        with self.session_factory() as db:
            self.rows = store.load_groups(db)
        self._publish(self.environment, self.rows)

    def live(self):
        return self.active

    def _token(self, value):
        encoded = value if isinstance(value, bytes) else json.dumps(value, sort_keys=True, ensure_ascii=False).encode()
        return hmac.new(self.token_key, encoded, hashlib.sha256).hexdigest()

    def _values(self, environment, rows):
        overrides = {}
        for row in rows.values():
            overrides.update(row["values_json"])
            for key, ciphertext in row["secrets_json"].items():
                if not configured_value(self.process_env, key)[1]:
                    overrides[key] = store.decrypt_value(key, ciphertext, self.encryption_key)
        return resolve_values(self.process_env, environment.values, overrides)

    def _publish(self, environment, rows):
        values, sources = self._values(environment, rows)
        self._install(environment, rows, values, sources)

    def _install(self, environment, rows, values, sources):
        self.environment = environment
        self.rows = rows
        self.effective = values
        self.sources = sources
        self.active = MappingProxyType({
            key: value for key, value in values.items() if FIELDS[key].apply_action == "live"
        })

    def refresh(self, *, force=False, client="", wait_for_stability=False):
        with self.lock:
            environment = None
            try:
                environment = read_env_file(self.path)
                if wait_for_stability and environment.content != self.observed_content:
                    self.observed_content = environment.content
                    return
                if not force and environment.content == self.attempted_content:
                    return
                values, sources = self._values(environment, self.rows)
                edited = {key for key, field in FIELDS.items() if field.apply_action == "live"
                          and values[key] != self.effective[key]}
                for target, credentials in TARGETS.items():
                    changed_target = target in edited or (target == "SMTP_HOST" and "SMTP_PORT" in edited)
                    if changed_target and any(
                        sources[key] in {"web", "process"} and values[key] for key in credentials
                    ):
                        raise SettingsError(
                            "文件中的服务地址已改变，请先恢复该通道的页面凭证覆盖，再重载。",
                            fields={target: "现有页面凭证不能用于文件中的新地址。"},
                        )
                self._validate_live(values, edited, {}, from_file=True)
                if edited:
                    self._record_reload(edited, client)
                self._install(environment, self.rows, values, sources)
                self.attempted_content = environment.content
                self.observed_content = environment.content
                self.reload_state = {"status": "ok", "message": ""}
            except SettingsError as error:
                if environment is not None:
                    self.attempted_content = environment.content
                else:
                    self.attempted_content = None
                self.reload_state = {"status": "error", "message": str(error), "fields": error.fields}
                if force:
                    raise

    def _record_reload(self, edited, client):
        with self.session_factory.begin() as db:
            if "NOTIFICATION_ENABLED" in edited:
                _discard_pending_notifications(db)
            for group in GROUPS:
                keys = [key for key in edited if FIELDS[key].group == group]
                if keys:
                    store.add_event(db, group, keys, "file", client, "reload")

    def _group_version(self, group, rows=None):
        return (self.rows if rows is None else rows).get(group, {}).get("version", 0)

    def _version(self, group, values, sources):
        groups = {group}
        if group == "notifications":
            groups.add("mail")
        if group == "mail":
            groups.add("notifications")
        return self._token({
            key: [values[key], sources[key]] for key, field in FIELDS.items() if field.group in groups
        })

    def view(self):
        with self.lock:
            built = self._read_built_values()
            return {"groups": [{
                "key": group, "label": label, "version": self._group_version(group),
                "effective_version": self._version(group, self.effective, self.sources),
                "file_version": self._token(self.environment.content),
                "fields": [self._field_view(key, field, built)
                           for key, field in FIELDS.items() if field.group == group],
            } for group, label in GROUPS.items()], "reload": dict(self.reload_state)}

    def _read_built_values(self):
        if self.build_path:
            try:
                data = json.loads(self.build_path.read_text(encoding="utf-8"))
                return data if isinstance(data, dict) else {}
            except (OSError, ValueError):
                pass
        return {}

    def _field_view(self, key, field, built):
        desired = self.effective[key]
        value = desired
        source = self.sources[key]
        if field.apply_action == "rebuild":
            value = built.get(key)
            source = self.bootstrap_sources[key]
        elif field.apply_action != "live":
            value = self.bootstrap[key]
            source = self.bootstrap_sources[key]
        pending = field.status == "available" and value != desired
        data = {
            "key": key, "label": field.label, "type": field.type, "advanced": field.advanced,
            "source": source, "status": field.status, "apply_action": field.apply_action,
            "secret": field.secret, "secret_configured": bool(value) if field.secret else False,
            "pending": pending,
        }
        if field.minimum is not None:
            data["minimum"] = field.minimum
        if field.maximum is not None:
            data["maximum"] = field.maximum
        if field.secret:
            if pending:
                data["next_secret_configured"] = bool(desired)
        else:
            data["value"] = _display_value(key, value)
            if pending:
                data["next_value"] = _display_value(key, desired)
        if source == "process":
            raw, found = configured_value(self.environment.values, key)
            if found and field.secret:
                data["file_secret_configured"] = bool(raw)
            elif found:
                try:
                    data["file_value"] = _display_value(key, field.parse(raw))
                except ValueError:
                    data["file_value_error"] = True
        return data

    def _instructions(self, group, edits):
        if group not in GROUPS:
            raise SettingsError("设置分组不存在。", status=404)
        if not isinstance(edits, dict) or not edits or len(edits) > len(FIELDS):
            raise SettingsError("请提供要修改的字段。")
        result, errors = {}, {}
        for key, change in edits.items():
            field = FIELDS.get(key)
            if field is None or field.group != group:
                errors[key] = "此字段不属于该设置分组。"
                continue
            if field.status == "deprecated":
                errors[key] = "该设置已废弃。"
                continue
            if not isinstance(change, dict):
                errors[key] = "设置操作无效。"
                continue
            action = change.get("action")
            try:
                if action == "set" and set(change) == {"action", "value"}:
                    result[key] = field.parse(change["value"])
                elif action == "restore_file" and field.apply_action == "live" and set(change) == {"action"}:
                    result[key] = None
                else:
                    errors[key] = "请使用保存或恢复文件配置。"
            except ValueError:
                errors[key] = "请输入该字段支持的值。"
        if errors:
            raise SettingsError("请检查设置字段。", fields=errors)
        return result

    def _set_values(self, row, edits, *, encrypted=True):
        plain, secured = dict(row["values_json"]), dict(row["secrets_json"])
        for key, value in edits.items():
            if value is None:
                plain.pop(key, None)
                secured.pop(key, None)
            elif FIELDS[key].secret and encrypted:
                secured[key] = store.encrypt_value(key, value, self.encryption_key)
            else:
                secured.pop(key, None)
                plain[key] = value
        return {**row, "values_json": plain, "secrets_json": secured, "version": row["version"] + 1}

    def _validate_live(self, values, edited, provided, *, from_file=False):
        for field, credential_fields in TARGETS.items():
            touches_target = field in edited or (field == "SMTP_HOST" and "SMTP_PORT" in edited)
            touches_secret = any(key in edited for key in credential_fields)
            if touches_target or touches_secret:
                address = values[field]
                if address:
                    validate_target(field, address, port=values["SMTP_PORT"])
                if address and touches_target and not from_file:
                    file_values, _ = resolve_values(self.process_env, self.environment.values, {})
                    file_matches = values[field] == file_values[field] and (
                        field != "SMTP_HOST" or values["SMTP_PORT"] == file_values["SMTP_PORT"]
                    )
                    unsafe = {
                        key: "请为新地址确认凭证。" for key in credential_fields
                        if values[key] and (
                            configured_value(self.process_env, key)[1]
                            or key not in provided
                            or (provided[key] is None and not file_matches)
                        )
                    }
                    if unsafe:
                        raise SettingsError("更换服务地址时，请同时填写凭证或恢复该目标的文件配置。", fields=unsafe)
        if "ZIP_FILENAME_ENCODING" in edited:
            try:
                codecs.lookup(values["ZIP_FILENAME_ENCODING"])
            except LookupError:
                raise SettingsError("ZIP 编码不可识别。", fields={"ZIP_FILENAME_ENCODING": "不支持此编码。"}) from None
        document_edits = set(edited) & {"LIBREOFFICE_PATH", "ANTIWORD_PATH", "ANTIWORD_MAP"}
        if document_edits:
            from .document_tools import resolve_document_tools

            rejected = document_edits.intersection(resolve_document_tools(values).rejected_settings)
            if rejected:
                raise SettingsError("工具须位于认可的服务器安装目录，字符映射须使用文件名。", fields={
                    key: "工具路径或字符映射不可用。" for key in rejected
                })

    def save(self, group, payload, client):
        edits = self._instructions(group, payload.get("changes"))
        with self.lock:
            self.refresh()
            if self.reload_state["status"] == "error":
                only_restore = all(value is None for value in edits.values())
                if not only_restore:
                    raise SettingsError(".env 当前无法重载，请修正文件后再保存。", status=409)
            types = {FIELDS[key].apply_action == "live" for key in edits}
            if len(types) != 1:
                raise SettingsError("即时配置和部署配置请分别保存。")
            if payload.get("file_version") != self._token(self.environment.content):
                raise SettingsError("文件配置已更新，请重新加载后再保存。", status=409)
            if types == {True}:
                runtime_edits = {}
                standby_edits = {}
                for key, value in edits.items():
                    if configured_value(self.process_env, key)[1] and value is not None:
                        standby_edits[key] = value
                    else:
                        runtime_edits[key] = value
                if standby_edits and runtime_edits:
                    raise SettingsError("进程环境下的文件备用值请单独保存。")
                if runtime_edits:
                    self._save_runtime(group, payload, runtime_edits, client)
                    if self.reload_state["status"] == "error":
                        self.attempted_content = None
                else:
                    self._save_file(group, payload, standby_edits, client)
            else:
                self._save_file(group, payload, edits, client)
            return self.view()

    def _guard(self, group, payload, rows, values, sources):
        if type(payload.get("group_version")) is not int or (
            payload["group_version"] != self._group_version(group, rows)
            or payload.get("effective_version") != self._version(group, values, sources)
        ):
            raise SettingsError("该组设置已更新，请重新加载后再保存。", status=409)

    def _save_runtime(self, group, payload, edits, client):
        with self.session_factory.begin() as db:
            store.lock_group(db, group)
            rows = store.load_groups(db)
            previous, sources = self._values(self.environment, rows)
            self._guard(group, payload, rows, previous, sources)
            row = self._set_values(rows[group], edits)
            rows[group] = row
            values, sources = self._values(self.environment, rows)
            edited = {key for key in edits if values[key] != previous[key]}
            self._validate_live(values, edited, edits)
            if "NOTIFICATION_ENABLED" in edited:
                _discard_pending_notifications(db)
            store.update_group(db, group, row["version"], row["values_json"], row["secrets_json"])
            store.add_event(db, group, edits, "web", client, "runtime")
        self._install(self.environment, rows, values, sources)

    def _save_file(self, group, payload, edits, client):
        self._guard(group, payload, self.rows, self.effective, self.sources)
        candidate = update_text(self.environment, edits)
        values, sources = self._values(candidate, self.rows)
        file_values = {**values, **edits}
        validate_deployment(file_values, self.effective, edits, self.path.parent, self.bootstrap)
        edited = {key for key in edits if file_values[key] != self.effective[key] and FIELDS[key].apply_action == "live"}
        self._validate_live(file_values, edited, edits)
        save_env(self.path, self.environment, candidate)
        self.attempted_content = candidate.content
        self.observed_content = candidate.content
        self._install(candidate, self.rows, values, sources)
        try:
            with self.session_factory.begin() as db:
                store.add_event(db, group, edits, "web", client, "file")
        except Exception:
            self.reload_state = {"status": "warning", "message": "配置文件已保存，修改历史暂不可用。"}

    def probe_values(self, group, mode, raw_edits):
        with self.lock:
            if group not in GROUPS or mode not in {"saved", "draft"}:
                raise SettingsError("设置测试参数无效。")
            if mode == "saved" or not raw_edits:
                return dict(self.effective)
            edits = self._instructions(group, raw_edits)
            if any(FIELDS[key].apply_action != "live" for key in edits):
                candidate = update_text(self.environment, edits)
                values, _ = self._values(candidate, self.rows)
                validate_deployment(values, self.effective, edits, self.path.parent, self.bootstrap)
                return values
            current = self.rows.get(group, {"version": 0, "values_json": {}, "secrets_json": {}})
            row = self._set_values(current, edits, encrypted=False)
            values, _ = self._values(self.environment, {**self.rows, group: row})
            self._validate_live(values, {key for key in edits if values[key] != self.effective[key]}, edits)
            return values

    def history(self, group, limit, offset):
        with self.session_factory() as db:
            return store.history(db, group, limit, offset)


def _display_value(key, value):
    if value and (key.endswith("_BASE_URL") or key == "VITE_API_PROXY_TARGET"):
        try:
            parts = urlsplit(value)
            if parts.username or parts.password or parts.query or parts.fragment:
                return urlunsplit((parts.scheme, parts.netloc.rsplit("@", 1)[-1], parts.path, "", ""))
        except ValueError:
            return ""
    return value


def _discard_pending_notifications(db):
    from db.transactions import begin_write
    from services.milestone_summary_manager import discard_pending_notifications

    begin_write(db)
    discard_pending_notifications(db)
