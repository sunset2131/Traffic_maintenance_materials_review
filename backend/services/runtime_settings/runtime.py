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
from .deployment import MANAGEMENT_HINTS, deployment_mode, managed_by, validate_deployment
from .document_service_settings import (
    DOCUMENT_SERVICE_FIELDS,
    SNAPSHOT_KEYS,
    TOKEN_FIELD,
    URL_FIELD,
    file_token_reused,
    resolve_document_settings,
    validate_token,
)
from .document_service_target import is_protocol_switch, normalize_base_url
from .env_file import read_env_file, save_env, update_text


TARGETS = {
    "SMTP_HOST": ("SMTP_PASSWORD",),
}
DOCUMENT_GROUP = "document_tools"
# Authenticate URL and token records under a separate name from raw credentials.
DOCUMENT_CREDENTIAL = "DOCUMENT_SERVICE_TOKEN:binding"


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
        self.deployment_mode = deployment_mode(self.process_env)
        self.build_path = build_path
        self.lock = RLock()
        self.token_key = secrets.token_bytes(32)
        self.reload_state = {"status": "ok", "message": ""}
        self.environment = read_env_file(self.path)
        self.encryption_key = _settings_encryption_key(self.process_env, self.environment.values)
        self.attempted_content = self.environment.content
        self.observed_content = self.environment.content
        self.bootstrap, self.bootstrap_sources = resolve_values(self.process_env, self.environment.values, {})
        self._deployment_owners = {
            key: owner for key, field in FIELDS.items()
            if (owner := managed_by(self.deployment_mode, key, field, self.bootstrap_sources[key]))
        }
        configure_bootstrap_targets(self.bootstrap)
        with self.session_factory() as db:
            self.rows = store.load_groups(db)
        self._publish(self.environment, self.rows)

    def live(self):
        return self.active

    def _token(self, value):
        encoded = value if isinstance(value, bytes) else json.dumps(value, sort_keys=True, ensure_ascii=False).encode()
        return hmac.new(self.token_key, encoded, hashlib.sha256).hexdigest()

    def _values(self, environment, rows, *, draft_credential=None):
        overrides = {}
        for row in rows.values():
            overrides.update({k:v for k,v in row["values_json"].items() if k in FIELDS})
            if TOKEN_FIELD in row["values_json"]:
                overrides[TOKEN_FIELD] = None
            for key, ciphertext in row["secrets_json"].items():
                if key in FIELDS and not configured_value(self.process_env, key)[1]:
                    if key == TOKEN_FIELD:
                        overrides[key] = self._document_credential(ciphertext)
                    else:
                        overrides[key] = store.decrypt_value(key, ciphertext, self.encryption_key)
        if draft_credential is not None:
            overrides[TOKEN_FIELD] = draft_credential
        document = resolve_document_settings(self.process_env, environment.values, overrides)
        values, sources = resolve_values(self.process_env, environment.values, overrides, document_service=document)
        return values, sources, document

    def _document_credential(self, ciphertext):
        try:
            if isinstance(ciphertext, str):
                return json.loads(store.decrypt_value(DOCUMENT_CREDENTIAL, ciphertext, self.encryption_key))
        except (ValueError, RecursionError):
            pass
        return None

    def _publish(self, environment, rows):
        self._install(environment, rows, *self._values(environment, rows))

    def _install(self, environment, rows, values, sources, document):
        self.environment = environment
        self.rows = rows
        self.effective = values
        self.sources = sources
        self.document = document
        self.active = MappingProxyType({
            key: value for key, value in values.items()
            if key in SNAPSHOT_KEYS or FIELDS[key].apply_action == "live"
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
                values, sources, document = self._values(environment, self.rows)
                self._validate_document_reload(environment, document)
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
                self._install(environment, self.rows, values, sources, document)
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

    def _validate_document_reload(self, environment, document):
        previous = self.environment.values
        current = environment.values
        if file_token_reused(previous, current):
            raise SettingsError("更换文件中的文档解析服务基址时须同时更新 Token。", fields={
                TOKEN_FIELD: "请在文件中配置新基址对应的 Token。",
            })
        if document.errors and any(previous.get(key) != current.get(key) for key in DOCUMENT_SERVICE_FIELDS):
            raise SettingsError("文档解析服务配置校验失败。", fields=document.errors)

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
        version = {
            key: [values[key], sources[key]] for key, field in FIELDS.items() if field.group in groups
        }
        if group == DOCUMENT_GROUP:
            version.update({key: values[key] for key in SNAPSHOT_KEYS})
        return self._token(version)

    def view(self):
        with self.lock:
            built = self._read_built_values()
            from .probes import aios_status
            return {"aios": aios_status(), "deployment_mode": self.deployment_mode, "groups": [{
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
        owner = self._deployment_owners.get(key)
        if owner == "frontend":
            # The backend's .env and defaults tell us nothing about the separate frontend.
            value = None
        elif field.apply_action == "rebuild":
            value = built.get(key)
            if owner == "build" and not isinstance(value, bool):
                value = None
            source = self.bootstrap_sources[key]
        elif field.apply_action != "live":
            value = self.bootstrap[key]
            source = self.bootstrap_sources[key]
        pending = not owner and field.status == "available" and value != desired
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
        if owner:
            data.update(read_only=True, managed_by=owner)
        elif source == "process":
            raw, found = configured_value(self.environment.values, key)
            if found and field.secret:
                data["file_secret_configured"] = bool(raw)
            elif found:
                try:
                    value = normalize_base_url(raw) if key == URL_FIELD and raw else field.parse(raw)
                    data["file_value"] = _display_value(key, value)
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
            if key in self._deployment_owners:
                errors[key] = MANAGEMENT_HINTS[self._deployment_owners[key]]
                continue
            if field.status == "deprecated":
                errors[key] = "该设置已废弃。"
                continue
            if key in DOCUMENT_SERVICE_FIELDS and configured_value(self.process_env, key)[1]:
                errors[key] = "此字段由进程环境锁定，请在部署中修改。"
                continue
            if not isinstance(change, dict):
                errors[key] = "设置操作无效。"
                continue
            action = change.get("action")
            try:
                if action == "set" and set(change) == {"action", "value"}:
                    value = change["value"]
                    if key == URL_FIELD:
                        result[key] = normalize_base_url(value)
                    elif key == TOKEN_FIELD:
                        result[key] = validate_token(value)
                    else:
                        result[key] = field.parse(value)
                elif action == "restore_file" and field.apply_action == "live" and set(change) == {"action"}:
                    result[key] = None
                else:
                    errors[key] = "请使用保存或恢复文件配置。"
            except ValueError:
                errors[key] = "请输入该字段支持的值。"
        if errors:
            raise SettingsError("请检查设置字段。", fields=errors)
        return result

    def _set_values(self, row, edits, *, encrypted=True, document_url=""):
        plain, secured = dict(row["values_json"]), dict(row["secrets_json"])
        for key, value in edits.items():
            if value is None:
                plain.pop(key, None)
                secured.pop(key, None)
            elif FIELDS[key].secret and encrypted:
                if key == TOKEN_FIELD:
                    plain.pop(key, None)
                    value = json.dumps({"url": document_url, "token": value})
                name = DOCUMENT_CREDENTIAL if key == TOKEN_FIELD else key
                secured[key] = store.encrypt_value(name, value, self.encryption_key)
            else:
                secured.pop(key, None)
                if key == TOKEN_FIELD:
                    plain.pop(key, None)
                else:
                    plain[key] = value
        return {**row, "values_json": plain, "secrets_json": secured, "version": row["version"] + 1}

    def _prepare_document_edits(self, edits, document):
        token = edits.get(TOKEN_FIELD)
        if token is not None and token == document.token and document.errors:
            raise SettingsError("修复文档解析服务配对时须提供新 Token。", fields={
                TOKEN_FIELD: "请使用与当前值不同的 Token。",
            })
        if URL_FIELD not in edits:
            return edits, document.url
        url = edits[URL_FIELD]
        if url is None:
            if token is not None:
                raise SettingsError("恢复服务基址时会同时恢复部署 Token。", fields={
                    TOKEN_FIELD: "请一起恢复文件配置，或使用当前基址轮换 Token。",
                })
            return {**edits, TOKEN_FIELD: None}, ""
        if url != document.url and (token is None or token == document.token):
            # Rebind only an existing web credential on an explicit protocol edit.
            # Keep restore_file, deployment credentials and passive reloads separate.
            if (
                document.token_source == "web" and not document.errors and document.token
                and (TOKEN_FIELD not in edits or token is not None)
                and is_protocol_switch(document.url, url)
            ):
                return {**edits, TOKEN_FIELD: document.token}, url
            raise SettingsError("更换服务基址时须同时提供新 Token。", fields={
                TOKEN_FIELD: "请输入与新基址配对的不同 Token。",
            })
        if url == document.url and TOKEN_FIELD in edits:
            edits = {key: value for key, value in edits.items() if key != URL_FIELD}
        return edits, url

    def _validate_document_edits(self, document, edits):
        if document.errors and not DOCUMENT_SERVICE_FIELDS.isdisjoint(edits):
            raise SettingsError("文档解析服务配置校验失败。", fields=document.errors)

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

    def save(self, group, payload, client):
        if group == "review_ai":
            raise SettingsError("AIOS 仅支持部署配置。")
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
            previous, sources, document = self._values(self.environment, rows)
            self._guard(group, payload, rows, previous, sources)
            edits, document_url = self._prepare_document_edits(edits, document)
            row = self._set_values(rows[group], edits, document_url=document_url)
            rows[group] = row
            values, sources, document = self._values(self.environment, rows)
            self._validate_document_edits(document, edits)
            edited = {key for key in edits if values[key] != previous[key]}
            self._validate_live(values, edited, edits)
            if "NOTIFICATION_ENABLED" in edited:
                _discard_pending_notifications(db)
            store.update_group(db, group, row["version"], row["values_json"], row["secrets_json"])
            store.add_event(db, group, edits, "web", client, "runtime")
        self._install(self.environment, rows, values, sources, document)

    def _save_file(self, group, payload, edits, client):
        self._guard(group, payload, self.rows, self.effective, self.sources)
        candidate = update_text(self.environment, edits)
        values, sources, document = self._values(candidate, self.rows)
        file_values = {**values, **edits}
        validate_deployment(file_values, self.effective, edits, self.path.parent, self.bootstrap,
                            separate_frontend="FRONTEND_PORT" in self._deployment_owners)
        edited = {key for key in edits if file_values[key] != self.effective[key] and FIELDS[key].apply_action == "live"}
        self._validate_live(file_values, edited, edits)
        save_env(self.path, self.environment, candidate)
        self.attempted_content = candidate.content
        self.observed_content = candidate.content
        self._install(candidate, self.rows, values, sources, document)
        try:
            with self.session_factory.begin() as db:
                store.add_event(db, group, edits, "web", client, "file")
        except Exception:
            self.reload_state = {"status": "warning", "message": "配置文件已保存，修改历史暂不可用。"}

    def probe_values(self, group, mode, raw_edits):
        with self.lock:
            if group == "review_ai":
                if mode != "saved" or raw_edits is not None:
                    raise SettingsError("AIOS 不支持草稿试调。")
                return {}
            if group not in GROUPS or mode not in ("saved", "draft"):
                raise SettingsError("设置测试参数无效。")
            if mode == "saved" or not raw_edits:
                return dict(self.effective)
            edits = self._instructions(group, raw_edits)
            if any(FIELDS[key].apply_action != "live" for key in edits):
                candidate = update_text(self.environment, edits)
                values, _, _ = self._values(candidate, self.rows)
                validate_deployment(values, self.effective, edits, self.path.parent, self.bootstrap,
                                    separate_frontend="FRONTEND_PORT" in self._deployment_owners)
                return values
            return self._draft_runtime_values(group, edits, self.rows, self.effective, self.document)

    def document_probe_values(self, payload):
        with self.lock:
            mode = payload.get("mode")
            if mode == "saved":
                return dict(self.active)
            if mode != "draft":
                raise SettingsError("请选择测试已保存配置或草稿。")
            edits = self._instructions(DOCUMENT_GROUP, payload.get("changes"))
            other_fields = edits.keys() - DOCUMENT_SERVICE_FIELDS
            if other_fields:
                raise SettingsError("文档解析服务草稿只能包含基址和 Token。", fields={
                    key: "该字段不属于文档解析服务测试。" for key in other_fields
                })
            try:
                current = read_env_file(self.path)
            except SettingsError as error:
                if error.status == 503:
                    raise
                current = None
            if (
                current is None
                or current.content != self.environment.content
                or payload.get("file_version") != self._token(self.environment.content)
            ):
                raise SettingsError("文件配置已更新，请重新加载后再测试。", status=409)
            with self.session_factory() as db:
                rows = store.load_groups(db)
            previous, sources, document = self._values(self.environment, rows)
            self._guard(DOCUMENT_GROUP, payload, rows, previous, sources)
            return self._draft_runtime_values(DOCUMENT_GROUP, edits, rows, previous, document)

    def _draft_runtime_values(self, group, edits, rows, previous, document):
        edits, document_url = self._prepare_document_edits(edits, document)
        current = rows.get(group, {"version": 0, "values_json": {}, "secrets_json": {}})
        row = self._set_values(current, edits, encrypted=False)
        token = edits.get(TOKEN_FIELD)
        draft_credential = {"url": document_url, "token": token} if token is not None else None
        values, _, document = self._values(self.environment, {**rows, group: row}, draft_credential=draft_credential)
        self._validate_document_edits(document, edits)
        self._validate_live(values, {key for key in edits if values[key] != previous[key]}, edits)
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
