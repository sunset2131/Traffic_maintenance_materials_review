"""
任务编排器（Pipeline Orchestrator）
串联全部处理模块，作为审核管道的调度中心。

流程：
  ZIP 上传 → 解压过滤 → 域识别 → 匹配检查项 →
  检查项有限并发：
    逐项：文档解析 → AI 提取（一阶段） → 规则预判 → AI 决策（二阶段） →
  材料覆盖分析 → 汇总报告
"""
import json
import logging
import os
import re
import tempfile
import zipfile
from functools import wraps
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextvars import copy_context
from pathlib import Path

from config import (
    BACKEND_DIR,
    MATERIAL_CLASSIFICATION_ENABLED,
    REVIEW_ITEM_CONCURRENCY,
    setting,
    settings_scope,
)

from .archive_handler import extract_and_filter, sanitize_os_account_workbooks, material_workspace
from .domain_detector import detect_domain, validate_requested_domain
from .doc_parser import material_parse_error_hint, parse_material_directory
from .ai_extractor import extract_fields
from .rule_prescreener import prescreen
from .ai_decision import make_decision
from .report_builder import build_report, analyze_coverage
from .material_index import MaterialIndex, build_material_index, material_parse_warning
from .workbook_review import current_review_rule, inferred_domain, review_workbooks, workbook_kinds
from services.document_service_client import DocumentServiceError
from services.aios_client import ModelRequestError
from services.material_workbooks import TEMPLATE_VERSION
from services.domain_catalog import business_domain
from utils.time_utils import select_check_item_time

logger = logging.getLogger(__name__)
from services.review_observability import progress
from services.domain_catalog import category_fields, rule_family
from services.review_scope import attach_rule_snapshot, capture_rule_snapshot, validate_full_report
from services.topology_image import TOPOLOGY_SHEET, topology_images
from services.workbook_extraction_service import extract_workbooks


def _owned_workspace(function):
    @wraps(function)
    def wrapped(*arguments, **kwargs):
        with tempfile.TemporaryDirectory(prefix="review-task-", dir=os.environ.get("REVIEW_WORKSPACE_PARENT")) as workspace:
            token = material_workspace.set(workspace)
            try:
                return function(*arguments, **kwargs)
            finally:
                material_workspace.reset(token)
                logger.info("review_workspace_cleanup task_id=%s", os.environ.get("REVIEW_TASK_ID"))
    return wrapped


def load_rules() -> list[dict]:
    """加载 rules.json 审核规则配置，返回检查项列表"""
    rules_path = BACKEND_DIR / "rules.json"
    with open(rules_path, "r", encoding="utf-8") as f:
        data = json.load(f)
    return data.get("check_items", [])


def _fallback_documents(directory, parse_errors, *, source_root=None, warnings=None):
    docs, blocks = parse_material_directory(directory, source_root=source_root)
    for block in blocks:
        if block.get("parse_error"):
            path = block["path"]
            parse_errors[path] = material_parse_error_hint(block) or parse_errors.get(path, "")
        if warnings is not None and block.get("parse_warning"):
            warnings.append(material_parse_warning(block))
    return docs


def load_synonyms() -> dict:
    """加载 rules.json 的 global_synonyms（字段→同义词列表），供 ai_extractor 动态生成字段提示。"""
    rules_path = BACKEND_DIR / "rules.json"
    with open(rules_path, "r", encoding="utf-8") as f:
        data = json.load(f)
    return data.get("global_synonyms", {})


_CERTIFICATE_HEADERS = {"序号", "域名", "证书类型", "部署组件", "服务器", "证书文件路径", "私钥文件路径", "颁发机构", "签发日期", "到期日期", "剩余天数", "续期方式", "续期负责人", "备注"}
_CERTIFICATE_VALUE_COLUMNS = range(1, 13)


def _certificate_sheet_record(docs: list[dict]) -> tuple[str, str] | None:
    for doc in docs:
        path = str(doc.get("path") or doc.get("file_name") or "").replace("\\", "/")
        if not re.search(r"(?:^|/)(?:5|8)\.1[^/]*系统资产表\.xlsx$", path, re.I):
            continue
        content = str(doc.get("content") or "")
        match = re.search(r"(?m)^===\s*证书清单\s*===$", content)
        if not match:
            continue
        section = content[match.end():]
        next_sheet = re.search(r"(?m)^===\s*.+\s*===$", section)
        if next_sheet:
            section = section[:next_sheet.start()]
        lines = [line.split("\t") for line in section.splitlines() if line.strip()]
        header_position = next((index for index, cells in enumerate(lines) if len(_CERTIFICATE_HEADERS.intersection({cell.strip() for cell in cells})) >= 10), None)
        if header_position is None:
            continue
        for cells in lines[header_position + 1:]:
            if not any(cell.strip() for cell in cells):
                continue
            if any("【示例】" in cell or "模板示例" in cell for cell in cells):
                continue
            values = [cells[index].strip() if index < len(cells) else "" for index in _CERTIFICATE_VALUE_COLUMNS]
            if not any(value and not re.fullmatch(r"(?i)(?:x{1,}|tbd|待填写|待补充|示例|example|n/?a)", value) for value in values):
                continue
            return path, "\t".join(cells).strip()
    return None


