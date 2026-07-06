# Day 3-4 实施步骤：第一阶段 AI 信息提取 + 规则预判

> 本文档供"新对话"按步执行。当前项目已完成至 Day 2-3（文档解析器），本阶段只动两个文件：
> **`backend/pipeline/ai_extractor.py`** 与 **`backend/pipeline/rule_prescreener.py`**。
> 其余文件（orchestrator / main / rules.json / doc_parser / config 等）**一律不改**。

---

## 0. 目标与产出

- 实现 `ai_extractor.extract_fields(check_item, docs) -> dict`：调 LLM 从材料文本提取结构化字段，只提取不判断。
- 实现 `rule_prescreener.prescreen(check_item, extracted) -> dict`：比对 `required_fields`，输出 missing/found/extra 三类字段（精确键名匹配，不做同义词——同义词留给第二阶段 AI）。
- 实现后，`/api/test/pipeline` 的 `5_pipeline.module_status` 应从全部 `stub` 变为：检查项 reason 里"尚未实现"的字样从 `extract_fields` 推进到 `make_decision`（第二阶段仍 stub，属正常）。

---

## 1. 前置准备（环境与配置）

1. **Python 运行时**：必须用系统 Python 3.11.9
   `C:\Users\sunset\AppData\Local\Programs\Python\Python311\python.exe`
   （托管 3.13.12 无依赖，不可用；项目无 venv。）
2. **依赖确认**：`openai` 已在该 Python 装好（`pip show openai` 验证）。其余 chardet/fastapi/uvicorn/python-docx/openpyxl/pdfplumber/xlrd 均已就位。
3. **AI 凭证**：必须配置以下环境变量（或建 `backend/.env` 后用 `python-dotenv` 加载，但项目目前未集成 dotenv，**推荐直接在启动前 set 环境变量**）：
   - `AI_API_KEY` — 真实 key（默认占位值 `sk-your-api-key-here` 会导致调用失败）
   - `AI_BASE_URL` — OpenAI 兼容接口地址（默认 `https://api.openai.com/v1`）
   - `AI_MODEL` — 模型名（默认 `gpt-5`，按实际接口调整）
   - `AI_TIMEOUT`、`AI_MAX_RETRIES` 可不设，走默认 60s / 3 次。
4. **测试材料**：项目根有 `test_BM.zip` / `test_S.zip`，分别覆盖 BM 域 10 项、S 域 6 项检查项。

---

## 2. 先读这些文件建立上下文（新对话必读，勿跳过）

| 文件 | 要看什么 |
|------|---------|
| `backend/pipeline/ai_extractor.py` | 现有 stub；**`_parse_ai_json` 已写好**（正则提取 `{...}` + `json.loads`，失败返回 `{}`），直接复用，不要重写 |
| `backend/pipeline/rule_prescreener.py` | 现有 stub；输出结构 `missing_fields/found_fields/extra_fields` |
| `backend/pipeline/orchestrator.py` | 第 95-131 行：`4b extract_fields → 4c prescreen → 4d make_decision`，整段被 `try/except NotImplementedError` 包裹；`evidence` 拼法见 113-115 行 |
| `backend/rules.json` | `check_items` 每项含 `name/domains/required_fields/extract_prompt`；`global_synonyms` 35+ 组（本阶段不用，第二阶段用） |
| `backend/config.py` | `AI_API_KEY/AI_BASE_URL/AI_MODEL/AI_TIMEOUT/AI_MAX_RETRIES/MAX_TEXT_LENGTH(=8000)` |
| `backend/utils/text_utils.py` | `truncate_text(text, max_length) -> (truncated, was_truncated)`，截断时自动加 `[文本过长...]` 标记 |
| `backend/pipeline/doc_parser.py` 头部 | `docs` 元素结构 `{"file_name","path","content"}`，`content` 已过 `clean_text` |

**运行环境关键约束**（项目长期记忆已记录，新对话会自动加载）：
- .doc 解析依赖 `antiword`，本机在 `C:\Users\sunset\.workbuddy\vendor\PortableGit\mingw64\bin\antiword.exe` 且在 PATH。若验证时 .doc 解析返 None，检查 antiword 是否可用（`antiword -m UTF-8.txt <file>`）。本阶段不涉及改 doc_parser，仅供排错。

