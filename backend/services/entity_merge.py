"""Evidence-preserving recheck merge; historical reports stay immutable."""
from copy import deepcopy

from pipeline.entity_extractor import sanitize_extracted_information, _normalize_url, _normalize_ip, _normalize_hostname

COLLECTIONS = ("hosts", "interfaces", "accounts", "programs")
COLLECTION_FIELDS = {"ips", "hostnames", "ports", "services", "parameters", "permissions"}
METADATA_FIELDS = {"id", "confidence", "association_method", "host_id", "conflicts", "field_provenance", "sources", "evidence", "source_evidence", "extraction_methods"}


def _unique(values: list) -> list:
    result = []
    for value in values:
        if value not in result:
            result.append(deepcopy(value))
    return result


def _values(value) -> list:
    return value if isinstance(value, list) else ([] if value in (None, "", {}) else [value])


def _normalized(value) -> set[str]:
    return {str(item).strip().casefold() for item in _values(value) if item not in (None, "", {})}


def _same(left: dict, right: dict, field: str) -> bool:
    return bool(_normalized(left.get(field)) & _normalized(right.get(field)))


def _compatible(left: dict, right: dict, fields: tuple[str, ...]) -> bool:
    return all(not left.get(field) or not right.get(field) or _same(left, right, field) for field in fields)


def _matches(left: dict, right: dict, category: str) -> bool:
    if category == "hosts":
        left_ids = {_normalize_ip(value) or _normalize_hostname(value) for field in ("ips", "hostnames") for value in _values(left.get(field))}
        right_ids = {_normalize_ip(value) or _normalize_hostname(value) for field in ("ips", "hostnames") for value in _values(right.get(field))}
        return bool((left_ids & right_ids) - {""})
    if category == "interfaces":
        url = _normalize_url(right.get("url"))
        return bool(url and url == _normalize_url(left.get("url")) and _compatible(left, right, ("method",)))
    identity = "username" if category == "accounts" else "name"
    if not _same(left, right, identity):
        return False
    fields = ("system", "host") if category == "accounts" else ("host", "system", "environment", "install_path")
    if not _compatible(left, right, fields):
        return False
    if any(_same(left, right, field) for field in fields):
        return True
    return bool(set(left.get("sources") or []) & set(right.get("sources") or []))


def _provenance(record: dict, field: str, value) -> dict:
    alternatives = (record.get("field_provenance") or {}).get(field) or []
    matching = [entry for entry in alternatives if isinstance(entry, dict) and entry.get("value") == value]
    evidence = [entry for match in matching for entry in match.get("source_evidence", [])]
    sources = [source for match in matching for source in match.get("sources", [])]
    return {"value": deepcopy(value), "sources": _unique(sources or record.get("sources") or []), "source_evidence": _unique(evidence or record.get("source_evidence") or [])}


def _merge_record(target: dict, incoming: dict) -> None:
    previous = deepcopy(target)
    for field in ("sources", "evidence", "source_evidence", "extraction_methods"):
        target[field] = _unique([*_values(target.get(field)), *_values(incoming.get(field))])
    target["conflicts"] = _unique([*target.get("conflicts", []), *incoming.get("conflicts", [])])
    provenance = target.setdefault("field_provenance", {})
    for field, value in incoming.items():
        if field in METADATA_FIELDS or value in (None, "", [], {}):
            continue
        if field == "attributes" and isinstance(value, dict):
            attributes = target.setdefault("attributes", {})
            for attribute, attribute_value in value.items():
                existing = attributes.get(attribute)
                conflict_field = f"attributes.{attribute}"
                provenance[conflict_field] = _unique([*provenance.get(conflict_field, []), *[_provenance(previous, conflict_field, item) for item in _values(existing)], *[_provenance(incoming, conflict_field, item) for item in _values(attribute_value)]])
                if not existing:
                    attributes[attribute] = deepcopy(attribute_value)
                elif existing != attribute_value:
                    alternatives = _unique([*_values(existing), *_values(attribute_value)])
                    attributes[attribute] = alternatives
                    conflict = next((entry for entry in target["conflicts"] if entry.get("field") == conflict_field), None)
                    if conflict is None:
                        conflict = {"field": conflict_field}
                        target["conflicts"].append(conflict)
                    conflict.update({"values": alternatives, "sources": deepcopy(target.get("sources", [])), "alternatives": deepcopy(provenance[conflict_field])})
            continue
        old = previous.get(field)
        alternatives = [*_values(old), *_values(value)]
        provenance[field] = _unique([*provenance.get(field, []), *[_provenance(previous, field, item) for item in _values(old)], *[_provenance(incoming, field, item) for item in _values(value)]])
        if field in COLLECTION_FIELDS:
            target[field] = _unique(alternatives)
        elif not old:
            target[field] = deepcopy(value)
        elif old != value:
            target[field] = _unique(alternatives)
            conflict = next((entry for entry in target["conflicts"] if entry.get("field") == field), None)
            if conflict is None:
                conflict = {"field": field}
                target["conflicts"].append(conflict)
            conflict.update({"values": _unique(alternatives), "sources": deepcopy(target.get("sources", [])), "alternatives": deepcopy(provenance[field])})
    if incoming.get("confidence") and not target.get("confidence"):
        target["confidence"] = incoming["confidence"]


def merge_extracted_information(previous: dict | None, current: dict | None) -> dict:
    history = sanitize_extracted_information(previous or {})
    fresh = sanitize_extracted_information(current or {})
    result = deepcopy(fresh or history)
    result["source_scope"] = "merged"
    result["ai_called"] = bool(history.get("ai_called") or fresh.get("ai_called"))
    result["warnings"] = _unique([*history.get("warnings", []), *fresh.get("warnings", [])])
    status = fresh.get("status") or history.get("status") or "empty"
    if status == "failed" and any(history.get(category) for category in COLLECTIONS):
        status = "partial"
        result["warnings"].append("本轮实体提取失败，已保留历史实体与证据。")
    result["status"] = status
    host_ids = {}
    for category in COLLECTIONS:
        records = deepcopy(history.get(category) or [])
        for incoming in fresh.get(category) or []:
            candidates = [record for record in records if _matches(record, incoming, category)]
            if len(candidates) == 1:
                target = candidates[0]
                if category == "interfaces" and (not target.get("method") or not incoming.get("method")):
                    target["identity_uncertain"] = True
                _merge_record(target, incoming)
                if category == "hosts" and incoming.get("id") and target.get("id"):
                    host_ids[incoming["id"]] = target["id"]
            else:
                record = deepcopy(incoming)
                if record.get("id") and any(item.get("id") == record["id"] for item in records):
                    record["id"] += f"-recheck-{len(records) + 1}"
                records.append(record)
                if len(candidates) > 1:
                    result["warnings"].append(f"{category} 实体关联不确定，已作为独立记录保留。")
        result[category] = records
    for category in ("interfaces", "accounts", "programs"):
        for record in result[category]:
            if record.get("host_id") in host_ids:
                record["host_id"] = host_ids[record["host_id"]]
            if category == "interfaces" and not record.get("method"):
                record["identity_uncertain"] = True
    if result["status"] == "empty" and any(result[category] for category in COLLECTIONS):
        result["status"] = history.get("status") or "complete"
    result["warnings"] = _unique(result["warnings"])
    return sanitize_extracted_information(result)
