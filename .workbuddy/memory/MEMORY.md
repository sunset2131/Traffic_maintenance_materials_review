# 项目长期记忆 — 交维材料 AI 审核系统

## 项目概述
交维材料 AI 审核系统（MVP 第一阶段）。上传交维材料 ZIP → 自动解压 → BM/S 域识别 → 六种格式文档解析 → 双阶段 AI 审核（信息提取 + 审核决策）→ 输出审核报告（PASS/FAIL + reason + suggestions + 材料覆盖）。
- 不含：数据库、用户/权限系统、历史记录、审批流程、OCR。

## 技术栈
- 后端：Python FastAPI（入口 backend/main.py，端口 8000）
- 前端：Vue3 + Element Plus + Vite（入口 frontend/src/App.vue）
- 文档解析：python-docx（.docx）/ openpyxl（.xlsx）/ xlrd（.xls）/ pdfplumber（.pdf）/ chardet（编码检测）；.doc 主路径 antiword（外部二进制），纯标准库启发式作注释备选
- AI：OpenAI 兼容接口（config.py 内置凭证：AI_API_KEY/AI_BASE_URL=https://api.xiaomimimo.com/v1/AI_MODEL=mimo-v2.5/AI_TIMEOUT=60/AI_MAX_RETRIES=3；亦可被环境变量覆盖，默认 gpt-5）
- 存储：内存 + JSON（rules.json 驱动审核规则）

## 运行环境（关键）
- **运行时必须用系统 Python 3.11.9**：`C:\Users\sunset\AppData\Local\Programs\Python\Python311\python.exe`。已装齐 chardet/fastapi/openai/openpyxl/pdfplumber/python-docx/pywin32/uvicorn/xlrd。托管 3.13.12 无依赖不可用，项目无 venv。
- **antiword**：本机在 `C:\Users\sunset\.workbuddy\vendor\PortableGit\mingw64\bin\antiword.exe`，也在 PATH（/mingw64/bin/antiword）。命令 `antiword -m UTF-8.txt <file>`，中文正常。部署机器需装 antiword 且在 PATH，或保证 PortableGit mingw64/bin 在 PATH。`-m UTF-8.txt` 映射文件随 antiword 完整安装。

## .doc 解析方案（决策 2026-07-06）
- **主路径 = antiword**：提取 OLE 文本流，跳过图片/对象二进制流，输出干净 UTF-8（图片标 [pic]，不做 OCR）。实测 4.1.doc 8.4MB：纯代码 758997 字符/可读18% → antiword 19953 字符/可读85%/标点比0.0315。彻底消除大文件伪汉字噪声。
- **备选（注释保留）= 纯标准库启发式**：UTF-16LE 解码 + CJK 段提取 + Word 域代码过滤（FIELD_RE 含 TOC/HYPERLINK/DOCPROPERTY 等 + SWITCH_RE + BOOKMARK_RE）。零依赖跨平台，但大文件噪声爆炸。不作自动回退，antiword 失败返 None；启用方法：取消注释。
- 三方案质量排序：win32com > antiword > 纯代码。win32com 质量最高但强机器依赖（需 Word + CoInitialize），未采用。
- 迁移状态：**已完成 ✅**（2026-07-06 执行）。_parse_doc 已改为 antiword 主路径，原纯标准库启发式 # 注释保留。已知局限：5.1 应急演练报告.doc（OpenAPI 材料）OLE2 缺 1Table 流，antiword 不认返 None（按设计无回退）；该文件仅在 OpenAPI 测试材料中，不影响 BM/S 实际审核。

## doc_parser 接口契约（backend/pipeline/doc_parser.py）
- `parse_file(file_path) -> {"file_name","path","content"} | None`；解析失败返回 None。
- `parse_directory(dir_path) -> list[dict]`；递归 os.walk，收集非 None 结果，按 path 排序。
- 输出 `path` = 相对 dir_path 的相对路径（正斜杠）；`content` 必须经 text_utils.clean_text() 清洗。
- 支持扩展名：.docx/.doc/.xlsx/.xls/.pdf/.txt（大小写不敏感）；~$ 开头 Office 临时文件过滤。
- 调用方：orchestrator `parse_directory(check_dir["path"])`，check_dir["path"] 是检查项绝对路径。
- 导入用绝对 `from utils.text_utils import clean_text`（pipeline 是顶层包，.. 越界）。

