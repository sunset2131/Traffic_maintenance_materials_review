"""Offline paired review replay. Run as python -m experiments.markdown_evaluation from backend."""
import argparse
from collections import Counter
from copy import deepcopy
import hashlib
import hmac
import json
import logging
import math
import os
from pathlib import Path
import re
import secrets
from threading import local
from tempfile import TemporaryDirectory
from time import perf_counter_ns
from types import SimpleNamespace
from unittest.mock import patch
from urllib.parse import urlsplit

from experiments import markdown_fixture as fixture


def context(doc, text):
    """Only metadata belonging to this block, never a guessed adjacent heading."""
    location = doc.get("source_location") or {}
    parts = []
    for label, raw in (("工作表", location.get("sheet_name") or location.get("sheet")),
                       ("章节", doc.get("section")), ("表头", "\t".join(doc.get("source_headers") or []))):
        value = " ".join(str(raw or "").split())
        if value and len(value) <= 128 and value not in " ".join(text.split()):
            parts.append(f"{label}={value}")
    return "【上下文】" + " / ".join(parts) if parts else ""


def decorate(text, label, arm):
    prefix = label + "\n" if label and arm in ("C", "D") else ""
    if arm in ("A", "C"):
        return prefix, ""
    # A code block preserves tabs, literal pipes, line order and exact quotes.
    size = max((len(match[0]) for match in re.finditer(r"~+", text)), default=0)
    fence = "~" * max(3, size + 1)
    return prefix + fence + "\n", "\n" + fence