def _set_certificate_sheet_presence(fields: dict, docs: list[dict]) -> None:
    if "证书清单" not in fields:
        return
    record = _certificate_sheet_record(docs)
    fields["证书清单"] = {
        "found": record is not None,
        "value": "存在实际证书记录" if record else "不适用",
        "source": record[0] if record else None,
        "evidence": record[1] if record else None,
        "confidence": "high" if record else None,
    }


def _certificate_review_rule(rule: dict) -> dict:
    if "证书清单" not in rule.get("optional_fields", []):
        return rule
    criteria = list(rule.get("semantic_criteria", []))
    criteria.append("证书清单是普通项，空表与示例行不扣分。填写实际记录时，程序检查域名、证书类型、部署组件、服务器是否填写。")
    return {**rule, "semantic_criteria": criteria}


def _topology_field(directory: str, domain: str) -> dict:
    entry = {"found": False, "value": None, "source": None, "evidence": None, "confidence": None}
    root = Path(directory)
    expected = ("8.1" if domain == "BM" else "5.1") + "系统资产表.xlsx"
    try:
        candidates = [path for path in root.iterdir() if path.is_file() and re.sub(r"\s+", "", path.name).casefold() == expected]
        if len(candidates) != 1:
            return entry
        source = candidates[0]
        with zipfile.ZipFile(source) as book:
            if next(topology_images(book), None) is not None:
                return {
                    "found": True, "value": "已嵌入系统拓扑图", "source": f"{root.name}/{source.name}",
                    "evidence": "系统拓扑图工作表中存在有效的提交图片。", "confidence": "high",
                }
    except (OSError, ValueError, zipfile.BadZipFile):
        pass
    return entry


def match_check_items(domain: str, check_dirs: list[dict], rules: list[dict]) -> list[dict]:
    """
    将解压目录中的检查项目录与 rules.json 中的规则进行匹配。

    Args:
        domain: "BM"、"S" 或 "OS"
        check_dirs: domain_detector 返回的检查项目录列表
        rules: load_rules() 返回的检查项规则列表

    Returns:
        [{"rule": {...}, "dir": {...}}, ...]  匹配成功的检查项列表
    """
    # 筛选适用于当前域的规则（domains 是数组）
    domain_rules = [r for r in rules if domain in r.get("domains", [])]

    matched = []
    for rule in domain_rules:
        rule_name = rule.get("name", "")
        # 在检查项目录中寻找匹配（通过标准化后的目录名）
        matched_dir = None
        for d in check_dirs:
            if d["name"] == rule_name:
                matched_dir = d
                break
        if matched_dir:
            matched.append({"rule": rule, "dir": matched_dir})
        else:
            logger.warning(f"规则 '{rule_name}' 在压缩包中未找到对应目录，记录材料缺失")
            matched.append({"rule": rule, "dir": {"name": rule_name, "path": None}})

    return matched