## 核心设计：双阶段 AI
1. 第一阶段 AI（ai_extractor.extract_fields）：从材料提取结构化字段 {"字段":{found,value}}，不判断。
2. 规则预判（rule_prescreener.prescreen）：比对 rules.json 必需字段，识别缺失项。
3. 第二阶段 AI（ai_decision.make_decision）：同义词识别、语义判断、PASS/FAIL + reason + missing_fields + suggestions。
- 稳健性：单检查项文本 8000 字上限（text_utils.truncate_text）；AI JSON 解析正则+重试 3 次；超时 60s。

## rules.json 结构（v0.2.1，配置驱动）
- _version 0.2.1。_prompt_mechanism 说明：prompt 由 ai_extractor.py 的 COMMON_PROMPT + build_field_prompt 动态生成，本文件不维护 extract_prompt。
- global_synonyms：37 同义词组。接口字段已补全：方法名/参数/地址 独立条目；接口类型含 Servlet/REST/SOAP 等；URL地址含 地址/示例/URL；请求方法含 同步/异步。
- check_items：10 项。BM 域 10 项全覆盖；S 域 6 项（监控/故障处理/业务连续性/工程管理/资产配置/后台账号）。
- 每项仅含 name、domains、required_fields（extract_prompt 已于 v0.2 全部移除）。

## 域识别逻辑（domain_detector）
- BM 特征目录：统一服务台、巡检服务、安全加固服务、资源容量管理（命中任一即 BM 域）。
- 默认 S 域。目录名标准化：正则剥离 "1."/"01-" 等编号前缀。支持包装目录模式。

## API 接口（main.py）
- POST /api/review：正式审核接口，返回报告。
- POST /api/test/raw：直跑 orchestrator.run()，快速验证。
- POST /api/test/pipeline：分步测试（1_extract/2_domain/3_rules/4_parse/5_pipeline）。4_parse 专步遍历匹配项调 parse_directory 汇总 total_items/total_files_parsed/每项 files。

## 实现进度
已完成：
- backend 脚手架：main.py / config.py / requirements.txt ✅
- Step1 archive_handler（ZIP 解压+临时文件过滤+GBK 编码修复）✅
- Step2 domain_detector（标准化+域识别+包装目录）✅
- Step3 orchestrator.load_rules / match_check_items ✅
- utils/text_utils（clean_text / truncate_text）✅
- 前端脚手架：App.vue / main.js / api/index.js / package.json ✅
- doc_parser 全部 10 步 ✅（2026-07-06，详见当日日志）：
  - _parse_txt（chardet 编码检测+回退链[chardet,utf-8,gbk]）✅
  - _parse_docx（python-docx 正文+表格，\t 拼行 \n 拼行间）✅
  - _parse_xlsx（openpyxl read_only，try/finally+close；不支持 with）✅
  - _parse_xls（xlrd 2.0，sheet.name；数字读成 float 是标准行为非 bug）✅
  - _parse_pdf（pdfplumber，页间 \n\n；实际材料无 pdf，自造样本验证）✅
  - _parse_doc（纯标准库启发式，**待迁移 antiword**）✅
  - parse_directory（os.walk+relpath 正斜杠+~$过滤+sort）✅
  - 4_parse 专步接入 test_pipeline + 端到端验证 ✅（BM 18文件/S 10文件/~$泄漏0）
