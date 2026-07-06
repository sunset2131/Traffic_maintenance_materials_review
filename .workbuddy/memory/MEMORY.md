# 项目长期记忆 — 交维材料 AI 审核系统

## 项目概述
交维材料 AI 审核系统（MVP 第一阶段）。上传交维材料 ZIP → 自动解压 → BM/S 域识别 → 六种格式文档解析 → 双阶段 AI 审核（信息提取 + 审核决策）→ 输出审核报告（PASS/FAIL + reason + suggestions + 材料覆盖）。
- 不含：数据库、用户/权限系统、历史记录、审批流程、OCR。

## 技术栈
- 后端：Python FastAPI（入口 backend/main.py，端口 8000）
- 前端：Vue3 + Element Plus + Vite（入口 frontend/src/App.vue）
- 文档解析：python-docx（.docx）/ openpyxl（.xlsx）/ xlrd（.xls）/ pdfplumber（.pdf）/ chardet（编码检测）；**.doc 用纯标准库启发式**（UTF-16LE 解码 + CJK 段提取 + Word 域代码过滤，零机器依赖；python-doc 是 CPython 文档工具，是错误依赖，需从 requirements.txt 移除）
- AI：OpenAI 兼容接口（config.py 用环境变量 AI_API_KEY/AI_BASE_URL/AI_MODEL，默认 gpt-5）
- 存储：内存 + JSON（rules.json 驱动审核规则）

## 运行环境（关键）
- **运行时必须用系统 Python 3.11.9**：`C:\Users\sunset\AppData\Local\Programs\Python\Python311\python.exe`。已装齐 chardet/fastapi/openai/openpyxl/pdfplumber/python-docx/pywin32/uvicorn/xlrd。用户已在此环境跑通 Step1-3 测试。
- 托管 Python 3.13.12 **无任何依赖**，不能跑本项目。项目内无 venv。
- **.doc 解析方案（已验证，用户要求"靠代码不靠机器"）**：纯 Python 标准库启发式——`.doc` 正文以 UTF-16LE 存储，全文件 `bytes.decode('utf-16-le', errors='ignore')` 后用正则 `[\u4e00-\u9fff\u3000-\u303f\uff00-\uffef\u0020-\u007e\r\n]+` 提取连续段，再过滤 Word 域代码行(TOC/HYPERLINK/PAGEREF/REF/MERGEFIELD 等)与书签(`_Toc\d+`)。零第三方包、零机器软件依赖、跨平台。实测真实 .doc 提取 2909 行有效文本，正文/表格/章节完整、中文无乱码；文件尾部有少量 OLE 元数据残留垃圾，可接受。
- 备选方案（均未采用为主方案，违背"不靠机器"）：① win32com Word COM（本机 Word 16.0 可用，质量最高，但强机器依赖+慢+COM 线程需 CoInitialize）；② antiword 子进程（本机 `/mingw64/bin/antiword` 有，`-m UTF-8.txt` 中文正常，但属外部二进制依赖）；③ olefile+piece table 真解析（纯 Python 但实现量过大，无成熟开源实现）。
- olefile/mammoth/textract 均未安装。

## doc_parser 接口契约（backend/pipeline/doc_parser.py）
- `parse_file(file_path) -> {"file_name","path","content"} | None`；解析失败返回 None。
- `parse_directory(dir_path) -> list[dict]`；递归 os.walk，收集非 None 结果，按路径排序。
- 输出 `path` = 相对 dir_path 的相对路径；`content` 必须经 text_utils.clean_text() 清洗。
- 支持扩展名：.docx/.doc/.xlsx/.xls/.pdf/.txt（大小写不敏感）；其余跳过。
- 调用方：orchestrator `parse_directory(check_dir["path"])`，check_dir["path"] 是检查项绝对路径（如 .../1.统一服务台）。
- 验收注意：doc_parser 实现后，/api/test/pipeline 的 module_status 仍会显示 stub（因 ai_extractor/rule_prescreener/ai_decision 仍是 stub，orchestrator 捕获 NotImplementedError 后 reason 含"尚未实现"）。Day2-3 真实验证需用独立解析测试脚本或给 test_pipeline 加专门的 parse 步骤。

