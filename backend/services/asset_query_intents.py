"""Explicit global lookup hints, preserving follow-up and hard-scope boundaries."""
import re


def explicit_lookups(question, vendors=()):
    calls = []
    for position, name in enumerate(vendors):
        if not re.search(r"厂商|制造商|供应商|维保", question):
            break
        calls.append({"id": "explicit_vendor_" + str(position), "tool": "search", "target": "all", "vendor": name})
    global_systems = re.search(r"(?:哪些|哪几个|所有|全部)系统", question) and not re.search(r"(?:这些|上述|上面|以上|其中|它们|他们|这几个)系统|这些系统中|其中哪些", question)
    if global_systems and re.search(r"交维|纳管|审核", question) and re.search(r"通过|进度|情况|状态", question):
        failed = bool(re.search(r"没(?:有)?通过|未通过|不通过|未达标", question))
        positive = re.sub(r"没(?:有)?通过|未通过|不通过", "", question)
        passed = bool(re.search(r"通过", positive))
        statuses = (["failed"] if failed else []) + (["passed"] if passed else []) or ["all"]
        calls.extend({"id": "explicit_" + status, "tool": "progress", "target": "all", "status": status} for status in statuses)
    return calls
