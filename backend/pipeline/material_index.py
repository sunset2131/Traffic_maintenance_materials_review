"""Task-local block classification, source catalog and evidence retrieval."""
from __future__ import annotations

import os
import re
import json
import logging
import threading
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextvars import copy_context

from config import AI_API_KEY, AI_MAX_RETRIES, MATERIAL_CLASSIFICATION_CHUNK_SIZE, MATERIAL_CLASSIFICATION_CONCURRENCY, MATERIAL_CLASSIFICATION_MAX_CHUNKS, document_service_settings, setting, settings_scope, settings_values
from services.document_service_client import DocumentServiceError
from .ai_client import create_chat_completion
from .material_security import scrub_classification_text

from .doc_parser import material_parse_error_hint, parse_material_directory, SUPPORTED_EXTS
from .office_converter import office_conversion_session

CATEGORY_TERMS = {
    "asset_host": ("资产", "主机", "服务器", "hostname", "host:", "host：", "hosts", "ip地址", "ip:", "ip：", "ipv4", "ipv6"),
    "interface": ("接口", "api", "服务台", "故障处理", "http方法", "请求方法"),
    "account": ("账号", "账户", "用户名", "权限", "资产配置管理", "username", "accounts"),
    "program": ("程序", "软件", "部署", "安装", "配置路径", "nginx", "keepalive", "redis", "tomcat", "版本", "program", "software"),
    "intro": ("架构", "功能介绍", "系统集成", "建设背景", "系统简介"),
}
DETAIL_CATEGORIES = {"asset_host", "interface", "account", "program"}
DETAIL_RE = re.compile(r"(?:[:：=\t]|\d+\.\d+|/[\w.-]+|\b(?:GET|POST|PUT|DELETE|PATCH)\b)", re.I)
logger = logging.getLogger(__name__)


def classify_block(block: dict) -> dict:
    result = dict(block)
    preview = str(block.get("content") or "")[:600]
    context = " ".join([
        str(block.get("path") or block.get("file_name") or ""),
        str(block.get("section") or ""),
        " ".join(str(value) for value in block.get("source_headers", [])),
    ]).lower()
    text = context + " " + preview.lower()
    categories = {category for category, terms in CATEGORY_TERMS.items() if any(term in text for term in terms)}
    columns = block.get("source_columns") or []
    concrete = bool(columns or DETAIL_RE.search(preview))
    if not concrete:
        categories -= DETAIL_CATEGORIES
    if "interface" in categories and not (re.search(r"https?://|\b(?:GET|POST|PUT|DELETE|SOAP|REST|RPC)\b|接口名称|请求参数", preview, re.I)):
        categories.discard("interface")
    if "program" in categories and not (columns or re.search(r"版本\s*[:：=]|安装路径|配置路径|配置文件\s*[:：=]|端口\s*[:：=]|\d+\.\d+|/[\w.-]+|systemctl|service_name", preview, re.I)):
        categories.discard("program")
    categories.update(set(block.get("categories") or []) & set(CATEGORY_TERMS))
    result["categories"] = sorted(categories or {"other"})
    return result