## 核心设计：双阶段 AI
1. 第一阶段 AI（ai_extractor.extract_fields）：从材料提取结构化字段 {"字段":{found,value}}，不判断。
2. 规则预判（rule_prescreener.prescreen）：比对 rules.json 必需字段，识别缺失项。
3. 第二阶段 AI（ai_decision.make_decision）：同义词识别、语义判断、PASS/FAIL + reason + missing_fields + suggestions。
- 稳健性：单检查项文本 8000 字上限（text_utils.truncate_text）；AI JSON 解析正则+重试 3 次；超时 60s。

## rules.json 结构
- global_synonyms：35+ 同义词组（如 系统开发厂家→软件开发单位/研发厂商/建设厂商）。
- check_items：10 项。BM 域 10 项全覆盖；S 域 6 项（监控/故障处理/业务连续性/工程管理/资产配置/后台账号）。
- 每项含 name、domains、required_fields、extract_prompt。

## 域识别逻辑（domain_detector）
- BM 特征目录：统一服务台、巡检服务、安全加固服务、资源容量管理（命中任一即 BM 域）。
- 默认 S 域。目录名标准化：正则剥离 "1."/"01-" 等编号前缀。
- 支持包装目录模式（单一顶层目录如 统一运维纳管文档_BM域_V2.0）。

## API 接口（main.py）
- POST /api/review：正式审核接口，返回报告。
- POST /api/test/raw：直跑 orchestrator.run()，快速验证。
- POST /api/test/pipeline：分步测试（1_extract/2_domain/3_rules/4_pipeline），随开发进度自动扩展。