@settings_scope()
@_owned_workspace
def run(zip_bytes: bytes, target_item_names: list[str] | None = None, requested_domain: str | None = None, *, legacy_bm=False, parsed_workbooks=None) -> dict:
    """
    执行审核管道。

    Args:
        zip_bytes: 上传 ZIP 文件的原始字节
        target_item_names: 指定审核项名称；None 表示完整审核

    Returns:
        审核报告 JSON
    """
    # 1. 解压 + 过滤
    extract_dir = extract_and_filter(zip_bytes)
    progress("detecting_domain")
    try:
        domain_info = validate_requested_domain(extract_dir, requested_domain) if requested_domain else detect_domain(extract_dir)
    except Exception as exc:
        raise
    review_domain = domain_info.get("review_domain") or domain_info["domain"]
    domain = rule_family(review_domain)
    workbooks = extract_workbooks(zip_bytes, review_domain, new_review=True)
    if requested_domain is None and domain == "BM":
        workbook_domain = inferred_domain(workbooks.get("assets", {}))
        if workbook_domain in {"B", "M"}:
            review_domain = workbook_domain
            domain_info["review_domain"] = workbook_domain
    allowed_domains = ("B", "M") if legacy_bm and domain == "BM" else (business_domain(review_domain),)
    check_dirs = domain_info["check_dirs"]
    sanitize_os_account_workbooks(extract_dir)
    logger.info(f"解压完成: {extract_dir}")

    logger.info(f"域识别: {domain}, 检查项目录数: {len(check_dirs)}")

    # 3. 加载规则并匹配
    rules = load_rules()
    rule_snapshot = capture_rule_snapshot(rules, review_domain)
    synonyms = load_synonyms()
    items = match_check_items(domain, check_dirs, rules)
    logger.info(f"匹配到 {len(items)} 个检查项")

    review_scope = "full" if target_item_names is None else "partial"
    normalized_targets = _normalize_target_item_names(target_item_names)
    missing_target_items = []
    if target_item_names is not None:
        items, missing_target_items = _filter_target_items(items, normalized_targets)
        logger.info(
            "指定审核项: %s，过滤后剩余 %s 个检查项，缺失 %s 个",
            normalized_targets,
            len(items),
            len(missing_target_items),
        )
    for item in items:
        item["source_root"] = extract_dir
        item["workbooks"] = workbooks
        item["allowed_business_domains"] = allowed_domains
        item["current_template"] = True
    if parsed_workbooks is not None:
        selected_kinds = {kind for name in normalized_targets for kind in workbook_kinds(domain, name)}
        parsed_workbooks.update({kind: value for kind, value in workbooks.items()
                                 if target_item_names is None or kind in selected_kinds})

    initial_directories = [item["dir"]["path"] for item in items if item["dir"].get("path")] if target_item_names is not None else None
    try:
        material_index = build_material_index(extract_dir, classify_ai=setting("MATERIAL_CLASSIFICATION_ENABLED", MATERIAL_CLASSIFICATION_ENABLED), initial_directories=initial_directories)
    except (DocumentServiceError, ModelRequestError):
        raise
    except Exception:
        if setting("MATERIAL_CLASSIFICATION_ENABLED", MATERIAL_CLASSIFICATION_ENABLED):
            raise ModelRequestError("AI_CLASSIFICATION_FAILED") from None
        logger.exception("material index build failed; using directory parsing")
        material_index = None
    progress("reviewing", current_file=None, completed_items=0, total_items=len(items))
    decisions, all_docs, coverage_docs = _run_check_items(items, synonyms, material_index)

    # 5. 材料覆盖分析
    try:
        coverage = analyze_coverage(coverage_docs + all_docs)
    except NotImplementedError as e:
        logger.warning(f"材料覆盖分析尚未实现: {e}")
        coverage = {"status": "module_not_implemented", "detail": str(e)}

    # 6. 构建最终报告
    try:
        report = build_report(domain_info, decisions, coverage)
    except NotImplementedError as e:
        logger.warning(f"报告构建模块尚未实现: {e}")
        report = {
            "system_name": domain_info.get("system_name", "未知"),
            **category_fields(review_domain),
            "check_results": decisions,
            "coverage": coverage,
            "summary": {
                "total": len(decisions),
                "passed": 0,
                "failed": 0,
                "note": f"报告生成模块尚未实现: {e}",
            },
        }

    report["classification_source"] = "aios" if setting("MATERIAL_CLASSIFICATION_ENABLED", MATERIAL_CLASSIFICATION_ENABLED) else "rules"
    report["template_version"] = TEMPLATE_VERSION
    rule_snapshot["template_version"] = TEMPLATE_VERSION
    for decision in report.get("check_results", ()):
        decision["template_version"] = TEMPLATE_VERSION
    attach_rule_snapshot(report, rule_snapshot, review_scope=review_scope)
    _apply_review_scope(
        report=report,
        review_scope=review_scope,
        target_item_names=normalized_targets,
        missing_target_items=missing_target_items,
    )
    if review_scope == "full":
        validate_full_report(report, requested_domain)
    report.update(category_fields(review_domain))
    if legacy_bm and domain == "BM":
        report["asset_domain_policy"] = "legacy_bm"
    return report


