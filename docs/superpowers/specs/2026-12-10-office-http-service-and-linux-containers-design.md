# Office 解析 HTTP 服务与 Linux 容器部署设计

状态为待确认。用户已明确要求独立 HTTP 服务，供多个程序复用，并希望将纳管平台和解析服务打包为 Linux 容器。用户选定首版覆盖 Word、Excel 解析和 PDF 预览。首版转换引擎、API 形态和部署默认值是本设计的建议。

## 目标

文档处理服务可独立构建、启动和调用。首版接受 `.doc`、`.docx`、`.xls`、`.xlsx`，返回可保存的全文及结构化 JSON，也可返回用于在线预览或下载的 PDF。纳管平台是首个调用方，其他程序可以用独立凭证直接使用同一个 API。整个平台可在 Linux 上部署，保留现有的上传、审核、报告、信息提取、资产台账及历史证据查询入口。

兼容性的重点是旧版 Word 文档、Word 表格、Excel 工作表及行号、中文预览和已有轮次的证据回查。PDF 预览的分页和字形允许随转换引擎及字体变化，验收以内容可读、关键证据可定位为准。

首版范围以 Word、Excel 输入为准。PowerPoint、PDF 内容提取、扫描件 OCR 和文档编辑属于后续能力。首版保留按单文件同步调用的方式，新增能力可以独立加路由。通用服务只负责文档处理，纳管材料特有的模板、评分和台账规则由纳管平台负责。

## 方案与引擎

| 方案 | 适用范围与取舍 |
| --- | --- |
| 独立 Python 包，由平台启动本地子进程 | 复用现有进程管理，适合随平台分发。跨机器调用还需要增加服务入口。 |
| 独立 HTTP 服务，和平台分别构建镜像 | 给不同程序提供同一份版本化接口，可独立运维。文件传输、错误语义、鉴权及服务可用性由服务统一约定。用户已选择此方向。 |