---

## 3. 实现 `ai_extractor.extract_fields`

**只改 `backend/pipeline/ai_extractor.py`。** 当前顶部已有 `from config import AI_API_KEY, AI_BASE_URL, AI_MODEL, AI_TIMEOUT, AI_MAX_RETRIES`，保留。

### 3.1 补充导入与 logger

在文件顶部补：
```python
import logging
from openai import OpenAI
from config import MAX_TEXT_LENGTH
from utils.text_utils import truncate_text

logger = logging.getLogger(__name__)
```
> 注意：`from utils.text_utils import ...` 用绝对导入（与 doc_parser 一致，pipeline 是顶层包，不要用 `..`）。

### 3.2 模块级 OpenAI 客户端（懒加载单例）

避免每次调用新建连接：
```python
_client = None

def _get_client() -> OpenAI:
    global _client
    if _client is None:
        _client = OpenAI(
            api_key=AI_API_KEY,
            base_url=AI_BASE_URL,
            timeout=AI_TIMEOUT,
        )
    return _client
```
> OpenAI 客户端构造时不校验 key，只在调用时校验，故懒加载即可。

### 3.3 实现 `extract_fields` 主函数

替换原 `raise NotImplementedError` 那两行。参考实现：
```python
def extract_fields(check_item: dict, docs: list[dict]) -> dict:
    required_fields = check_item.get("required_fields", [])

    # 空 docs 降级：全 not found，不抛异常（让 prescreen 判全 missing）
    if not docs:
        return {f: {"found": False, "value": None} for f in required_fields}

    # 拼接全部文档（与 orchestrator 4d 的 evidence 拼法保持一致）
    joined = "\n\n".join(f"--- {d['file_name']} ---\n{d['content']}" for d in docs)
    text, was_truncated = truncate_text(joined, MAX_TEXT_LENGTH)

    prompt = check_item.get("extract_prompt", "")
    system_msg = "你是交维材料信息提取助手。严格使用提示词中列出的字段名作为 JSON 的键，只返回 JSON，不要解释。"
    user_msg = prompt + "\n\n材料内容：\n" + text

    client = _get_client()
    last_raw = ""
    for attempt in range(AI_MAX_RETRIES):
        try:
            kwargs = {
                "model": AI_MODEL,
                "messages": [
                    {"role": "system", "content": system_msg},
                    {"role": "user", "content": user_msg},
                ],
                "temperature": 0,
            }
            # response_format 部分兼容接口不支持，先尝试带，失败则降级（见 3.5 易错点）
            try:
                resp = client.chat.completions.create(
                    response_format={"type": "json_object"}, **kwargs
                )
            except Exception:
                resp = client.chat.completions.create(**kwargs)
            last_raw = resp.choices[0].message.content or ""
        except Exception as e:
            logger.warning(f"AI 调用失败 (attempt {attempt+1}/{AI_MAX_RETRIES}): {e}")
            last_raw = ""

        parsed = _parse_ai_json(last_raw)
        if parsed:
            return _normalize_extracted(parsed, required_fields)

    # 重试耗尽降级：全 not found（不抛异常，保证管道继续）
    logger.error(f"extract_fields 重试耗尽，降级全 not found: {check_item.get('name')}")
    return {f: {"found": False, "value": None} for f in required_fields}
```

### 3.4 实现结果规范化（新增辅助函数 `_normalize_extracted`）

AI 返回的 JSON 结构可能不稳定（有时 `{found,value}`，有时直接给值），必须规范化，确保：
- 每个 `required_field` 都有条目；
- 值结构统一为 `{"found": bool, "value": str|None}`；
- 额外发现的字段保留（供 prescreen 的 `extra_fields` 识别）。

```python
def _normalize_extracted(parsed: dict, required_fields: list[str]) -> dict:
    result = {}
    for f in required_fields:
        entry = parsed.get(f)
        if isinstance(entry, dict) and "found" in entry:
            result[f] = {"found": bool(entry.get("found")), "value": entry.get("value")}
        elif isinstance(entry, dict):
            v = entry.get("value")
            result[f] = {"found": v is not None, "value": v}
        elif entry is not None:
            result[f] = {"found": True, "value": str(entry)}
        else:
            result[f] = {"found": False, "value": None}
    # 保留 AI 额外发现的字段
    for k, v in parsed.items():
        if k not in result:
            if isinstance(v, dict) and "found" in v:
                result[k] = {"found": bool(v.get("found")), "value": v.get("value")}
            elif v is not None:
                result[k] = {"found": True, "value": str(v)}
            else:
                result[k] = {"found": False, "value": None}
    return result
```