@settings_scope()
def _run_check_items(items: list[dict], synonyms: dict, material_index: MaterialIndex | None = None) -> tuple[list[dict], list[dict], list[dict]]:
    """Review check items with limited concurrency; preserve match order."""
    if not items:
        return [], [], []

    workers = max(1, min(setting("REVIEW_ITEM_CONCURRENCY", REVIEW_ITEM_CONCURRENCY), len(items)))
    logger.info("检查项并行: workers=%s items=%s", workers, len(items))

    if workers == 1:
        outcomes = []
        for item in items:
            outcomes.append(_review_one_item(item, synonyms, material_index))
            progress("reviewing", completed_items=len(outcomes))
    else:
        outcomes = [None] * len(items)
        errors: list[tuple[int, BaseException]] = []
        with ThreadPoolExecutor(max_workers=workers, thread_name_prefix="review-item") as pool:
            future_map = {
                pool.submit(copy_context().run, _review_one_item, item, synonyms, material_index): index
                for index, item in enumerate(items)
            }
            for future in as_completed(future_map):
                index = future_map[future]
                try:
                    outcomes[index] = future.result()
                    progress("reviewing", completed_items=sum(outcome is not None for outcome in outcomes))
                except Exception as exc:
                    logger.exception(
                        "检查项失败: %s",
                        items[index]["rule"].get("name", index),
                    )
                    errors.append((index, exc))
        if errors:
            errors.sort(key=lambda item: item[0])
            raise errors[0][1]

    decisions = []
    all_docs = []
    coverage_docs = []
    for decision, docs, item_coverage in outcomes:
        decisions.append(decision)
        all_docs.extend(docs)
        coverage_docs.extend(item_coverage)
    return decisions, all_docs, coverage_docs


def _review_one_item(item: dict, synonyms: dict, material_index: MaterialIndex | None = None) -> tuple[dict, list[dict], list[dict]]:
    """Parse, extract, score one check item. NotImplementedError becomes a placeholder."""
    rule = _certificate_review_rule(item["rule"])
    current = item.get("current_template", False)
    if current:
        rule = current_review_rule(rule, workbook_kinds(rule["domains"][0], rule["name"]))
    logger.info("review_item_started task_id=%s item_name=%s", os.environ.get("REVIEW_TASK_ID"), rule.get("name"))
    check_dir = item["dir"]
    docs: list[dict] = []
    extracted: dict = {}
    prescreen_result: dict = {}
    coverage_docs: list[dict] = []
    fallback_errors: dict[str, str] = {}
    fallback_warnings: list[dict] = []

    if not check_dir.get("path"):
        return {
            "item_name": rule.get("name", check_dir.get("name", "未知")),
            "pass": False,
            "review_status": "failed",
            "score": 0,
            "score_level": "fail",
            "reason": "缺少该检查项对应的材料目录。",
            "missing_fields": list(rule.get("required_fields", [])),
            "critical_missing_fields": list(rule.get("critical_fields", rule.get("required_fields", []))),
            "optional_missing_fields": list(rule.get("optional_fields", [])),
            "semantic_findings": [],
            "suggestions": [f"请补充“{rule.get('name', check_dir.get('name', '该检查项'))}”对应的材料目录及文件。"],
            "fields": {},
        }, docs, coverage_docs

    try:
        try:
            if material_index:
                docs = material_index.documents_under(check_dir["path"])
        except (DocumentServiceError, ModelRequestError):
            raise
        except Exception:
            logger.warning("材料索引读取失败，使用原目录解析。", exc_info=True)
            material_index = None
        if material_index is None:
            docs = _fallback_documents(check_dir["path"], fallback_errors, source_root=item.get("source_root"),
                                       warnings=fallback_warnings)
        coverage_docs = _collect_coverage_docs(check_dir["path"])
        extracted = extract_fields(rule, docs, synonyms=synonyms, material_index=material_index, directory=check_dir["path"])
        topology_required = TOPOLOGY_SHEET in rule.get("program_verified_fields", [])
        workbook_result, not_applicable = None, set()
        if "workbooks" in item:
            workbook_result, not_applicable = review_workbooks(rule, item["workbooks"], item["allowed_business_domains"], extracted, current=current)
        else:
            _set_certificate_sheet_presence(extracted, docs)
            if topology_required:
                extracted[TOPOLOGY_SHEET] = _topology_field(check_dir["path"], rule["domains"][0])
        logger.info("review_item_extracted task_id=%s item_name=%s", os.environ.get("REVIEW_TASK_ID"), rule.get("name"))
        prescreen_result = prescreen(rule, extracted)
        missing = prescreen_result.get("missing_fields", [])
        evidence = "\n\n".join(
            f"--- {d['file_name']} ---\n{d['content']}" for d in docs
        )
        kwargs = {"synonyms": synonyms}
        if current and workbook_result:
            kwargs["workbook_score"] = workbook_result
        if not_applicable:
            kwargs["not_applicable"] = not_applicable
        if workbook_result and workbook_result["violations"]:
            kwargs["program_findings"] = [
                {"field": problem["table_code"], "issue": problem["message"],
                 "evidence": problem["message"], "source": problem.get("source_file"),
                 "blocking": True, "certainty": "confirmed", "verified_by": "program"}
                for problem in workbook_result["violations"]]
        decision = make_decision(rule, extracted, missing, evidence, **kwargs)
        if workbook_result:
            decision["workbook_validation"] = workbook_result
            if "系统等级" in extracted and isinstance(decision.get("fields"), dict):
                decision["fields"]["系统等级"] = extracted["系统等级"]
            decision["suggestions"] = [*(entry["message"] for entry in workbook_result["violations"]),
                                       *(decision.get("suggestions") or []),
                                       *(entry["message"] for entry in workbook_result["advisories"])]
        if topology_required and not extracted.get(TOPOLOGY_SHEET, {}).get("found"):
            advice = "请在《系统资产表》的“系统拓扑图”工作表中嵌入本系统的拓扑图片，并替换模板示例图。"
            decision["suggestions"] = [advice, *(decision.get("suggestions") or [])]
        logger.info("review_item_finished task_id=%s item_name=%s review_status=%s", os.environ.get("REVIEW_TASK_ID"), rule.get("name"), decision.get("review_status"))
        decision["item_name"] = rule.get("name", check_dir["name"])
        parse_errors = fallback_errors
        if material_index and not parse_errors:
            parse_errors = material_index.parse_errors_under(check_dir["path"])
        parse_warnings = material_index.parse_warnings_under(check_dir["path"]) if material_index else fallback_warnings
        if parse_warnings:
            decision["parse_warnings"] = parse_warnings
        if parse_errors:
            decision["parse_errors"] = list(parse_errors)
            details = "、".join(f"{path}（{hint}）" if hint else path for path, hint in parse_errors.items())
            decision["reason"] = "部分材料解析失败，结果可能不完整：" + details + "。" + str(decision.get("reason") or "")
            if decision.get("pass") is True:
                decision["review_status"] = "warning"
                decision["score_level"] = "warning"
            else:
                decision["pass"] = False
                decision["review_status"] = "failed"
        decision.update(select_check_item_time(docs))
        return decision, docs, coverage_docs
    except NotImplementedError as e:
        logger.warning(f"检查项 '{rule.get('name')}' 模块尚未实现: {e}")
        fallback_decision = {
            "item_name": rule.get("name", "未知"),
            "pass": False,
            "review_status": "failed",
            "reason": f"模块尚未实现: {e}",
            "missing_fields": prescreen_result.get("missing_fields", []),
            "suggestions": [],
            "fields": extracted,
            "prescreen": prescreen_result,
        }
        fallback_decision.update(select_check_item_time(docs))
        if not coverage_docs:
            coverage_docs = _collect_coverage_docs(check_dir["path"])
        return fallback_decision, docs, coverage_docs


