# 提取数据对接指南

更新时间：2026-10-13

本文面向需要获取主机、程序、接口、容器和账号数据的外部应用，描述当前后端的实际行为。完整接口清单见 [后端接口清单](backend-api-inventory.md)。

## 调用方式

使用现有 `GET /api/systems/{system_id}/extractions?run_id={run_id}`。接口返回固定 Excel 清单的工作簿快照；没有独立的主机/程序实体接口，没有统一的 `hosts`、`programs` 数组，不通过 AI 识别或补齐表格值，也不自动关联主机与程序。审核报告中的 `fields` 是审核证据，AI `assets.summary.text` 是说明文字，两者都不能替代结构化资产台账。

- 可以使用项目页面服务地址，例如 `http://192.168.70.86:9089/api/systems`，页面服务代理 `/api` 至后端；也可访问实际开放的后端地址，端口以服务器 `.env` 为准。
- 当前应用未内置登录、Bearer Token 或 API Key 校验。部署网关有鉴权时按网关约定提供凭据，不使用 AI 服务的 API Key 作为本接口凭据。
- 当前后端未配置跨域 CORS。其他应用的服务端可以请求；不同来源的浏览器页面应通过自己的服务端/同源代理调用，或由部署方另行配置 CORS。
- 接口只提供读取快照功能。表中账号、联系方式等可能是原值，调用方应按自身访问权限使用；OS 账号密码列已屏蔽。

## 读取顺序

1. 调用 `GET /api/systems`，返回 `{"items":[System]}`，取得 `id`、`domain`、`display_name` 和 `latest_run_id`。目前没有分页或按域筛选参数，需要自行选择系统。
2. 调用 `GET /api/systems/{id}/extractions?run_id={latest_run_id}`，固定本次读取轮次。`latest_run_id` 为 null 时没有可读取轮次。省略 `run_id` 可读最新轮次，但新审核完成时结果可能切换。响应本身不含系统名称或 `domain`，需要结合系统/轮次对象。
3. 根据工作簿键和 Sheet 名选择数据，按 `headers` 的下标对应每行 `values`；不要写死列下标。系统 `id` 用于识别系统，`display_name` 用于展示，名称可能重复或改名。
4. 保存 `system_id`、`review_run_id`、工作簿 `source_run_id`、`status`、Sheet `name`、`row_number` 作为来源。轮次成功保存不等于审核通过，审核结论另读 Run.status；提取接口不会过滤未通过系统。
5. 查历史时先读 `GET /api/systems/{id}/runs`，使用轮次对象的 `id` 作为 `run_id`，不是 `run_no`。原始 ZIP 被移动时已持久化快照仍可读取，但重解析或证据预览需要原 ZIP。

BM/S 返回 `workbooks.interfaces`、`workbooks.assets`；BM 提交可选 K8S 表时另有 `workbooks.k8s`。OS 返回 `workbooks.devices`、`workbooks.accounts`，没有 `assets`、`interfaces` 或 AI 概述。OS 设备表包含交维设备清单、文件系统规划、用户规划、网络映射关系四个 Sheet；6.1 监控清单只审核、不提取。

## 字段映射

以下映射依据当前 BM/S V2.1 与 OS V1 模板的实际表头。接口保留表头换行、空白和全角括号，下表以 `<换行>` 表示换行。字段可能为空，不得用访问域名、系统名称或模块名猜测补齐主机信息。

