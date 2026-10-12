"""Task-local block classification, source catalog and evidence retrieval."""
from __future__ import annotations

import os
import re
import json
from concurrent.futures import ThreadPoolExecutor

from config import AI_API_KEY, AI_MAX_RETRIES, MATERIAL_CLASSIFICATION_CHUNK_SIZE, MATERIAL_CLASSIFICATION_CONCURRENCY, MATERIAL_CLASSIFICATION_MAX_CHUNKS
from .ai_client import create_chat_completion
from .material_security import scrub_classification_text

from .doc_parser import parse_directory, parse_structured_directory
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
    result["categories"] = sorted(categories or {"other"})
    return result


class MaterialIndex:
    def __init__(self, root_dir: str, docs: list[dict], blocks: list[dict]):
        self.root_dir = os.path.abspath(root_dir)
        self.docs = docs
        self.blocks = [classify_block(block) for block in blocks]
        self.files: dict[str, dict] = {}
        self.warnings = []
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
        prefix = os.path.relpath(directory, self.root_dir).replace("\\", "/").strip("/")
        if prefix == ".":
            return list(self.docs)
        result = []
        for doc in self.docs:
            path = str(doc.get("path") or "").replace("\\", "/")
            if path.startswith(prefix + "/"):
                result.append({**doc, "path": path[len(prefix) + 1:]})
        return result

    def parse_errors_under(self, directory: str) -> list[str]:
        prefix = os.path.relpath(directory, self.root_dir).replace("\\", "/").strip("/")
        return [
            path for path, entry in self.files.items()
            if any(block.get("parse_error") for block in entry["blocks"])
            and (prefix == "." or path.startswith(prefix + "/"))
        ]

    def classify_with_ai(self) -> None:
        if not AI_API_KEY:
            return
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
            if current and size + encoded_size > MATERIAL_CLASSIFICATION_CHUNK_SIZE:
                batches.append(current)
                current, size = [], 0
            current.append(entry)
            size += encoded_size
        if current:
            batches.append(current)
        if len(batches) > MATERIAL_CLASSIFICATION_MAX_CHUNKS:
            skipped = [entry for batch in batches[MATERIAL_CLASSIFICATION_MAX_CHUNKS:] for entry in batch]
            locations = "、".join(f"{entry['file']}#{entry['id']}" for entry in skipped[:8])
            self.warnings.append(f"分类预览超过处理上限，{len(skipped)} 个未处理块保留规则分类：{locations}。")
            batches = batches[:MATERIAL_CLASSIFICATION_MAX_CHUNKS]

        def classify_batch(batch):
            for _attempt in range(max(1, AI_MAX_RETRIES)):
                try:
                    response = create_chat_completion(messages=[
                        {"role": "system", "content": '将文档内容块多标签分类。返回 {"blocks":[{"id":0,"categories":["asset_host"],"concrete":true}]}。类别仅 asset_host、interface、account、program、intro、other。介绍性架构/功能/集成段落标 intro；仅有具体清单、配置或部署数据才标 concrete=true。网址不是主机；人名不是账号。混合块可多标签。不要提取实体，不推测未出现的信息。'},
                        {"role": "user", "content": json.dumps(batch, ensure_ascii=False)},
                    ], json_object=True)
                    payload = json.loads(response.choices[0].message.content or "{}")
                    items = payload.get("blocks")
                    ids = {entry["id"] for entry in batch}
                    if not isinstance(items, list) or {item.get("id") for item in items if isinstance(item, dict)} != ids:
                        raise ValueError("incomplete classification")
                    if any(not isinstance(item.get("categories"), list) or not item["categories"] or not set(item["categories"]) <= set(CATEGORY_TERMS) | {"other"} or not isinstance(item.get("concrete"), bool) for item in items):
                        raise ValueError("invalid classification")
                    return items, None
                except Exception:
                    pass
            return [], "、".join(str(entry["file"]) + "#" + str(entry["id"]) for entry in batch[:3])

        if not batches:
            return
        with ThreadPoolExecutor(max_workers=max(1, min(MATERIAL_CLASSIFICATION_CONCURRENCY, len(batches)))) as pool:
            results = list(pool.map(classify_batch, batches))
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
        for position, block in enumerate(self.blocks):
            content = str(block.get("content") or "")
            if not content:
                continue
            path = str(block.get("path") or "")
            if level == 0 and prefix and not path.startswith(prefix + "/"):
                continue
            categories = set(block["categories"])
            lexical = sum(term in (path + " " + content).lower() for term in terms)
            category_score = len(categories & desired)
            file_score = len(self.files.get(path, {}).get("categories", set()) & desired)
            if level < 2 and not (lexical or category_score or (level == 1 and file_score)):
                continue
            score = lexical * 4 + category_score * 2 + file_score
            ranked.append((-score, position, block))
        ranked.sort(key=lambda item: item[:2])
        result = []
        used = 0
        time_docs = {doc.get("path"): doc for doc in self.docs}
        for _score, _position, block in ranked:
            if used >= limit:
                break
            base = time_docs.get(block.get("path"), {})
            location = block.get("source_location") or {}
            content = str(block.get("content") or "")[:max(0, limit - used)]
            result.append({**base, **block, "content": content, "retrieval_score": -_score, "file_name": f"{block.get('path')} [block_id={block.get('block_id')}; {location}]"})
            used += len(content) + 100
        return result


@office_conversion_session()
def build_material_index(root_dir: str, classify_ai: bool = False) -> MaterialIndex:
    if not os.path.isdir(root_dir):
        raise ValueError("material directory does not exist")
    index = MaterialIndex(root_dir, parse_directory(root_dir), parse_structured_directory(root_dir))
    if classify_ai:
        try:
            index.classify_with_ai()
        except Exception:
            index.warnings.append("材料分类异常，已保留规则结果并回退关键词检索。")
    return index