首期建议使用 LibreOffice Writer 和 Calc 的无界面转换。Apache OpenOffice 可以导入 `.docx`、`.xlsx`，但官方手册说明它不能保存为这两种格式。当前审核回退依靠先导出 `.docx` 或 `.xlsx`，再由现有 Python 解析逻辑产生结构化证据。LibreOffice 支持这个流程，证据预览也已经在使用它。转换实现封装在服务内部，HTTP 契约独立于引擎。若部署方明确指定 Apache OpenOffice，需要另行验证基于 ODF 或直接读取引擎结构的实现和样本。 [Apache OpenOffice 格式说明](https://wiki.openoffice.org/wiki/Documentation/AOO4_User_Guides/Getting_Started/Setting_Up_and_Customizing_Apache_OpenOffice/Choosing_Options_for_Loading_and_Saving_Documents) · [LibreOffice 转换过滤器](https://help.libreoffice.org/latest/en-US/text/shared/guide/convertfilters.html)

现代 Word 和 Excel 继续优先走原生解析。旧 `.doc` 优先通过 LibreOffice 转 `.docx`，失败后保留 Antiword 文本兼容路径。`.docx`、`.xls`、`.xlsx` 原生解析异常或结果质量可疑时，按格式尝试转换后再解析。保留现有的来源定位粒度和降级语义，转换后的中间文件始终使用原文件身份对外返回。原生解析逻辑应被迁移或提取为共享代码，避免在两个服务中维护两份实现。

首版按请求启动独立 LibreOffice 进程，复用同一请求内已生成的转换文件。每次启动会增加转换延迟，以此换取独立配置、故障回收和临时文件清理。原生解析成功时无需为解析请求启动 LibreOffice。Linux 样本压测记录冷启动开销和排队耗时，再决定是否值得引入常驻进程池。冷启动时间和吞吐以目标环境实测为准。

## 开源项目参考

| 项目 | 可复用或参考的部分 |
| --- | --- |
| Paperless-ngx | PostgreSQL 版 Compose 通过容器服务名调用 Tika 和 Gotenberg。可参考应用与文档处理服务分别部署、独立配置的方式。 [Compose 实现](https://github.com/paperless-ngx/paperless-ngx/blob/dev/docker/compose/docker-compose.postgres-tika.yml) |
| Gotenberg | 可直接提供 Office 转 PDF 的 HTTP 服务。参考它的限流、转换时限、健康检查与引擎回收做法。PDF 阶段可抽取派生文本，但 API 不提供纳管审核所需的原始行号或 DOCX/XLSX 中间产物。 [转换 API](https://gotenberg.dev/docs/libreoffice/convert) · [生产运行说明](https://gotenberg.dev/docs/operate/production) |
| Apache Tika | HTTP 服务提供文本、HTML 和元数据。可作通用全文抽取的评估基线。接入审核仍需验证是否能够还原现有段落、工作表和原始行号契约。 [Tika Server 接口](https://github.com/apache/tika/blob/main/docs/modules/ROOT/pages/using-tika/server/index.adoc) |
| Unstructured | 旧 `.doc` 在临时目录中经 LibreOffice 转成 `.docx`，再调用 DOCX 解析器，为本项目的旧文档兼容路径提供直接参考。 [DOC 解析实现](https://github.com/Unstructured-IO/unstructured/blob/main/unstructured/partition/doc.py) |
| JODConverter | 如果部署方指定 Apache OpenOffice，可参考这个 Java 项目的 Office 进程池、队列超时和定期回收方案。可转换的格式仍由底层引擎决定。 [JODConverter 实现与说明](https://github.com/jodconverter/jodconverter) |

首期建议由自己的 Python HTTP 服务同时提供结构化解析和 PDF 预览，内部共用 LibreOffice 转换实现。Gotenberg 是预览渲染的可评估替代方案。直接采用它可复用现成 PDF 服务，但结构化解析仍需独立实现，平台也要多运维一个转换服务。首期可用脱敏样本与 Gotenberg 对照 PDF 内容、字体和证据命中，再决定是否值得拆出预览渲染。

## 服务边界

**文档处理服务**接收 `.doc`、`.docx`、`.xls`、`.xlsx` 单文件字节，负责格式识别、解析、备用转换和生成无高亮的 PDF。服务交付物位于同一仓库，可独立构建和运行。服务只持有请求期间的临时文件，结果交付后清理。原文件、需长期保留的 JSON 和 PDF 及其后续下载由调用方管理。服务无需纳管平台的数据库、上传目录、用户会话或 AI 配置。服务返回的文件名限于文件名本身。

**纳管平台**先验证和解压 ZIP，按原规则处理账号材料的脱敏，再把需要处理的单文件发给服务。平台负责把 ZIP 内的来源路径和既有文件时间元数据挂回解析结果，关联 `run_id`，运行审核、持久化快照和生成报告。平台根据保存的证据原句给预览 PDF 加高亮，保留原文未命中时仍可预览的行为。文件时间沿用平台记录的 ZIP 条目元数据，解析服务的临时文件时间不会成为业务证据。

| `.xlsx` 的用途 | 处理路径 |
| --- | --- |
| 匹配标准模板、读取清单字段和拓扑图、按规范做必填校验、生成台账快照 | 平台按既有业务规则读取原 ZIP 中的工作簿。这是业务边界。 |
| 审核取证、资产文档索引、源文件 PDF 预览 | 通过 HTTP 调用通用解析或预览接口。标准工作簿在需要通用证据或预览时也走此路径。 |

通用 HTTP 结果可以为审核提供原文位置，标准清单的模板匹配和台账同步继续基于原工作簿结果。通用 PDF 和 TXT 解析由平台处理。

审核、复审、资产文档索引与证据预览，以及预览消解同名源文件的路径，都应走同一 Office 客户端边界。平台现有浏览器 API 及报告响应结构保持兼容。

## HTTP v1 契约

本节记录早期接口设计。纳管接入依据固定服务提交中的 `api/office-service.openapi.yaml`，版本及材料回归见 [接入执行方案](../plans/2026-12-11-document-service-integration.md)。

| 路由 | 请求 | 响应 |
| --- | --- | --- |
| `GET /health/live` | 无 | 进程存活时返回 `200`。 |
| `GET /health/ready` | 无 | 可用时返回 `200`，解析依赖未就绪时返回 `503`。 |
| `POST /v1/office/parse` | `multipart/form-data`，单个 `file`，文件名保留扩展名 | `application/json`，含 `doc`、`blocks`、`warnings` 和 `request_id`。支持全文、时间元数据、章节、表格、工作表及行号。纳管平台另外注入 ZIP 内来源路径。 |
| `POST /v1/office/preview.pdf` | 同一上传格式，可通过 `download=true` 指定作为附件返回 | `application/pdf`，默认在线预览，调用方也可下载或自行高亮。 |

字段、示例和失败响应见 [OpenAPI v1 契约草案](../../office-service-openapi.yaml)。`doc` 可空，`blocks` 和 `warnings` 始终为数组，成功响应至少返回可用全文或一个可用块。段落、表格和表格行、工作表行从 1 开始编号。`source_location.origin` 区分从原文件读取的位置、从转换后副本读取的位置和纯文本回退的行号。位置不可得时返回 `null`。工作表按原解析顺序输出，Word 块按段落、表格、页眉页脚及文本框分组，调用方按位置字段定位。响应中的正文日期以 `YYYY-MM-DD` 表达，纳管平台在接入时适配为既有审核报告的时间字段。兼容的新能力可添加，破坏兼容性的改动由新版本承接。

每个调用程序配独立的 `client_id` 和 Bearer token。部署方可新增、轮换和撤销单个程序的凭证，无需更改其他程序或联动纳管平台登录。首版由部署配置管理调用方。调用方无需共享文件系统。解析和转换在独立子进程中执行，使用独立临时目录与 LibreOffice 配置，超时和退出时回收进程树。以非 root 用户运行，关闭宏执行和外部链接更新。生产环境限制文档服务主动发起的网络连接，保留客户端对 HTTP 接口的访问和应答。

失败响应包含请求标识、稳定的错误码、可读信息和重试指示。用 `401` 表示凭证无效，`413` 表示输入体积或展开量超限，`415` 表示格式不支持，`422` 表示文件损坏、加密、无可用内容或结果超过处理上限，`429` 表示达到当前调用方配额，`503` 表示服务不可用或达到全局处理上限，`504` 搭配 `DOCUMENT_CONVERSION_TIMEOUT` 表示单文件处理超时。能返回可用全文但缺少结构化位置时返回 `200`，通过 `warnings` 记录降级。调用方的 HTTP 超时覆盖传输和服务处理预算，纳管平台另在外围设置更长的单文件时限。解析和预览为同步 HTTP 请求，平台既有异步审核任务继续负责队列。

文件自身的问题和带明确错误码的单文件转换超时继续映射到现有解析警告或预览状态。连接失败、HTTP 传输超时、鉴权错配以及服务端故障应在平台显式报告。审核依赖该结果时，将此类故障作为任务运行错误处理，避免把服务故障当材料缺失写进审核结论。资产文档索引报告索引任务错误，预览报告临时不可用。HTTP 配置生效后由 HTTP 服务承担 Office 处理。现有 Windows 安装可以在未配置服务地址时继续使用本地路径，以便分阶段部署和回退。

部署完成后，调用方可用以下方式保存 JSON 或 PDF。`OFFICE_SERVICE_URL` 为部署地址，`OFFICE_SERVICE_TOKEN` 为当前调用程序的凭证。

```bash
curl --fail-with-body -H "Authorization: Bearer $OFFICE_SERVICE_TOKEN" \
  -F 'file=@workbook.xlsx' "$OFFICE_SERVICE_URL/v1/office/parse" -o workbook.json

curl --fail-with-body -H "Authorization: Bearer $OFFICE_SERVICE_TOKEN" \
  -F 'file=@manual.doc' "$OFFICE_SERVICE_URL/v1/office/preview.pdf?download=true" -o manual.pdf
```

## 初始资源预算与观测

以下是首版压测起点，部署默认值以代表材料和目标 Linux 环境的验证结果为准。

| 资源 | 初始设置 |
| --- | --- |
| 单文件上传 | 25 MiB。读取时持续计数并写入受限临时目录，在开始解析前拒绝超限请求。 |
| OOXML 展开 | 包内累计 128 MiB，单部件 32 MiB，最多 5,000 个条目。原始 `.docx`、`.xlsx` 及转换生成的 OOXML 均检查实际读取量。Excel 工作簿初始遍历上限为 50 万单元格，适用于原生 `.xls` 和 `.xlsx` 解析。 |
| 结果 | JSON 32 MiB，PDF 64 MiB。超过上限时返回明确失败，调用方不会收到半份结果。 |
| 单容器 | 2 GiB 内存、2 vCPU、1 个活跃文档处理任务。单调用方默认最多占 1 个任务名额，含进行中和排队任务。 |
| 等待与处理 | 最多等待 2 个文档任务，等待上限 5 秒。单文件处理预算 60 秒。服务过载直接给出可重试状态。 |

接收侧限制上传总时限和临时目录配额。工作进程树的内存预算须在容器上限内预留 HTTP 进程和临时文件处理的空间。平台已有 ZIP 成员上限为 100 MiB。切到 HTTP 模式前，应核对需兼容的历史 ZIP 成员与常见新材料，验证可接受的输入量、展开量、内存峰值、超时及并发配比，再一起调整部署参数。平台应将服务返回的限制原因关联到源文件并在审核或预览中明示。默认资源预算通过实际 Linux 容器压测后才用于生产。 [Docker 容器资源约束](https://docs.docker.com/engine/containers/resource_constraints/)

记录端到端、等待、原生解析和转换阶段耗时，并按操作、文件格式和结果聚合，支持查看 P95 和 P99。记录活跃任务与等候任务数、超限与过载拒绝数、超时数和降级数。压测同时采集容器峰值内存和 OOM 事件。结构化日志带请求标识、调用方、格式、字节数、耗时和错误码，文件名、内容和凭证不进入日志，调用方标识不作为聚合指标的标签。

## Linux 容器交付

- 解析容器包含 Office API、LibreOffice Writer 和 Calc、所需的中文字体以及解析依赖。只提供 HTTP 端口和临时工作空间，可独立部署。平台采用现有前端静态服务和后端入口分别运行，共同组成纳管平台交付物。后端继续保持一个审核协调器。
- 提供 Linux 镜像构建定义、Docker Compose 配置和部署说明。默认发布平台 Web 端口。平台后端通过 Compose 服务名访问解析服务。跨机器调用时，可以为解析服务配置内网 HTTPS 入口，沿用服务凭证。生产连接现有 PostgreSQL，通过部署配置提供连接信息和凭证。 [Docker Compose 网络说明](https://docs.docker.com/compose/how-tos/networking)
- 平台将上传文件、输出和日志保存在持久目录，随平台发行实际材料模板及前端构建产物。升级和迁移沿用现有数据库迁移及管理员初始化入口。保留既有 `UPLOAD_DIR` 树下原 ZIP 的相对位置，使已有轮次可继续回查原文。镜像不携带现场 `.env`、凭证、数据库内容和业务材料。
- 容器模式下，部署参数由运行环境注入，平台设置页显示生效值，由部署配置维护。远端 Office 模式下，原来的本机 Office 路径及转换配置由解析容器维护，平台的文档工具探针检查远端就绪状态。ZIP 文件名编码及保存在数据库中的业务设置继续由平台管理。现有 Windows 本地运行绑定原有设置行为。
- 解析服务追踪可用性和转换结果；平台启动和查询历史记录可独立于解析服务。转换依赖、字体、超时与并发数可在部署验收中按现场样本调优。

## 验收

1. 在 Linux 上可以单独启动文档处理镜像。两个具有独立凭证的调用程序按同一份 OpenAPI 约定提交文件。授权调用能解析四种 Office 格式、返回来源位置并生成可搜索的 PDF。覆盖单调用方凭证撤销、并发配额、大小上限、损坏和加密文件、超时清理、并行请求隔离和未授权调用。
2. 通过 Compose 启动平台和解析服务，用 BM、S、S-OS 模板或脱敏代表样本走上传、审核、复审、信息抽取和证据预览。对照旧实现的 Word 段落、Excel 工作表和行号、程序校验结果以及账号材料脱敏行为。
3. 用当前生产代表性的旧 `.doc` 和中文预览样本验证真实 LibreOffice 转换，包含可定位和未命中原句两种预览情形。重建平台容器后，已有轮次的报告、标准清单和原 ZIP 证据可继续访问。
4. 暂停解析服务后，平台仍可打开历史报告。新的受影响审核有可诊断的任务状态，恢复解析服务后能重新提交，期间未写入因解析服务故障产生的错误审核结论。
5. 用四种格式、临近输入上限的实际文件和展开量大的工作簿验证初始资源预算。记录原生解析、冷启动转换、预览和排队的 P95/P99 及峰值内存。覆盖单调用方配额、全局过载、客户端断开和单文件转换超时，验收后容器仍可接受新请求，且已结束任务的临时文件与进程已清理。