class MaterialIndex:
    def __init__(self, root_dir: str, docs: list[dict], blocks: list[dict]):
        self.root_dir = os.path.abspath(root_dir)
        self.docs = docs
        self.blocks = [classify_block(block) for block in blocks]
        self.files: dict[str, dict] = {}
        self.warnings = []
        self._lazy_lock = threading.RLock()
        self._pending_paths = []
        self._classify_ai = False
        self._settings_snapshot = None
        self._expansion_failure = None
        for block in self.blocks:
            path = str(block.get("path") or block.get("file_name") or "").replace("\\", "/")
            entry = self.files.setdefault(path, {"categories": set(), "blocks": []})
            entry["categories"].update(block["categories"])
            entry["blocks"].append(block)
            if block.get("parse_error"):
                self.warnings.append(f"文件 {path} 结构化解析失败。")
        blocked_paths = {path for path, entry in self.files.items() if any(block.get("content") and not block.get("parse_error") for block in entry["blocks"])}
        for doc in self.docs:
            path = str(doc.get("path") or "")
            if path not in blocked_paths and doc.get("content"):
                fallback = classify_block({**doc, "block_id": "flat-fallback", "source_location": {}})
                self.blocks.append(fallback)
                entry = self.files.setdefault(path, {"categories": set(), "blocks": []})
                entry["categories"].update(fallback["categories"])
                entry["blocks"].append(fallback)
                self.warnings.append(f"文件 {path} 仅有全文回退，未生成结构化位置。")
        for path, entry in self.files.items():
            file_categories = sorted(entry["categories"])
            for block in entry["blocks"]:
                block["file_categories"] = file_categories

    def documents_under(self, directory: str) -> list[dict]:
        with self._lazy_lock:
            docs = self.docs
        prefix = os.path.relpath(directory, self.root_dir).replace("\\", "/").strip("/")
        if prefix == ".":
            return list(docs)
        result = []
        for doc in docs:
            path = str(doc.get("path") or "").replace("\\", "/")
            if path.startswith(prefix + "/"):
                result.append(dict(doc))
        return result

    def parse_errors_under(self, directory: str) -> dict[str, str]:
        with self._lazy_lock:
            files = self.files
        prefix = os.path.relpath(directory, self.root_dir).replace("\\", "/").strip("/")
        errors = {}
        for path, entry in files.items():
            if prefix != "." and not path.startswith(prefix + "/"):
                continue
            for block in entry["blocks"]:
                if block.get("parse_error"):
                    errors[path] = material_parse_error_hint(block) or errors.get(path, "")
        return errors

    def parse_warnings_under(self, directory: str) -> list[dict]:
        with self._lazy_lock:
            blocks = self.blocks
        prefix = os.path.relpath(directory, self.root_dir).replace("\\", "/").strip("/")
        return [material_parse_warning(block) for block in blocks
                if block.get("parse_warning") and (prefix == "." or block["path"].startswith(prefix + "/"))]

    @settings_scope()
    def classify_with_ai(self) -> None:
        if not setting("AI_API_KEY", AI_API_KEY):
            return
        chunk_size = setting("MATERIAL_CLASSIFICATION_CHUNK_SIZE", MATERIAL_CLASSIFICATION_CHUNK_SIZE)
        max_chunks = setting("MATERIAL_CLASSIFICATION_MAX_CHUNKS", MATERIAL_CLASSIFICATION_MAX_CHUNKS)
        retries = max(1, setting("AI_MAX_RETRIES", AI_MAX_RETRIES))
        from services.review_observability import progress
        progress("classifying", current_file=None)
        batches = []
        current = []
        size = 0
        for position, block in enumerate(self.blocks):
            if not block.get("content"):
                continue
            if set(block["categories"]) == {"intro"}:
                continue
            entry = {
                "id": position,
                "file": block.get("path"),
                "section": block.get("section"),
                "headers": block.get("source_headers", []),
                "preview": scrub_classification_text(str(block.get("content")))[:500],
            }
            entry = {key: scrub_classification_text(value) if isinstance(value, str) else value for key, value in entry.items()}
            entry["headers"] = [scrub_classification_text(str(value))[:80] for value in entry["headers"][:8]]
            encoded_size = len(json.dumps(entry, ensure_ascii=False))
            if current and size + encoded_size > chunk_size:
                batches.append(current)
                current, size = [], 0
            current.append(entry)
            size += encoded_size
        if current:
            batches.append(current)
        if len(batches) > max_chunks:
            skipped = [entry for batch in batches[max_chunks:] for entry in batch]
            locations = "、".join(f"{entry['file']}#{entry['id']}" for entry in skipped[:8])
            self.warnings.append(f"分类预览超过处理上限，{len(skipped)} 个未处理块保留规则分类：{locations}。")
            batches = batches[:max_chunks]

        def classify_batch(batch):
            request_budget = [retries]
            for _attempt in range(retries):
                if request_budget[0] <= 0:
                    break
                try:
                    response = create_chat_completion(messages=[
                        {"role": "system", "content": '将文档内容块多标签分类。返回 {"blocks":[{"id":0,"categories":["asset_host"],"concrete":true}]}。类别仅 asset_host、interface、account、program、intro、other。介绍性架构/功能/集成段落标 intro；仅有具体清单、配置或部署数据才标 concrete=true。网址不是主机；人名不是账号。混合块可多标签。不要提取实体，不推测未出现的信息。'},
                        {"role": "user", "content": json.dumps(batch, ensure_ascii=False)},
                    ], json_object=True, request_budget=request_budget, purpose="classification", attempt=_attempt + 1)
                    payload = json.loads(response.choices[0].message.content or "{}")
                    items = payload.get("blocks")
                    ids = {entry["id"] for entry in batch}
                    if not isinstance(items, list) or {item.get("id") for item in items if isinstance(item, dict)} != ids:
                        raise ValueError("incomplete classification")
                    if any(not isinstance(item.get("categories"), list) or not item["categories"] or not set(item["categories"]) <= set(CATEGORY_TERMS) | {"other"} or not isinstance(item.get("concrete"), bool) for item in items):
                        raise ValueError("invalid classification")
                    return items, None
                except Exception as exc:
                    logger.warning("classification_retry task_id=%s attempt=%s error_type=%s", os.environ.get("REVIEW_TASK_ID"), _attempt + 1, type(exc).__name__)
            return [], "、".join(str(entry["file"]) + "#" + str(entry["id"]) for entry in batch[:3])

        if not batches:
            return
        workers = setting("MATERIAL_CLASSIFICATION_CONCURRENCY", MATERIAL_CLASSIFICATION_CONCURRENCY)
        with ThreadPoolExecutor(max_workers=max(1, min(workers, len(batches)))) as pool:
            futures = {pool.submit(copy_context().run, classify_batch, batch): position for position, batch in enumerate(batches)}
            results = []
            for future in as_completed(futures):
                results.append(future.result())
                logger.info("classification_batch_finished task_id=%s batch=%s completed=%s total=%s", os.environ.get("REVIEW_TASK_ID"), futures[future] + 1, len(results), len(batches))
        for items, error in results:
            if error:
                self.warnings.append(f"分类失败：{error}；保留规则结果并使用关键词检索。")
                continue
            for item in items:
                block = self.blocks[item["id"]]
                categories = set(block["categories"]) | set(item["categories"])
                if not item["concrete"]:
                    categories -= (set(item["categories"]) & DETAIL_CATEGORIES) - set(block["categories"])
                block["categories"] = sorted(categories - {"other"} or {"other"})
                self.files[str(block.get("path") or "")]["categories"].update(block["categories"])
        for entry in self.files.values():
            for block in entry["blocks"]:
                block["file_categories"] = sorted(entry["categories"])

    def retrieve(self, check_item: dict, synonyms: dict, level: int = 0, directory: str | None = None, limit: int = 24000) -> list[dict]:
        if level > 0:
            self.expand()
        with self._lazy_lock:
            blocks, files, docs = self.blocks, self.files, self.docs
        fields = check_item.get("required_fields", [])
        terms = [check_item.get("name", ""), *fields]
        for field in fields:
            terms.extend(synonyms.get(field, []))
        terms = [str(term).lower() for term in terms if len(str(term)) >= 2]
        desired = {category for category, values in CATEGORY_TERMS.items() if any(value in " ".join(terms) for value in values)}
        prefix = ""
        if directory:
            prefix = os.path.relpath(directory, self.root_dir).replace("\\", "/").strip("/")
            if prefix == ".":
                prefix = ""
        ranked = []
        for position, block in enumerate(blocks):
            content = str(block.get("content") or "")
            if not content:
                continue
            path = str(block.get("path") or "")
            if level == 0 and prefix and not path.startswith(prefix + "/"):
                continue
            categories = set(block["categories"])
            if "_search_text" not in block:
                block["_search_text"] = (path + " " + content).lower()
            normalized = block["_search_text"]
            lexical = sum(term in normalized for term in terms)
            category_score = len(categories & desired)
            file_score = len(files.get(path, {}).get("categories", set()) & desired)
            if level < 2 and not (lexical or category_score or (level == 1 and file_score)):
                continue
            score = lexical * 4 + category_score * 2 + file_score
            ranked.append((-score, position, block))
        ranked.sort(key=lambda item: item[:2])
        result = []
        used = 0
        time_docs = {doc.get("path"): doc for doc in docs}
        for _score, _position, block in ranked:
            if used >= limit:
                break
            base = time_docs.get(block.get("path"), {})
            content = str(block.get("content") or "")[:max(0, limit - used)]
            # Keep the prompt reference compact. The block carries its complete coordinates.
            title = f"{block.get('path')} [block_id={block.get('block_id')}]"
            result.append({**base, **block, "content": content, "retrieval_score": -_score, "file_name": title})
            used += len(content) + 100
        return result

    def expand(self):
        with self._lazy_lock:
            if self._expansion_failure:
                raise DocumentServiceError(*self._expansion_failure)
            if not self._pending_paths:
                return
            with settings_scope(self._settings_snapshot):
                try:
                    extra_docs, extra_blocks = parse_material_directory(self.root_dir, self._pending_paths)
                except DocumentServiceError as exc:
                    self._expansion_failure = (exc.code, exc.status, exc.request_id)
                    raise
                extra = MaterialIndex(self.root_dir, extra_docs, extra_blocks)
                if self._classify_ai:
                    extra.classify_with_ai()
            expanded = MaterialIndex(self.root_dir, self.docs + extra.docs, self.blocks + extra.blocks)
            self.docs, self.blocks, self.files = expanded.docs, expanded.blocks, expanded.files
            self.warnings.extend(expanded.warnings)
            self.warnings.extend(extra.warnings)
            self._pending_paths = []