### 3.5 易错点（必读）

1. **`response_format={"type":"json_object"}` 兼容性**：OpenAI 官方接口与多数兼容接口支持；若你的 `AI_BASE_URL` 指向的接口报 400/422「unsupported parameter」，去掉该参数，依赖已有的 `_parse_ai_json` 正则兜底（它能从带 ```` ```json ```` 包裹的文本里提取 JSON）。上面的参考实现已用 try/except 自动降级。
2. **字段名对齐是本阶段最大坑**：AI 可能返回同义词名（如返回"运维联系人"而 `required_fields` 里是"联系人"）。本阶段提示词已强调"严格使用提示词中列出的字段名"，但仍可能不准。**不要在本阶段做同义词归并**——那是第二阶段 `make_decision` 的职责。本阶段字段名不一致就归为 missing，属预期行为，第二阶段会用 `global_synonyms` 修正。
3. **不要抛 `NotImplementedError`**：一旦抛出，`orchestrator` 会走占位分支，本阶段的实现就白做了。所有异常路径都要降级返回结构化结果。
4. **不要抛其他未捕获异常**：`orchestrator` 的 try 只兜 `NotImplementedError`，其他异常会让整个 `run()` 崩。AI 调用的网络异常必须 try 住。
5. **`temperature=0`**：降低随机性，提高字段提取稳定性。绝大多数接口支持。
6. **docs 文本可能很长**：必须 `truncate_text` 到 `MAX_TEXT_LENGTH`(8000)，否则单次调用 token 超限或费用爆炸。截断标记会自动加在末尾，AI 能看到。

---

## 4. 实现 `rule_prescreener.prescreen`

**只改 `backend/pipeline/rule_prescreener.py`。** 当前只有 stub。

### 4.1 逻辑

- 遍历 `check_item["required_fields"]`，在 `extracted` 里**精确键名查找**：
  - 键存在且 `entry["found"] is True` → `found_fields`
  - 键不存在、或 `found` 为 False、或结构异常 → `missing_fields`
- `extra_fields` = `extracted` 里有但不在 `required_fields` 里的键。
- **不做同义词匹配**（stub docstring 明确声明；同义词归第二阶段）。

### 4.2 参考实现

替换原 `raise NotImplementedError`：
```python
def prescreen(check_item: dict, extracted: dict) -> dict:
    required_fields = check_item.get("required_fields", [])

    found_fields = []
    missing_fields = []
    for f in required_fields:
        entry = extracted.get(f)
        if isinstance(entry, dict) and entry.get("found") is True:
            found_fields.append(f)
        else:
            missing_fields.append(f)

    extra_fields = [k for k in extracted.keys() if k not in required_fields]

    return {
        "missing_fields": missing_fields,
        "found_fields": found_fields,
        "extra_fields": extra_fields,
    }
```

### 4.3 边界

- `extracted` 为空 dict（extract_fields 降级返回全 not found 时）→ `missing_fields` = 全部 required，`found_fields` = []，`extra_fields` = []。正确。
- `required_fields` 为空 → 三列表均空。正确。
- `extracted` 里某字段结构不是 dict（理论上 normalize 后不会发生）→ 走 else 分支判 missing。安全。

---

## 5. 验证

### 5.1 单元脚本（不启服务，最快）

**脚本放系统 temp 目录，勿进项目**（避免污染）。新建如 `C:\Users\sunset\AppData\Local\Temp\test_extract.py`：
```python
import sys, json
sys.path.insert(0, r"D:\All\xinju\AI-1\backend")

from pipeline.archive_handler import extract_and_filter
from pipeline.domain_detector import detect_domain
from pipeline.orchestrator import load_rules, match_check_items
from pipeline.doc_parser import parse_directory
from pipeline.ai_extractor import extract_fields
from pipeline.rule_prescreener import prescreen

