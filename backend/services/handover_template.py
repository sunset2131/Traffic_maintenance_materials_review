"""Immutable code-shipped email templates."""
from __future__ import annotations

import hashlib
from datetime import datetime
from html import escape
from pathlib import Path

from config import HANDOVER_AI_DIRECT_PREFILL_ENABLED, HANDOVER_DEFAULT_TEMPLATE_VERSION
from .handover_errors import bad_request


PENDING = "【待确认：{}】"
TEMPLATE_V1_ID = "v1"


def template_hash(version: str) -> str:
    if version != TEMPLATE_V1_ID:
        raise bad_request("UNKNOWN_TEMPLATE", "指定的邮件模板版本不存在。", {"template_version": version})
    canonical_source = Path(__file__).read_text(encoding="utf-8").replace("\r\n", "\n")
    return hashlib.sha256(canonical_source.encode("utf-8")).hexdigest()


def list_templates() -> dict:
    return {
        "default_version": HANDOVER_DEFAULT_TEMPLATE_VERSION,
        "items": [{"version": TEMPLATE_V1_ID, "hash": template_hash(TEMPLATE_V1_ID), "label": "确认交维邮件 v1"}],
    }


def render_template(version: str, profile: dict | None, system_name: str) -> tuple[str, str]:
    template_hash(version)
    values = profile or {}
    get = lambda key, label: _value(values.get(key), label)
    name = get("system_name", "系统名称") if values else (system_name or PENDING.format("系统名称"))
    today = datetime.now().strftime("%Y%m%d")
    subject = f"关于{name}交维新进展-{today}"
    rows = [
        ("系统名称", name, "系统等级", get("system_level", "系统等级")),
        ("运维科室", get("operations_department", "运维科室"), "运维主管", get("operations_manager", "运维主管")),
        ("运维团队", get("operations_team", "运维团队"), "开发科室", get("development_department", "开发科室")),
        ("开发主管", get("development_manager", "开发主管"), "开发团队", get("development_team", "开发团队")),
        ("运营科室", get("business_department", "运营科室"), "运营主管", get("business_manager", "运营主管")),
        ("运营团队", get("business_team", "运营团队"), "数据库科室", get("database_department", "数据库科室")),
        ("数据库主管", get("database_manager", "数据库主管"), "数据库团队", get("database_team", "数据库团队")),
        ("主机OS维护科室", get("host_os_department", "主机OS维护科室"), "主机OS维护主管", get("host_os_manager", "主机OS维护主管")),
        ("主机OS维护团队", get("host_os_team", "主机OS维护团队"), "涉及团队", get("involved_teams", "涉及团队")),
    ]
    table_rows = "".join(
        "<tr>"
        f'<th style="border:1px solid #cbd5e1;padding:8px;background:#f8fafc;text-align:left">{escape(a)}</th>'
        f'<td style="border:1px solid #cbd5e1;padding:8px">{escape(str(b))}</td>'
        f'<th style="border:1px solid #cbd5e1;padding:8px;background:#f8fafc;text-align:left">{escape(c)}</th>'
        f'<td style="border:1px solid #cbd5e1;padding:8px">{escape(str(d))}</td>'
        "</tr>" for a, b, c, d in rows
    )
    html = f"""
<div style="font-family:Microsoft YaHei,Arial,sans-serif;color:#172033;line-height:1.7;font-size:14px">
  <p>各位好：</p>
  <p>现将涉及 {escape(str(get('involved_teams', '涉及团队')))} 的 {escape(str(name))} 交维进展同步如下。并行维护自 {escape(str(get('handover_start_date', '并行维护开始日期')))} 开始，暂定期限为 {escape(str(get('handover_duration', '并行维护期限')))}。</p>
  <table style="width:100%;border-collapse:collapse;margin:16px 0">{table_rows}</table>
  <p>后续如有更新，请及时通知。</p>
  <h3 style="font-size:16px;margin:18px 0 6px">维护工作边界划分提要</h3>
  <p>{escape(str(get('maintenance_boundary', '维护工作边界')))}</p>
  <h3 style="font-size:16px;margin:18px 0 6px">账号管理</h3>
  <p>{escape(str(get('account_management', '账号管理')))}</p>
  <h3 style="font-size:16px;margin:18px 0 6px">工程配合</h3>
  <p>{escape(str(get('engineering_coordination', '工程配合')))}</p>
  <h3 style="font-size:16px;margin:18px 0 6px">安全加固</h3>
  <p>{escape(str(get('security_hardening', '安全加固')))}</p>
  <h3 style="font-size:16px;margin:18px 0 6px">系统故障处理服务</h3>
  <p>{escape(str(get('incident_handling', '故障处理')))}</p>
  <p style="margin-top:22px">{escape(str(get('signature_name', '签名姓名')))}<br>{escape(str(get('signature_phone', '签名手机')))}<br>{escape(str(get('signature_email', '签名邮箱')))}</p>
</div>
""".strip()
    return subject, html


def _value(entry: dict | None, label: str) -> str:
    if not isinstance(entry, dict):
        return PENDING.format(label)
    direct = (
        HANDOVER_AI_DIRECT_PREFILL_ENABLED
        and entry.get("status") == "resolved"
        and entry.get("confidence") == "high"
        and bool(entry.get("source_file"))
        and bool(entry.get("evidence"))
        and bool(entry.get("format_valid", True))
        and bool(entry.get("secret_free", False))
    )
    return str(entry.get("value")) if direct and entry.get("value") else PENDING.format(label)