## 实现进度
已完成：
- backend 脚手架：main.py / config.py / requirements.txt
- Step1 archive_handler（ZIP 解压+临时文件过滤+GBK 编码修复）✅
- Step2 domain_detector（标准化+域识别+包装目录）✅
- Step3 orchestrator.load_rules / match_check_items ✅
- utils/text_utils（clean_text / truncate_text）✅
- 前端脚手架：App.vue / main.js / api/index.js（axios uploadZip）/ package.json
- doc_parser 骨架 ✅（Step0-1，2026-07-06）：requirements 删 python-doc；doc_parser.py 已有 SUPPORTED_EXTS/_PARSERS 分发表/六个 _parse_xxx 桩/parse_file 分发框架（含 clean_text）。导入用绝对 `from utils.text_utils import clean_text`（pipeline 是顶层包，.. 越界）。
- doc_parser Step2 _parse_txt ✅（2026-07-06）：rb 读→chardet.detect→回退链[chardet结果,utf-8,gbk]去重→decode(errors="replace")，LookupError 跳下一候选，末尾 utf-8 兜底；返回原文，clean 交 parse_file。6 样本验证通过（utf8/gbk/utf8bom/ascii/empty/mixed），中文无 U+FFFD。注意 chardet 常把 GBK 报成 GB2312（子集，常见字无损）。
- doc_parser Step3 _parse_docx ✅（2026-07-06）：`from docx import Document`（函数内导入）→ paragraphs 取 p.text.strip() 过滤空行 → tables 每行单元格 \t 拼、行间 \n、表前空行（首表与正文间/表间）→ join 返回原文，clean 交 parse_file。BM 域 9 个 docx 全验证通过（8 含表格/1 纯正文），U+FFFD=0 无乱码。
- doc_parser Step4 _parse_xlsx ✅（2026-07-06）：`from openpyxl import load_workbook`（函数内导入）→ load_workbook(read_only=True, data_only=True) → 逐 sheet（idx>0 插 `=== sheet.title ===` 分隔）→ iter_rows(values_only=True) 每行 str(cell) if not None else "" → \t 拼行 → join 返回原文，clean 交 parse_file。**踩坑**：read_only Workbook 不支持 with 语句，改 try/finally+wb.close()。BM 域 5 个 xlsx 全验证通过（4 单sheet/1 6-sheet），U+FFFD=0 无乱码。
- doc_parser Step5 _parse_xls ✅（2026-07-06）：`import xlrd`（函数内导入）→ open_workbook(path) → 遍历 book.sheets()（idx>0 插 `=== sheet.name ===`）→ range(sheet.nrows) 逐行 row_values(i) → str(cell) if not None else "" → \t 拼行 → join 返回原文。不用 formatting_info（2.0 已移除）。注意 xlrd sheet 用 .name（非 .title）。BM 域 2 个 xls 全验证通过，U+FFFD=0。观察点：xlrd 数字读成 float（1→"1.0"）是标准行为非 bug，MVP 不优化。
- doc_parser Step6 _parse_pdf ✅（2026-07-06）：`import pdfplumber`（函数内导入）→ `with pdfplumber.open(path) as pdf`（支持 with）→ 遍历 pdf.pages 逐页 `page.extract_text() or ""`（None 兜底""）→ `"\n\n".join(parts)` 页间双换行。实际材料无 pdf，自造最小合法 PDF（单页+两页，纯字节流+正确 xref）验证：单页提取完整、两页页间分隔符正好 `\n\n`、parse_file 异常兜底返回 None。pdfplumber 0.11.10。
- doc_parser Step7 _parse_doc ✅（2026-07-06）：纯标准库启发式，零依赖跨平台。顶部加 import re。流程：rb 读→`raw.decode('utf-16-le',errors='ignore')`→SEGMENT_RE `[\u4e00-\u9fff\u3000-\u303f\uff00-\uffef\u0020-\u007e\r\n]+` findall 提取连续段（丢弃 len≤1）→逐行去书签 `_Toc\d+`+过滤域代码行 FIELD_RE（行首关键字+`\s|$`）+开关行 SWITCH_RE（`^\\[a-zA-Z*#]`）→join→`len<20` 返回 None+warning（clean_text(None)→""→parse_file 返回 None，已验证）。**踩坑**：初版 FIELD_RE 用 `(...)\s` 漏过单独成行的关键字残片，改 `(...)(\s|$)` 修复。BM+S域+OpenAPI 共 10 个 .doc 全验证通过（U+FFFD=0/域代码残留0/书签残留0）。**已知局限**：OLE 元数据 UTF-16LE 解码产生"伪汉字"噪声（橢橢/閦誦楻等），纯标准库无法去除，用户已确认可接受。
- doc_parser Step8 parse_directory ✅（2026-07-06）：os.path.isdir 防御→os.walk 递归→startswith('~$') 双保险过滤 Office 临时文件→逐个 parse_file（None 跳过）→path 相对化 relpath+正斜杠→sort(key=path) 升序保证稳定。parse_file 未动（path 先存绝对路径由 parse_directory 改写，单一职责）。冒烟：BM/1.统一服务台 2文件、S/1.监控服务 1文件，契约校验全绿（正斜杠/无~$泄漏/排序/keys 严格）。~$ 真实过滤验证：S域5.资产配置管理有 ~$8.1磐基化系统交接清单-2024.xlsx，原始3→解析后1，泄漏0。
- doc_parser Step9 独立验证脚本 ✅（2026-07-06）：一次性脚本写系统 temp，对 BM 域指定检查项调 parse_directory 覆盖六格式（1.统一服务台 xls/xlsx、2.监控服务 docx、7.工程管理 doc、9.资源容量管理 doc、6.安全加固服务 txt）。结果：7 文件、U+FFFD=0、空 content=0、PASS。真实样本覆盖 .doc/.docx/.xls/.xlsx；.txt 真实为空占位→None 符合契约（_parse_txt Step2 自造样本已验证）；.pdf 实际材料无（Step6 自造已验证）。**发现瑕疵**：9.1.doc head 泄漏域代码行 `DOCPROPERTY 客户名称 \* MERGEFORMAT`（FIELD_RE 关键字遗漏 DOCPROPERTY，Step7 残留检查未覆盖），对 AI 审核影响极小，待用户决定是否补。

doc_parser 待实现（按 Day2-3 计划，下一步从 Step 10 开始）：
- Step10 接入管道 + 给 test_pipeline 加 4_parse 专步 + 验证

其余待实现（均 raise NotImplementedError）：
- ai_extractor（第一阶段信息提取）
- rule_prescreener（规则预判）
- ai_decision（第二阶段审核决策）
- report_builder（build_report + analyze_coverage 20项材料覆盖）
- 前端 4 组件：UploadZone / ReviewResult / CheckItemCard / CoverageTable（均为占位 stub）

## 测试材料
- 材料/统一运维纳管文档_BM域_V2.0（10 目录，含 .xls/.xlsx/.docx/.doc/.txt）
- 材料/统一运维纳管文档_S域_V2.0（6 目录，含一个 ~$ Office 临时文件用于测试过滤）
- test_BM.zip / test_S.zip（根目录）
- uploads/ 有历史上传记录；outputs/ 空

## 开发计划（计划书-2.md）
6-8 天单人。当前约 Day1-2 末（Step1-3 完成，Step4+ 待做）。
验收：BM/S 各跑通完整审核闭环；同义表达正确识别；全程无人参与。