zip_bytes = open(r"D:\All\xinju\AI-1\test_BM.zip", "rb").read()
extract_dir = extract_and_filter(zip_bytes)
di = detect_domain(extract_dir)
rules = load_rules()
items = match_check_items(di["domain"], di["check_dirs"], rules)

# 取第一个检查项验证
item = items[0]
print(f"检查项: {item['rule']['name']}, required: {item['rule']['required_fields']}")
docs = parse_directory(item["dir"]["path"])
print(f"文档数: {len(docs)}")

extracted = extract_fields(item["rule"], docs)
print("=== 提取结果 ===")
print(json.dumps(extracted, ensure_ascii=False, indent=2))

pre = prescreen(item["rule"], extracted)
print("=== 预判结果 ===")
print(json.dumps(pre, ensure_ascii=False, indent=2))
```
运行（先 set 环境变量，bash 写法）：
```bash
export AI_API_KEY="你的key"
export AI_BASE_URL="你的接口地址"
export AI_MODEL="你的模型"
"C:\Users\sunset\AppData\Local\Programs\Python\Python311\python.exe" /c/Users/sunset/AppData/Local/Temp/test_extract.py
```
**预期**：
- `extracted` 是 `{"字段名":{"found":true/false,"value":...}, ...}` 结构，字段名与 `required_fields` 基本对齐。
- `prescreen` 的 `missing_fields` + `found_fields` = 全部 `required_fields`，无交集。
- 真实材料里多数字段应 `found=true`（test_BM.zip 是合规样本）。

### 5.2 端到端（`/api/test/pipeline`）

启服务（注意 8000 端口可能被占用，可改 8001）：
```bash
cd D:\All\xinju\AI-1\backend
export AI_API_KEY="..." AI_BASE_URL="..." AI_MODEL="..."
"C:\Users\sunset\AppData\Local\Programs\Python\Python311\python.exe" -m uvicorn main:app --host 0.0.0.0 --port 8001
```
用 `test_BM.zip` 调 `POST /api/test/pipeline`（可用 curl 或前端上传）。

**预期 `5_pipeline.module_status`**：每个检查项的 reason 文本里"尚未实现"指向 `make_decision`（而非 `extract_fields`），说明提取与预判已生效、第二阶段仍 stub。

### 5.3 验收清单

- [ ] `extract_fields` 对 test_BM.zip 的"统一服务台"项能提取出 ≥5 个 `found=true` 字段。
- [ ] `prescreen` 的 `missing_fields` ∪ `found_fields` = `required_fields`，且二者无交集。
- [ ] `prescreen` 的 `extra_fields` 不含任何 `required_fields` 成员。
- [ ] AI 调用失败时（故意填错 key）`extract_fields` 降级返回全 not found，**不抛异常**，管道继续。
- [ ] `/api/test/pipeline` 的 `1_extract/2_domain/3_rules/4_parse` 四步仍全 `ok`，未受影响。
- [ ] 未改动 orchestrator / main / rules.json / doc_parser / config / 前端任何文件。

---

## 6. 完成后

1. **追加项目记忆日志**：在 `D:\All\xinju\AI-1\.workbuddy\memory\2026-07-06.md`（若不存在则创建）追加一行：`ai_extractor.extract_fields + rule_prescreener.prescreen 已实现并验证（Day3-4 完成）`。并更新 `MEMORY.md` 的"实现进度"与"开发计划"段：把"下一步 Day3-4"改为"Day3-4 已完成，下一步 Day4-5 ai_decision + report_builder"。
2. **不要碰**：`ai_decision.py` / `report_builder.py` / 前端 4 组件——那是 Day 4-5 / Day 5-6 的事。
3. **可选技能沉淀**：若 openai 兼容接口调用 + JSON 重试降级这套模式有价值，可用 SkillManage 存成技能（非强制）。

---

## 7. 速查：本阶段改动文件清单

| 文件 | 改动 |
|------|------|
| `backend/pipeline/ai_extractor.py` | 补 import + logger；加 `_get_client`、`_normalize_extracted`；实现 `extract_fields` |
| `backend/pipeline/rule_prescreener.py` | 实现 `prescreen`（无需新 import） |

其余文件零改动。`_parse_ai_json`（ai_extractor 内已存在）原样复用。
