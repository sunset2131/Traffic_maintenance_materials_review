"""Local, deterministic keyword fixture from the Samuel calibration. No inference API."""
import json
import re

CHUNKS = re.compile(r"^--- (.+?) ---[ \t]*\r?$", re.M)


def extract(prompt):
    headline, marker, material = prompt.partition("【材料内容】\n")
    if not marker:
        return {}
    schema = headline.rsplit("【待提取字段】", 1)[-1].split("【OS专项证据及适用性要求】", 1)[0]
    markers = list(CHUNKS.finditer(material))
    passages = []
    for i, match in enumerate(markers):
        end = markers[i + 1].start() if i + 1 < len(markers) else len(material)
        for line in material[match.end():end].splitlines():
            line = line.strip()
            if len(line) > 300 or line.startswith(("表头：", "【", "[", "...", "…")):
                continue
            passages.append((match.group(1), line))
    result = {}
    for spec in re.findall(r"^- ([^\n]+)$", schema, re.M):
        parts = re.fullmatch(r"([^（]+?)(?:（(.+)）)?", spec.strip())
        if not parts:
            continue
        field, terms = parts.groups()
        choices = []
        for rank, term in enumerate([field, *(terms.split("/") if terms else [])]):
            if not term or len(term) < 2:
                continue
            for source, quote in passages:
                index = quote.casefold().find(term.casefold())
                if index < 0:
                    continue
                tail = quote[index + len(term):]
                after = re.match(r"\s*[：:=]\s*(.+)$", tail)
                kind = 0
                if after:
                    value = after.group(1).split("\t", 1)[0].strip()
                elif tail.startswith("\t"):
                    value = tail.split("\t")[1].strip()
                    kind = 1
                elif index >= 0 and len(quote) >= len(term) + 8:
                    value = quote
                    kind = 2
                else:
                    continue
                if len(value) >= 2 and value not in {"暂无", "空白", "XXX", "xxx", "XX", "--"}:
                    choices.append((kind, rank, len(quote), source, quote, value))
        if choices:
            _, _, _, source, quote, value = min(choices)
            result[field] = {"found": True, "source": source, "evidence": quote,
                             "value": value, "confidence": "medium"}
        else:
            result[field] = {"found": False}
    return result


def scoring(prompt):
    structured = prompt.split("【结构化输入】\n", 1)[-1].split("\n\n【材料证据】", 1)[0]
    data = json.loads(structured)
    fields = data.get("current_fields", {})
    found = sum(item.get("found") is True for item in fields.values())
    quoted = sum(bool(item.get("evidence")) for item in fields.values())
    return {"semantic_matches": [], "semantic_findings": [], "deductions": [],
            "score_detail": {"compliance": 30 if found else 12, "evidence_quality": 15 if quoted else 4,
                             "defect_risk": 15 if not data.get("missing_fields") else 7},
            "reason": "固定验收模型按字段和原句计分",
            "missing_fields": data.get("missing_fields", []), "suggestions": []}