def _normalize_target_item_names(target_item_names: list[str] | None) -> list[str]:
    if target_item_names is None:
        return []
    result = []
    seen = set()
    for name in target_item_names:
        item_name = str(name or "").strip()
        if not item_name or item_name in seen:
            continue
        seen.add(item_name)
        result.append(item_name)
    return result


def _filter_target_items(
    items: list[dict],
    target_item_names: list[str],
) -> tuple[list[dict], list[str]]:
    target_set = set(target_item_names)
    if not target_set:
        return [], []

    matched_names = {item["rule"].get("name", "") for item in items}
    filtered = [
        item
        for item in items
        if item["rule"].get("name", "") in target_set
    ]
    missing = [name for name in target_item_names if name not in matched_names]
    return filtered, missing


def _apply_review_scope(
    report: dict,
    review_scope: str,
    target_item_names: list[str],
    missing_target_items: list[str],
) -> None:
    report["review_scope"] = review_scope
    report["target_item_names"] = target_item_names
    if missing_target_items:
        report["missing_target_items"] = missing_target_items


def _collect_coverage_docs(dir_path: str) -> list[dict]:
    """
    为材料覆盖分析收集文件名/路径清单。

    coverage 关注“材料是否存在”，即使正文解析失败（例如 .doc 不是有效 Word）
    也应能通过文件名识别存在性。该清单不参与 AI 字段提取。
    """
    docs = []
    if not os.path.isdir(dir_path):
        return docs

    for root, _dirs, files in os.walk(dir_path):
        for name in files:
            if name.startswith("~$"):
                continue
            file_path = os.path.join(root, name)
            rel_path = os.path.relpath(file_path, dir_path).replace("\\", "/")
            docs.append({
                "file_name": name,
                "path": rel_path,
                "content": "",
            })

    return docs
