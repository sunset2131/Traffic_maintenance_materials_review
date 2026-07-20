"""
任务编排器（Pipeline Orchestrator）
串联全部处理模块，作为审核管道的调度中心。

流程：
  ZIP 上传 → 解压过滤 → 域识别 → 匹配检查项 →
  逐项：文档解析 → AI 提取（一阶段） → 规则预判 → AI 决策（二阶段） →
  材料覆盖分析 → 汇总报告
"""
import json
import logging
import os

from config import BACKEND_DIR, ENTITY_EXTRACTION_ENABLED

from .archive_handler import extract_and_filter
from .domain_detector import detect_domain
from .doc_parser import parse_directory
from .ai_extractor import extract_fields
from .rule_prescreener import prescreen
from .ai_decision import make_decision
from .report_builder import build_report, analyze_coverage
from .entity_extractor import extract_entity_information
from utils.time_utils import select_check_item_time

logger = logging.getLogger(__name__)


def load_rules() -> list[dict]:
    """加载 rules.json 审核规则配置，返回检查项列表"""
    rules_path = BACKEND_DIR / "rules.json"
    with open(rules_path, "r", encoding="utf-8") as f:
        data = json.load(f)
    return data.get("check_items", [])


def load_synonyms() -> dict:
    """加载 rules.json 的 global_synonyms（字段→同义词列表），供 ai_extractor 动态生成字段提示。"""
    rules_path = BACKEND_DIR / "rules.json"
    with open(rules_path, "r", encoding="utf-8") as f:
        data = json.load(f)
    return data.get("global_synonyms", {})


def match_check_items(domain: str, check_dirs: list[dict], rules: list[dict]) -> list[dict]:
    """
    将解压目录中的检查项目录与 rules.json 中的规则进行匹配。

    Args:
        domain: "BM" 或 "S"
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
            logger.warning(f"规则 '{rule_name}' 在压缩包中未找到对应目录，跳过")

    return matched


def run(zip_bytes: bytes, target_item_names: list[str] | None = None) -> dict:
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
    logger.info(f"解压完成: {extract_dir}")

    # Entity extraction is deliberately independent from selected review items.
    # It scans the complete uploaded ZIP and never affects scoring decisions.
    entity_information = extract_entity_information(
        extract_dir,
        enabled=ENTITY_EXTRACTION_ENABLED,
    )

    # 2. 域识别
    domain_info = detect_domain(extract_dir)
    domain = domain_info["domain"]
    check_dirs = domain_info["check_dirs"]
    logger.info(f"域识别: {domain}, 检查项目录数: {len(check_dirs)}")

    # 3. 加载规则并匹配
    rules = load_rules()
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

    # 4. 逐检查项处理
    decisions = []
    all_docs = []  # 收集全部文档用于材料覆盖分析
    coverage_docs = []  # 覆盖分析额外扫描文件名/路径，即使正文解析失败也可识别材料存在

    for item in items:
        rule = item["rule"]
        check_dir = item["dir"]

        # 预初始化，便于 except 占位时回填（Day4-5 make_decision 实现后此分支不再走到）
        docs = []
        extracted = {}
        prescreen_result = {}

        try:
            # 4a. 文档解析
            docs = parse_directory(check_dir["path"])
            all_docs.extend(docs)
            coverage_docs.extend(_collect_coverage_docs(check_dir["path"]))

            # 4b. 第一阶段 AI：信息提取（证据驱动，传 synonyms 动态生成字段提示）
            extracted = extract_fields(rule, docs, synonyms=synonyms)

            # 4c. 规则预判：识别缺失字段
            prescreen_result = prescreen(rule, extracted)
            missing = prescreen_result.get("missing_fields", [])

            # 4d. 第二阶段 AI：评分决策
            # 拼接证据链（所有文档内容摘要）
            evidence = "\n\n".join(
                f"--- {d['file_name']} ---\n{d['content']}" for d in docs
            )

            decision = make_decision(rule, extracted, missing, evidence, synonyms=synonyms)
            decision["item_name"] = rule.get("name", check_dir["name"])
            decision.update(select_check_item_time(docs))
            decisions.append(decision)

        except NotImplementedError as e:
            logger.warning(f"检查项 '{rule.get('name')}' 模块尚未实现: {e}")
            # 占位结果，后续模块实现后自动生效
            # 一阶段提取与规则预判已跑出，回填便于查看（make_decision 实现后此分支不再走到）
            fallback_decision = {
                "item_name": rule.get("name", "未知"),
                "pass": None,
                "reason": f"模块尚未实现: {e}",
                "missing_fields": prescreen_result.get("missing_fields", []),
                "suggestions": [],
                "fields": extracted,
                "prescreen": prescreen_result,
            }
            fallback_decision.update(select_check_item_time(docs))
            decisions.append(fallback_decision)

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
            "domain": domain,
            "check_results": decisions,
            "coverage": coverage,
            "summary": {
                "total": len(decisions),
                "passed": 0,
                "failed": 0,
                "note": f"报告生成模块尚未实现: {e}",
            },
        }

    _apply_review_scope(
        report=report,
        review_scope=review_scope,
        target_item_names=normalized_targets,
        missing_target_items=missing_target_items,
    )
    report["extracted_information"] = entity_information

    return report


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