| 目标信息 | 域 / 工作簿 / Sheet | 实际字段及含义 |
| --- | --- | --- |
| 主机汇总 | BM/S `assets` / `设备清单总览` | `主机名`、`所在清单`、`用途`、`设备`、`分区`、`配置`；没有独立 IP/端口列，避免与明细清单重复计数 |
| 物理主机 | BM/S `assets` / `物理主机清单` | `主机名`、`主机类型`、`业务网IPV4`、`VIP`、`承载网IP`、`存储网IP`、`登录端口`、`部署应用/模块`、`部署位置<换行>源码位置：/u01/` |
| 云主机 | BM/S `assets` / `云主机清单` | `名称` 是主机名称，地址、登录端口、应用模块和部署位置字段同上，另有 `规格`、`块存储` 等 |
| 数据库及特殊服务器 | BM/S `assets` / `数据库及特殊服务器` | `名称`、`主机类型`、`业务网IPV4`、`VIP`、`承载网IP`、`端口`、`登录端口`、`实例名`、`版本号`、`部署位置<换行>源码位置：/u01/`；业务端口与登录端口分开 |
| 中间件/程序 | BM/S `assets` / `中间件清单` | `中间件名称`、`版本`、`功能点`、`端口`、`JDK版本`、`启动命令`、`停止命令`、`日志路径`、`服务器`；Nginx、Keepalived 等按实际填写返回 |
| 文件系统/目录 | BM/S `assets` 或 OS `devices` / `文件系统规划` | `主机名/主机组`、`挂载点&目录`、`容量(GB)`、`用途说明`、`所属vg`、`lv名称` 等 |
| 规划账号 | BM/S `assets` 或 OS `devices` / `用户规划` | `主机名/主机组`、`帐号名`、`用户ID`、`主组名`、`组ID`、`关联组`、`路径目录`、`用途`；账号规划与实际账号区分 |
| 数据源 | BM/S `assets` / `数据库源清单` | `模块名`、`服务器`、`数据库用户`、`处理人`、`数据源配置文件位置` |
| 外部接口 | BM/S `interfaces` / `接口信息` | `接口名称`、`接口类型`、`接口用途`、`提供方`、`使用方`、`URL/地址`、`请求方法`、`输入参数（选填）`、`输出参数（选填）` |
| 容器服务 | BM 可选 `k8s` / `容器K8S资产清单` | `集群名称`、`命名空间`、`服务名称`、`是否启用`、`映射端口`、`镜像名称`、`镜像仓库`、`部署方式`、`副本数量`、`镜像版本` 等 |
| OS 交维设备 | OS `devices` / `交维设备清单` | `业务IP`、`管理IP（如有）`、`存储网IP`、`MDNC IP`、`登陆端口`、`操作系统类型及版本`、`所属应用模块`、`业务集群信息`；当前主表没有独立主机名列 |
| OS 实际账号 | OS `accounts` / `主机账号清单` | `主机名`、`主机IP`、`用户名`、`账号类型`、`用途`、责任人及联系方式；密码列已删除 |
| 网络映射 | BM/S `assets` 或 OS `devices` / `网络映射关系` | `IP网段`、`MDCN网映射地址`，不自动展开为主机地址 |

程序路径的含义必须区分：当前“中间件清单”没有独立安装路径列，`日志路径` 不是安装路径；主机表的部署位置是该行填报的应用/源码位置；文件系统挂载目录、用户目录、数据源配置文件位置也不能一律当作程序目录。缺独立字段时保留缺失，不从启停命令或 AI 概述推断。

OS 没有独立程序清单；主机名称可读取其账号表或规划表的实际值，但这些表不保证完整覆盖设备，后端也不做关联。BM/S `系统信息` 纳入 AI 概述而不返回普通 Sheet；`填写说明` 返回但不应作为资产。BM/S 后台账号管理中的其他文档不通过本接口提取。

## 返回结构与状态

响应顶层：`system_id`、`review_run_id`、`run_no`、`workbooks`。每个工作簿含 `status`、`source_run_id`、`source_file`、`sheets`、`changes`、`error`，`assets` 有额外 `summary`。`source_file` 是模板相对路径而非服务器绝对路径。

| 工作簿状态 | 含义与处理建议 |
| --- | --- |
| `ready` | 本轮读取成功，可读 `sheets`；不保证审核合格或每表有真实数据 |
| `inherited` | 本轮缺表，使用旧轮快照，保留 `source_run_id` |
| `stale` | 本轮解析失败/无法唯一匹配等，返回历史数据并附 `error`；不要当成本轮新数据 |
| `missing` | 没有可用快照，`sheets` 为空；旧轮未生成快照也可能是此状态，不能断言原 ZIP 无表 |
| `failed` / `ambiguous` | 失败/多个匹配文件且无可用历史，检查 `error.code/message`，不要当作资产已清空 |