def render(arm, docs, fields, synonyms, original, log, digest, item=None):
    """Reconstruct production excerpts and verify byte parity before intervening."""
    from pipeline import ai_extractor as ai

    limit = ai.setting("MAX_TEXT_LENGTH", ai.MAX_TEXT_LENGTH)
    terms = ai._collect_priority_terms(fields, synonyms)

    def order(doc):
        score, density = ai._score_doc_for_fields(doc, terms)
        return -doc.get("retrieval_score", 0), -density, -score

    ranked = sorted(docs, key=order)
    catalog = "\n".join(f"- {d['file_name']}" for d in docs if d.get("file_name"))[:limit // 4]
    base = f"【文件清单】\n{catalog}" if catalog else ""
    output = base
    used = len(base)
    stats = Counter()
    for doc in ranked:
        content, _ = ai.scrub_secret(str(doc.get("content", "")))
        if not content.strip():
            continue
        remaining = limit - used - 32
        if remaining <= 500:
            break
        excerpt = ai._excerpt_around_terms(content, terms, min(len(content), 5000, max(1200, remaining)))
        title = f"--- {doc.get('file_name', '')} ---\n"
        head = ("\n\n" if base else "") + title
        label, _ = ai.scrub_secret(context(doc, excerpt))
        prefix, suffix = decorate(excerpt, label, arm)
        before = min(len(excerpt), max(0, limit - len(base) - len(head)))
        after = min(len(excerpt), max(0, limit - len(output) - len(head) - len(prefix)))
        stats.update(blocks=1, labels=int(bool(label) and arm in ("C", "D")),
                     displaced=before - after, lost=int(before > 0 and after == 0))
        base += head + excerpt
        output += head + prefix + excerpt + suffix
        used += len(title) + len(excerpt) + 2
    if base != original(docs, fields, synonyms):
        raise ValueError("production excerpt algorithm changed")
    identity = [(d.get("path"), d.get("block_id"), d.get("source_location"), d.get("content")) for d in ranked]
    log.append(dict(stats, key=digest([item, fields, identity, base]), truncated=int(len(output) > limit)))
    return output


def ledger(report, round_no, digest, sources):
    headers = {
        origin: {(doc.get("path"), "".join("".join(doc["source_headers"]).split()))
                 for doc in blocks.values() if doc.get("source_headers")}
        for origin, blocks in sources.items()
    }
    rows, items = {}, {}
    for item in report["check_results"]:
        name = item["item_name"]
        origin = item.get("inherited_from_run_no") or round_no
        items[digest(name)] = [item["score"], item["pass"]]
        for field, entry in item["fields"].items():
            quote = entry.get("evidence") or ""
            block = entry.get("source_block_id")
            source = entry.get("source")
            doc = sources[origin].get((source, block))
            match = bool(quote and doc and quote in doc["content"]
                         and doc.get("source_location") == entry.get("source_location"))
            header = bool(quote and (source, "".join(quote.split())) in headers[origin])
            rows[digest([name, field])] = dict(
                found=entry.get("found") is True, origin=origin, quote=digest(quote),
                source=digest([source, block, entry.get("source_location")]), value=digest(entry.get("value")),
                located=match, header_only=header,
                title_fragment=quote.startswith("--- ") or "[block_id=" in quote)
    return {"fields": rows, "items": items}


def metrics(calls, prompts):
    times = sorted(call[2] for call in calls)
    if not times or not prompts:
        raise ValueError("missing calibration data")
    return dict(calls=len(times), input=sum(c[0] for c in calls), output=sum(c[1] for c in calls),
                fixture_p95_ms=round(times[math.ceil(.95 * len(times)) - 1] / 1e6, 3),
                **{k: sum(p[k] for p in prompts) for k in ("blocks", "labels", "truncated", "displaced", "lost")})


def evaluate(first, recheck, domain, targets, tokenizer):
    from pipeline import ai_decision, ai_extractor, material_index, orchestrator
    from services.recheck_service import merge_recheck_report

    key = secrets.token_bytes(32)

    def digest(value):
        raw = json.dumps(value, ensure_ascii=False, sort_keys=True, default=str).encode()
        return hmac.new(key, raw, hashlib.sha256).hexdigest()[:32]

    current = local()
    extract = ai_extractor._extract_fields_once

    def tagged(check_item, docs, synonyms):
        current.item = check_item.get("name")
        return extract(check_item, docs, synonyms)

    original = ai_extractor._build_evidence_text
    parse = material_index.parse_material_directory
    reports, result, sources = {}, {}, {}

    def model(*, messages, **kwargs):
        prompt = messages[-1]["content"]
        start = perf_counter_ns()
        if "【待提取字段】" in prompt and "【材料内容】" in prompt:
            answer = fixture.extract(prompt)
        elif "【结构化输入】" in prompt and "【材料证据】" in prompt:
            answer = fixture.scoring(prompt)
        else:
            errors.append("unrecognized")
            raise ValueError("unexpected fixture input")
        if not answer:
            errors.append("empty")
        raw = json.dumps(answer, ensure_ascii=False)
        elapsed = perf_counter_ns() - start
        calls.append((sum(len(tokenizer(m["content"])) for m in messages), len(tokenizer(raw)), elapsed))
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=raw))])

    def cached_parse(root, paths=None):
        names = None if paths is None else tuple(sorted(Path(p).relative_to(root).as_posix() for p in paths))
        if names not in cache:
            if arm != "A":
                raise ValueError("unpaired parse")
            cache[names] = parse(root, paths)
            for doc in cache[names][1]:
                if doc.get("parse_error"):
                    raise ValueError("invalid calibration file")
                sources[round_no][doc["path"], doc["block_id"]] = doc
        return deepcopy(cache[names])

    def build(docs, required_fields, synonyms):
        try:
            return render(arm, docs, required_fields, synonyms, original, prompts, digest, current.item)
        except Exception:
            errors.append("render")
            raise

    with (patch.object(ai_extractor, "_extract_fields_once", tagged),
          patch.object(ai_extractor, "_build_evidence_text", build),
          patch.object(ai_extractor, "create_chat_completion", model),
          patch.object(ai_decision, "create_chat_completion", model),
          patch.object(material_index, "parse_material_directory", cached_parse)):
        for round_no, archive in enumerate((first, recheck), 1):
            cache, sources[round_no] = {}, {}
            data = archive.read_bytes()
            for arm in "ABCD":
                calls, prompts, errors = [], [], []
                with patch.object(ai_decision, "_fallback_decision", wraps=ai_decision._fallback_decision) as fallback:
                    report = orchestrator.run(data, requested_domain=domain,
                                              target_item_names=targets if round_no == 2 else None)
                if errors or fallback.call_count or len(calls) != len(prompts) + len(report["check_results"]):
                    raise ValueError("replay degraded or unpaired model response")
                names = [item["item_name"] for item in report["check_results"]]
                if not names or len(names) != len(set(names)) or (round_no == 2 and set(names) != set(targets)):
                    raise ValueError("incomplete item coverage")
                raw = ledger(report, round_no, digest, sources)
                if round_no == 1:
                    reports[arm] = report
                else:
                    report = merge_recheck_report(reports[arm], report, targets, previous_run_no=1)
                result.setdefault(arm, []).append(dict(
                    raw=raw, merged=ledger(report, round_no, digest, sources),
                    candidates=sorted(p["key"] for p in prompts), stats=metrics(calls, prompts)))
    return result


