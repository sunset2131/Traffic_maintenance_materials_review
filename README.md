# 交维材料 AI 审核系统

基于 AI 双阶段审核机制的交维材料自动审核工具。接收交维材料压缩包（ZIP），自动解压并识别 BM 域或 S 域，解析 Word、Excel、PDF 等文档内容，通过双阶段 AI 审核引擎完成信息提取与合规判定，最终输出含审核理由和整改建议的汇总报告。

详细设计见 [计划书.md](计划书.md)。

## 快速开始

```bash
# 配置
cp .env.example .env

# 后端
cd backend
pip install -r requirements.txt
python main.py

# 前端
cd frontend
npm install
npm run dev
```

## 技术栈

| 层 | 技术 |
|----|------|
| 后端框架 | Python FastAPI |
| 前端框架 | Vue 3 + Tailwind CSS + Motion |
| 文档解析 | python-docx、python-doc、openpyxl、xlrd、pdfplumber、chardet |
| AI 模型 | GPT-5 / 企业内部大模型（如小米 MiMo 2.5） |
| 数据存储 | 内存 + JSON 文件（MVP 阶段无数据库） |

## 核心流程

```
上传ZIP → 解压 → 域识别(BM/S) → 文档解析 → AI信息提取(第一阶段) → 规则预判 → AI审核决策(第二阶段) → 汇总报告
```

AI 审核采用双阶段机制：第一阶段负责从材料中提取结构化字段信息；第二阶段负责同义词识别、语义判断并生成最终 PASS/FAIL 结论、审核理由和整改建议。

## 审核项

**BM 域（10 项）：** 统一服务台、监控服务、巡检服务、系统故障处理服务、业务连续性保障服务、安全加固服务、工程管理、资产配置管理、资源容量管理、后台账号管理

**S 域（6 项）：** 监控服务、系统故障处理服务、业务连续性保障服务、工程管理、资产配置管理、后台账号管理

## 项目结构

```
AI-1/
├── backend/                     # FastAPI 后端
│   ├── main.py                  # 入口
│   ├── config.py                # 全局配置
│   ├── rules.json               # 审核规则配置
│   └── pipeline/                # 审核管道模块
├── frontend/                    # Vue3 前端
│   └── src/components/          # 页面组件
├── 统一运维纳管文档_BM域_V2.0/   # BM 域模板参考
├── 统一运维纳管文档_S域_V2.0/   # S 域模板参考
├── 计划书.md                    # 原始计划书
└── 计划书-2.md                  # 实施方案 v2
```

## MVP 范围

- ZIP 上传 + 自动解压 + BM/S 域识别
- 六种格式文档解析（.doc / .docx / .xls / .xlsx / .pdf / .txt）
- 双阶段 AI 审核（信息提取 + 审核决策）
- 审核理由 + 整改建议 + 材料覆盖分析
- 前端审核汇总页面

暂不包含：数据库、用户系统、权限系统、历史记录、审批流程。
