# Office 解析 HTTP 服务与 Linux 容器部署设计

状态为待确认。用户已明确要求独立 HTTP 服务，并希望将纳管平台和解析服务打包为 Linux 容器。首期转换引擎、内部 API 形态和部署默认值是本设计的建议。

## 目标

Office 解析服务可独立构建、启动和调用。纳管平台通过 HTTP 获取单个 Office 文件的全文、结构化片段或预览 PDF。整个平台可在 Linux 上部署，保留现有的上传、审核、报告、信息提取、资产台账及历史证据查询入口。

兼容性的重点是旧版 Word 文档、Word 表格、Excel 工作表及行号、中文预览和已有轮次的证据回查。PDF 预览的分页和字形允许随转换引擎及字体变化，验收以内容可读、关键证据可定位为准。

## 方案与引擎

| 方案 | 适用范围与取舍 |
| --- | --- |
| 独立 Python 包，由平台启动本地子进程 | 复用现有进程管理，适合随平台分发。跨机器调用还需要增加服务入口。 |
| 独立 HTTP 服务，和平台分别构建镜像 | 支持外部调用和独立运维。需要明确文件传输、错误语义、鉴权及服务可用性。用户已选择此方向。 |

首期建议使用 LibreOffice Writer 和 Calc 的无界面转换。Apache OpenOffice 可以导入 `.docx`、`.xlsx`，但官方手册说明它不能保存为这两种格式。当前审核回退依靠先导出 `.docx` 或 `.xlsx`，再由现有 Python 解析逻辑产生结构化证据。LibreOffice 支持这个流程，证据预览也已经在使用它。转换实现封装在服务内部，HTTP 契约独立于引擎。若部署方明确指定 Apache OpenOffice，需要另行验证基于 ODF 或直接读取引擎结构的实现和样本。 [Apache OpenOffice 格式说明](https://wiki.openoffice.org/wiki/Documentation/AOO4_User_Guides/Getting_Started/Setting_Up_and_Customizing_Apache_OpenOffice/Choosing_Options_for_Loading_and_Saving_Documents) · [LibreOffice 转换过滤器](https://help.libreoffice.org/latest/en-US/text/shared/guide/convertfilters.html)

现代 Word 和 Excel 继续优先走原生解析。旧 `.doc` 优先通过 LibreOffice 转 `.docx`，失败后保留 Antiword 文本兼容路径。`.docx`、`.xls`、`.xlsx` 原生解析异常或结果质量可疑时，按格式尝试转换后再解析。保留现有的来源定位粒度和降级语义，转换后的中间文件始终使用原文件身份对外返回。原生解析逻辑应被迁移或提取为共享代码，避免在两个服务中维护两份实现。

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

**Office 服务**接收 `.doc`、`.docx`、`.xls`、`.xlsx` 单文件字节，负责格式识别、解析、备用转换和生成无高亮的 PDF。服务交付物位于同一仓库，可独立构建和运行。服务只持有请求期间的临时文件，无需纳管平台的数据库、上传目录、用户会话或 AI 配置。

**纳管平台**先验证和解压 ZIP，按原规则处理账号材料的脱敏，再把需要处理的单文件发给服务。平台负责把 ZIP 内的来源路径重新挂回解析结果，关联 `run_id`，运行审核、持久化快照和生成报告。平台直接读取原 ZIP 的标准 `.xlsx`，使用既有模板匹配、拓扑提取、必填校验和台账同步逻辑。通用 PDF 和 TXT 解析继续由平台处理。平台也继续根据保存的证据原句给预览 PDF 加高亮，保留原文未命中时仍可预览的行为。

审核、复审、资产文档索引与证据预览，以及预览消解同名源文件的路径，都应走同一 Office 客户端边界。平台现有浏览器 API 及报告响应结构保持兼容。

## HTTP v1 契约

| 路由 | 请求 | 响应 |
| --- | --- | --- |
| `GET /health/live` | 无 | 进程存活时返回 `200`。 |
| `GET /health/ready` | 无 | 可用时返回 `200`，解析依赖未就绪时返回 `503`。 |
| `POST /v1/office/parse` | `multipart/form-data`，单个 `file`，文件名保留扩展名 | `application/json`，含 `doc`、`blocks` 和 `warnings`。全文、时间元数据、章节、表格、工作表和行号沿用当前数据形态，平台注入其来源路径。 |
| `POST /v1/office/preview.pdf` | 同一上传格式 | `application/pdf`，供调用方直接展示或自行高亮。 |

两个文件接口使用面向服务的 Bearer token，通过部署配置注入，独立于纳管平台登录和外部台账 token。请求上限以现有材料单文件 100 MiB 为初始上界，同时限制展开大小、输出大小、转换时间和并发。服务接收字节并自行创建临时路径，客户端无需共享文件系统。请求期间的临时目录和 LibreOffice 配置按任务隔离，超时和退出时回收进程树。以非 root 用户执行转换，关闭外部链接更新和宏执行。日志记录请求标识、格式、大小、耗时和错误码。

失败响应包含稳定的错误码、可读信息和重试指示。用 `413` 表示超限，`415` 表示格式不支持，`422` 表示文件损坏、加密或无法读取，`503` 表示服务不可用或达到并发上限，`504` 搭配 `DOCUMENT_CONVERSION_TIMEOUT` 表示单文件转换超时。能返回可用全文但缺少结构化位置时返回 `200`，通过 `warnings` 记录降级。客户端的 HTTP 调用时限大于服务处理时限，并且小于平台外围单文件时限。解析和预览为同步 HTTP 请求，平台既有异步审核任务继续负责队列。

文件自身的问题和带明确错误码的单文件转换超时继续映射到现有解析警告或预览状态。连接失败、HTTP 传输超时、鉴权错配以及服务端故障应在平台显式报告。审核依赖该结果时，将此类故障作为任务运行错误处理，避免把服务故障当材料缺失写进审核结论。资产文档索引报告索引任务错误，预览报告临时不可用。HTTP 配置生效后由 HTTP 服务承担 Office 处理。现有 Windows 安装可以在未配置服务地址时继续使用本地路径，以便分阶段部署和回退。

## Linux 容器交付

- 解析容器包含 Office API、LibreOffice Writer 和 Calc、所需的中文字体以及解析依赖。只提供 HTTP 端口和临时工作空间，可独立部署。平台采用现有前端静态服务和后端入口分别运行，共同组成纳管平台交付物。后端继续保持一个审核协调器。
- 提供 Linux 镜像构建定义、Docker Compose 配置和部署说明。默认发布平台 Web 端口。平台后端通过 Compose 服务名访问解析服务。跨机器调用时，可以为解析服务配置内网 HTTPS 入口，沿用服务凭证。生产连接现有 PostgreSQL，通过部署配置提供连接信息和凭证。 [Docker Compose 网络说明](https://docs.docker.com/compose/how-tos/networking)
- 平台将上传文件、输出和日志保存在持久目录，随平台发行实际材料模板及前端构建产物。升级和迁移沿用现有数据库迁移及管理员初始化入口。保留既有 `UPLOAD_DIR` 树下原 ZIP 的相对位置，使已有轮次可继续回查原文。镜像不携带现场 `.env`、凭证、数据库内容和业务材料。
- 容器模式下，部署参数由运行环境注入，平台设置页显示生效值，由部署配置维护。远端 Office 模式下，原来的本机 Office 路径及转换配置由解析容器维护，平台的文档工具探针检查远端就绪状态。ZIP 文件名编码及保存在数据库中的业务设置继续由平台管理。现有 Windows 本地运行绑定原有设置行为。
- 解析服务追踪可用性和转换结果；平台启动和查询历史记录可独立于解析服务。转换依赖、字体、超时与并发数可在部署验收中按现场样本调优。

## 验收

1. 在 Linux 上可以单独启动 Office 镜像。授权调用能解析四种 Office 格式、返回来源位置并生成可搜索的 PDF。覆盖损坏和加密文件、大小上限、超时清理、并行请求隔离和未授权调用。
2. 通过 Compose 启动平台和解析服务，用 BM、S、S-OS 模板或脱敏代表样本走上传、审核、复审、信息抽取和证据预览。对照旧实现的 Word 段落、Excel 工作表和行号、程序校验结果以及账号材料脱敏行为。
3. 用当前生产代表性的旧 `.doc` 和中文预览样本验证真实 LibreOffice 转换，包含可定位和未命中原句两种预览情形。重建平台容器后，已有轮次的报告、标准清单和原 ZIP 证据可继续访问。
4. 暂停解析服务后，平台仍可打开历史报告。新的受影响审核有可诊断的任务状态，恢复解析服务后能重新提交，期间未写入因解析服务故障产生的错误审核结论。