def comparison(before, after):
    a, b = Counter(before["candidates"]), Counter(after["candidates"])
    result = dict(paired=(a & b).total(), only_before=(a - b).total(), only_after=(b - a).total())
    for view in ("raw", "merged"):
        fields, items = before[view]["fields"], before[view]["items"]
        next_fields, next_items = after[view]["fields"], after[view]["items"]
        if fields.keys() != next_fields.keys() or items.keys() != next_items.keys():
            raise ValueError("coverage changed")
        result[view] = {
            "fields": len(fields),
            "hits": sum(v["found"] for v in next_fields.values()),
            "located": sum(v["located"] for v in next_fields.values() if v["found"]),
            "header_flags": sum(v["header_only"] for v in next_fields.values() if v["found"]),
            "title_flags": sum(v["title_fragment"] for v in next_fields.values() if v["found"]),
            "changed": sum(fields[k] != v for k, v in next_fields.items()),
            "changed_hits": sum(fields[k]["found"] != v["found"] for k, v in next_fields.items()),
            "changed_scores": sum(items[k][0] != v[0] for k, v in next_items.items()),
            "changed_pass": sum(items[k][1] != v[1] for k, v in next_items.items()),
        }
    return result


def sample_profile(path):
    """Probe a long or sparse file with the same excerpt budget. No scoring."""
    from pipeline import ai_extractor, doc_parser

    blocks = doc_parser.parse_file_bundle(str(path), path.name)["blocks"]
    if not blocks or any(b.get("parse_error") for b in blocks):
        raise ValueError("unreadable sample")
    docs = [b for b in blocks if b["content"].strip() and not b.get("source_navigation")]
    stats = {}
    for arm in "ABCD":
        log = []
        render(arm, docs, ["交维"], {}, ai_extractor._build_evidence_text, log, lambda _: None)
        stats[arm] = log[0]
    return dict(kinds=dict(Counter(b.get("source_type") or "other" for b in blocks)),
                navigation=sum(bool(b.get("source_navigation")) for b in blocks),
                headers=sum(bool(b.get("source_headers")) for b in blocks),
                merged=sum(bool(b["source_location"].get("merge_ranges")) for b in blocks), stats=stats)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sample", type=Path, action="append", default=[], help="extra local file, repeatable")
    parser.add_argument("first", type=Path)
    parser.add_argument("recheck", type=Path)
    parser.add_argument("domain")
    parser.add_argument("targets", type=Path, help="JSON array of rechecked item names")
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    service = urlsplit(os.environ.get("DOCUMENT_SERVICE_URL", ""))
    if (service.scheme != "http" or service.hostname != "127.0.0.1" or not service.port
            or service.netloc != f"127.0.0.1:{service.port}" or not os.environ.get("DOCUMENT_SERVICE_TOKEN")):
        parser.error("use a dedicated loopback document service")
    targets = json.loads(args.targets.read_text(encoding="utf-8"))
    if not isinstance(targets, list) or not targets or not all(isinstance(x, str) and x for x in targets):
        parser.error("explicit recheck targets required")
    import tiktoken
    tokenizer = tiktoken.get_encoding("cl100k_base").encode_ordinary
    logging.disable(logging.CRITICAL)
    with TemporaryDirectory() as temp:
        os.environ.update(PLATFORM_ENV_FILE=str(Path(temp) / "unused.env"),
                          DATABASE_URL="postgresql+psycopg://offline@127.0.0.1:1/offline",
                          AI_API_KEY="offline", AI_BASE_URL="http://127.0.0.1:1/v1", AI_MODEL="offline",
                          MATERIAL_CLASSIFICATION_ENABLED="false", AI_TIMEOUT="75", AI_TOTAL_TIMEOUT="90",
                          AI_MAX_RETRIES="1", REVIEW_ITEM_CONCURRENCY="3", NOTIFICATION_ENABLED="false",
                          UPLOAD_DIR=temp, LOG_DIR=temp, OUTPUT_DIR=temp, REVIEW_WORKSPACE_PARENT=temp)
        data = evaluate(args.first, args.recheck, args.domain, targets, tokenizer)
        data["comparison"] = {
            pair: [comparison(a, b) for a, b in zip(data[pair[0]], data[pair[1]], strict=True)]
            for pair in ("AA", "AB", "AC", "AD", "BD", "CD")
        }
        data["samples"] = [sample_profile(path) for path in args.sample]
        with args.output.open("x", encoding="utf-8") as out:
            json.dump(data, out)


if __name__ == "__main__":
    main()