`headers` 有序，允许 null、重复表头和换行；每行有原 Excel `row_number` 和相应 `values` 数组，全空行跳过。值可为字符串、数字、布尔值或 null；日期/时间转为 ISO 字符串；无缓存结果的公式为 `{"formula":"=...","cached":false}`，不能作为有效 IP/端口，也不应直接执行。OS 账号表密码列删除，公式和批注清除，密码不会进入快照或变化比较；原上传 ZIP 保留原文件。

普通资产、接口、OS 设备/账号工作表保留非空示例、说明行和重复记录，仅 K8S 过滤定义中的分组/示例行。导入真实资产时调用方需过滤示例并验证内容。`row_number` 仅用于定位某轮原行；重排序会变，同名主机/接口/程序允许存在，不能仅用名称或行号做跨轮实体身份。

`changes` 包含 `status`（baseline/unchanged/changed/unavailable）、`from_run_id` 及 `added`、`removed`、`changed`，后三者都是 **Sheet 名数组**，不是主机/程序变化列表，也没有单元格差异。重排数据行不算变化，重复行数量或表头变化算变化；资产系统信息即使不返回普通表也可能出现在变化中，仅修改 OS 密码不算变化。需要行级同步时保存快照自行比较。

本轮缺接口/资产/OS清单时可继承历史，解析失败时可回退为 stale；旧轮数据不改写。K8S 例外：本轮未提交时不返回该键，无上传的人工确认轮次可继承。不能因缺键/不可用状态就删除下游旧数据。

当前 GET 不支持 IP、程序名、Sheet 筛选、分页、跨系统批量查询或 webhook，返回指定轮次完整快照。响应带 `Cache-Control: no-store`。外部应用可使用超时和受控并发，按 `(system_id, review_run_id)` 保存轮次；表格不随 AI 摘要生成变化，摘要状态/文字在同轮可能变化。只读取结构化资产时无需等待摘要完成。

## 错误与示例

HTTP `404`：`{"detail":{"code":"SYSTEM_NOT_FOUND"或"REVIEW_RUN_NOT_FOUND","message":"..."}}`；`run_id` 非正整数等校验失败返回 `422`；数据库/服务异常可返回 `500`，不保证 JSON 错误格式。HTTP `200` 仍需判断工作簿状态。具体响应示例见接口清单的标准清单信息提取章节。

```bash
curl "http://192.168.70.86:9089/api/systems"
curl "http://192.168.70.86:9089/api/systems/5/extractions"
curl "http://192.168.70.86:9089/api/systems/5/extractions?run_id=14"
```

以下 Python 例子读取主机/程序字段，不做示例过滤、类型校验或去重。`requests` 是调用方示例依赖，不是新增的后端依赖。为保留空/重复表头，每行用字段和值的有序二元组表示，不直接用 `dict(zip(...))`：

```python
import requests

base_url = "http://192.168.70.86:9089"

def get_json(path, params=None):
    response = requests.get(base_url + path, params=params, timeout=(5, 60))
    response.raise_for_status()
    return response.json()

system = next(item for item in get_json("/api/systems")["items"] if item["id"] == 5)
if system["latest_run_id"] is None:
    raise RuntimeError("该系统还没有审核轮次")
payload = get_json(
    f"/api/systems/{system['id']}/extractions",
    params={"run_id": system["latest_run_id"]},
)
kind = "devices" if system["domain"] == "OS" else "assets"
workbook = payload["workbooks"].get(kind)
if workbook and workbook["status"] in {"ready", "inherited", "stale"}:
    names = {"物理主机清单", "云主机清单", "数据库及特殊服务器", "交维设备清单", "中间件清单"}
    for sheet in workbook["sheets"]:
        if sheet["name"] not in names:
            continue
        for row in sheet["rows"]:
            fields = [
                (header, row["values"][index] if index < len(row["values"]) else None)
                for index, header in enumerate(sheet["headers"])
            ]
            print(system["display_name"], payload["review_run_id"],
                  workbook["source_run_id"], workbook["status"],
                  sheet["name"], row["row_number"], fields)
```