def material_parse_warning(block: dict) -> dict:
    return {"path": block["path"], "code": block["parse_warning"], "hint": block["parse_warning_hint"],
            "source_location": block["source_location"]}


@settings_scope()
@office_conversion_session()
def build_material_index(root_dir: str, classify_ai: bool = False, initial_directories: list[str] | None = None) -> MaterialIndex:
    if not os.path.isdir(root_dir):
        raise ValueError("material directory does not exist")
    pending = []
    if initial_directories is None:
        docs, blocks = parse_material_directory(root_dir)
    else:
        selected = [Path(directory).resolve() for directory in initial_directories]
        paths = [path for path in Path(root_dir).rglob("*") if path.is_file() and path.suffix.lower() in SUPPORTED_EXTS and not path.name.startswith("~$")]
        initial = [path for path in paths if any(path.resolve().is_relative_to(directory) for directory in selected)]
        pending = [path for path in paths if path not in initial]
        docs, blocks = parse_material_directory(root_dir, initial)
    index = MaterialIndex(root_dir, docs, blocks)
    index._pending_paths = pending
    index._classify_ai = classify_ai
    index._settings_snapshot = {**settings_values(), **document_service_settings()}
    if classify_ai:
        try:
            index.classify_with_ai()
        except Exception:
            index.warnings.append("材料分类异常，已保留规则结果并回退关键词检索。")
    return index