- 8000 端口冲突：被两个顽固旧进程占用（PID 33028/43912），需管理员权限杀，验证用 8001 绕开。
- ai_extractor 第一阶段 AI 提取（证据驱动 v0.2）✅（2026-07-06，详见当日日志）：_get_client 懒加载单例 + extract_fields（拼文档→truncate 8000→mimo-v2.5 调用→重试3次→失败降级全 not found 不抛异常）。v0.2 升级（提示词优化方案落地）：COMMON_PROMPT 常量（信息识别/内容优先/多位置归并/真实性 4 原则 + 联系人/接口/架构/运维文档/业务连续性 5 项专项识别增强）+ build_field_prompt(required_fields, synonyms) 动态生成字段提示（配置驱动，rules.json 不再维护 extract_prompt）+ 输出契约扩展 {found,value,source,evidence,confidence}（found/value 必填兼容 prescreen，source/evidence/confidence 可选供 make_decision 解释）+ _normalize_entry/_pick 兼容中英文键名（_FOUND_KEYS/_VALUE_KEYS/_SOURCE_KEYS/_EVIDENCE_KEYS/_CONFIDENCE_KEYS）+ _empty_entry。extract_fields 接受 synonyms 参数。
- rule_prescreener 规则预判 ✅（2026-07-06）：prescreen 精确键名匹配 required_fields，按 extracted[f].found 判定 found/missing，额外字段归 extra_fields。不做同义词（留第二阶段）。
- 端到端验证 ✅：test_BM.zip 10 项 reason 从"extract_fields 尚未实现"推进为"make_decision 尚未实现"；test_S.zip 6 项通过；错 key 异常路径 10 项 pass=None 走占位不崩。
- orchestrator 占位回填 ✅（2026-07-06）：make_decision stub 抛 NotImplementedError 时，except 占位 dict 现回填 fields=extracted、missing_fields=prescreen_result.missing_fields、新增 prescreen 键，使一阶段提取结果可通过 /api/test/raw 与 /api/test/pipeline Step5 直接查看。try 前预初始化 extracted={}/prescreen_result={} 防早期异常未定义。make_decision 实现后此分支不再走到，prescreen 调试键自然消失。
- 字段名漂移问题 ✅ 已解决（v0.2 配置驱动 + 统一提示词）：v0.1 时 AI 偶尔用带括号扩展字段名（如"联系人（包括姓名、联系方式等）"）而非 rules.json 精确字段名，导致 prescreen 误判 missing 但 extra_fields found=True。v0.2 移除 extract_prompt、改 COMMON_PROMPT 显式要求"JSON 键名必须使用字段名本身不带括号"+ build_field_prompt 统一生成字段列表，test_BM 重跑 10 项 extra 全部为空，[1]/[9]/[10] 三项 found 数从 14/3/3 提升至 17/3/3，漂移彻底消除。
- 占位符误判修复 ✅（v0.2.1，2026-07-06）：v0.2 首跑发现 AI 把模板占位文本（如"姓名/电话/Email"）当 value 误判 found=true。根因：1.1 系统相关联系人.xls 是未填写模板（表头+1 行数据，数据行全是"姓名/电话/Email"格式占位）。修复：强化 COMMON_PROMPT 内容优先原则（加"姓名/电话/Email"/"XXX"/"待填写"占位反例）+ 真实性原则（明确格式说明型占位/模板未填写行/占位符三类场景必须 found=false，真实内容须具体人名+真实联系方式）。test_BM 重跑：[1]统一服务台 9 个联系人字段从误判 found=true 全部修正为 found=false（正确识别模板未填），接口字段（真实数据）仍 found=true；总计 found 40→29（去除 9 误判+1 方法名，正确性提升非倒退）；[6]安全加固安全负责人被正确识别 found=true。

**Day3-4 完成 ✅**（ai_extractor + rule_prescreener 均已实现并通过端到端验证）。下一步 Day4-5：ai_decision.make_decision（第二阶段 AI 审核：同义词+语义判断+PASS/FAIL）+ report_builder（报告生成）。

其余待实现（均 raise NotImplementedError）：
- ai_decision / report_builder
- 前端 4 组件：UploadZone / ReviewResult / CheckItemCard / CoverageTable（占位 stub）

## 测试材料
- 材料/统一运维纳管文档_BM域_V2.0（10 目录，含 .xls/.xlsx/.docx/.doc/.txt）
- 材料/统一运维纳管文档_S域_V2.0（6 目录，含 ~$ Office 临时文件用于测试过滤）
- test_BM.zip / test_S.zip（根目录）；uploads/ 有历史记录；outputs/ 空

## 开发计划（计划书.md）
6-8 天单人。当前进度：Day3-4 完成（脚手架 + 文件处理/域识别 + doc_parser 全 10 步 + ai_extractor 第一阶段 AI 提取 + rule_prescreener 规则预判 均已完成并通过端到端验证）。下一步 Day4-5：ai_decision（第二阶段 AI 审核：同义词识别+语义判断+PASS/FAIL+reason+suggestions）+ report_builder（报告生成），两者当前仍为 raise NotImplementedError stub。Day5-6（前端4组件）/ Day6-7（联调）亦 stub。orchestrator.run() 已用 try/except NotImplementedError 搭好占位通路，填入实现即自动生效。
验收：BM/S 各跑通完整审核闭环；同义表达正确识别；全程无人参与。
