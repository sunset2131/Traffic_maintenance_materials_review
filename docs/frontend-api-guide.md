# 前端接口调用指南

## 2026-10-26 仅接口表概述

B/M/S 无资产表但有有效接口记录时，原 `workbooks.assets.summary` 和 `/extractions/assets-summary` 也返回异步生成的接口概述，结尾由后端追加资产信息不足说明。`assets.status` 仍保持 `missing/failed/ambiguous`，不可因概述就绪而显示资产表已提交；不要按 `assets.status` 隐藏概述。原轮询、重试及 `review_domain=all` 聚合方式不变，段落按 `\n\n` 渲染。历史缺失概述由现有后台消费者分批补生成，不覆盖已生成内容，详见 [提取数据指南](workbook-extraction-integration.md#仅有接口表时的系统概述2026-10-26)。

## 2026-10-25 正式台账修改历史（后端契约与前端接入）

历史接口 `GET /api/asset-ledger/history` 新增 `source_type`、`operation` 重复参数及 `request_id` 单值精确匹配。来源/操作各自多选为 OR，不同条件为 AND；返回每项增加 `table_name`。保留旧接口参数可选规则，页面必须始终传 system_id。完整枚举、返回示例和错误契约见 [资产台账手册 §5.4](asset-ledger-integration.md#54-字段修改历史)。

前端首版已按本节说明接入：信息提取页操作区只有一个“修改历史”按钮，打开系统级只读抽屉 `LedgerHistoryDrawer`；不提供记录级入口、编辑、删除、回滚或导出。入口默认携带当前 system_id，材料域取当前查看范围（全部域或单域）。

```js
const params = new URLSearchParams({ system_id: String(systemId), offset: '0', limit: '100' })
params.append('source_type', 'api')
params.append('source_type', 'direct')
if (reviewDomain !== 'all') params.set('review_domain', reviewDomain)
await api.get('/asset-ledger/history', { params, signal })
```

也可以只在此 Axios 请求设置 `paramsSerializer: { indexes: null }`，不要全局修改数组序列化。不得发送 `source_type[]` 或逗号列表。来源标签：import=材料导入、api=接口写入、direct=数据库直连；操作值使用三种来源前缀与 insert/update/inactivate/delete 组成的 12 个完整值。历史值不代表 HTTP 入口，不提供删除/回滚按钮。

- 默认 api + direct，不设隐藏时间窗；空列表提供切换全部来源。全部域不传 review_domain，并清除 table_code；选定域后才显示适用清单目录。operator 为精确匹配。系统只有一个材料域时材料域固定为该域且不可切换，多域时只列实际存在的域。
- 日期筛选按北京时间自然日，直接构造 `YYYY-MM-DDT00:00:00.000000+08:00` 与 `YYYY-MM-DDT23:59:59.999999+08:00`；交给 params 编码，不经 Date 序列化。旧无时区参数按 UTC，新前端发送 +08:00。响应时间统一 UTC，显示使用独立 formatAuditTime，固定 Asia/Shanghai、完整年月日时分秒，标注“北京时间”，不要修改共用 formatFullDate。
- 查询 request_id 最长200，超长为422数组；写入上限仍128；直连审计编号为TEXT。首版不展示编号筛选框，详情可完整复制，禁止截断匹配、禁止根据编号格式判断生成方式。
- 页内可按 request_id + table_code + record_id + version + operation 分组。total 是字段行数，显示“共 N 条字段变更 · 第 X/Y 页”；跨页不合并，提示“同一操作可能跨页，当前仅合并本页”。卡片只预览前 2 项，“查看新增/修改/失效/删除 N 项”与“查看详情”并排；全部字段在上层“本页字段变更”弹窗查看，点击遮罩、ESC 或关闭按钮退出。
- 底栏提供上一页、下一页、页码（页数多时首尾与当前页附近保留，中间用省略号）和“跳至页码”；页码按钮与跳转都按 total/limit 换算 offset。
- 系统名称、来源系统、原因、请求编号、数据库角色、版本和材料来源放在上层详情弹窗；纯文本显示，点击遮罩、ESC 或关闭按钮退出。提示“正式台账修改历史，与当前查看的审核轮次无关”，不要替换 changes_json。
- 业务错误 `detail:{code,message}` 与 FastAPI 参数错误 `detail:[...]` 都需解析。明确处理422、两种503、空数据、加载、重试。系统不存在返回空列表。取消旧请求或忽略过期响应，不持久化历史正文。


外部助手使用独立的[纳管审核数据只读集成接口](review-data-integration.md)。正式台账见[资产台账接口](asset-ledger-integration.md)。

更新时间：2026-12-12

2026-10-20 数据库升级说明：后端新增 PostgreSQL 15 支持，不改变接口路径、请求/响应结构、上传及任务轮询方式，前端无需为数据库替换调整调用。部署/历史迁移与并发限制见 [PostgreSQL 部署与迁移](postgresql-migration.md)；下文 SQLite 自动补表说明只适用于旧 SQLite。

同一系统多域功能请优先按 [多域系统材料对接指南](multi-domain-api-guide.md) 实现：包括新增域材料、同域基准、全部域摘要/检查项、提取合并、监控、进度与下载。前端已接入多域查看，并补充请求取消与过期响应处理。

提取行分页新增 `source_review_domain=all|B|M|S|S-OS`，必须由服务器先筛选再分页；切换来源域或搜索条件重置 offset。汇总检查项返回 `run_id`、`id` 和等值的 `review_item_id`，证据请求使用该项来源轮次。复审及人工确认入口按 `latest_runs_by_domain[review_domain]` 判断最新轮次，刷新列表时保留当前正在查看的历史轮次。

本文给前端页面直接对接使用。完整字段定义、错误码和历史兼容说明见 [后端接口清单](backend-api-inventory.md)。下面 JSON/下载示例使用 TypeScript `fetch`，上传进度示例沿用项目已有 Axios，不需要新增依赖。

## 1. 基本约定

### 服务地址

前端页面应优先使用同源相对路径，例如 `/api/systems`。生产环境由 `project.bat` 启动的前端服务代理 `/api` 到后端，不要在浏览器中直接拼接 `8005` 后端端口，也不要把 AI 服务地址或密钥放到前端。

```ts
const API_PREFIX = "/api";
```

本地开发若前端单独运行，使用 Vite 代理将 `/api` 转发到后端，例如 `http://127.0.0.1:8005`；页面代码仍然只使用 `/api`。

浏览器通过平台管理员登录会话访问接口，写请求需同源。页面不得把外部集成 Bearer 凭证写入前端代码；外部系统只读调用契约见[纳管审核数据只读集成接口](review-data-integration.md)。

### 统一请求封装

JSON 请求统一设置 `Content-Type: application/json`；新上传会话的内容 PUT 使用 `Content-Type: application/zip` 和原始文件，不通过 `apiJson` 发送。仅 legacy multipart 的 `FormData` 请求不手动设置 `Content-Type`，由浏览器生成 boundary。下载接口使用 `blob`，不能调用 `response.json()`。

```ts
export class ApiError extends Error {
  status: number;
  code?: string;
  detail: unknown;
  retryAfter?: number;

  constructor(status: number, detail: unknown, retryAfter?: number) {
    const message = typeof detail === "string"
      ? detail
      : (detail as { message?: string } | null)?.message ?? "请求失败";
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.detail = detail;
    this.code = (detail as { code?: string } | null)?.code;
    this.retryAfter = retryAfter;
  }
}

async function parseError(response: Response): Promise<unknown> {
  const type = response.headers.get("content-type") ?? "";
  if (type.includes("application/json")) {
    const body = await response.json().catch(() => null);
    return (body as { detail?: unknown } | null)?.detail ?? body;
  }
  return await response.text().catch(() => "请求失败");
}

export async function apiJson<T>(path: string, init?: RequestInit): Promise<T> {
  const headers = new Headers(init?.headers);
  if (init?.body && !(init.body instanceof FormData)) {
    headers.set("Content-Type", "application/json");
  }
  const response = await fetch(`${API_PREFIX}${path}`, {
    ...init,
    headers,
    cache: "no-store",
  });
  if (!response.ok) {
    const retryAfter = Number(response.headers.get("Retry-After"));
    throw new ApiError(
      response.status,
      await parseError(response),
      Number.isFinite(retryAfter) ? retryAfter : undefined,
    );
  }
  return response.json() as Promise<T>;
}

export async function apiBlob(path: string): Promise<Response> {
  const response = await fetch(`${API_PREFIX}${path}`, { cache: "no-store" });
  if (!response.ok) {
    throw new ApiError(response.status, await parseError(response));
  }
  return response;
}
```

错误处理重点：

- `400`：请求内容不合法，直接提示用户修正。
- `404`：系统、审核轮次、任务或文件不存在；页面应刷新列表或返回上一层。
- `409`：当前状态不允许操作，例如已有审核任务或摘要正在生成。
- `413`：上传文件超过限制。
- `422`：路径或查询参数不合法，通常是 `run_id`、分页参数格式错误。
- `429`：上传接收槽、重型请求槽或审核队列繁忙。读取 `Retry-After` 后再重试，不要立即循环请求。
- `500`：后端异常，展示失败状态并保留 `X-Request-ID` 或响应中的请求标识供排查。
- `503`：后台审核服务暂不可用，通常应提示稍后提交，不要重复提交同一个文件。

成功响应也要检查业务状态。HTTP `200` 只表示接口请求成功，不代表审核通过；审核结论要读取 `run.status` 或 `review_status`。

审核详情、原始报告、进度时间线、人工确认及文件处理共用独立重请求池，默认同时执行 2 个；详情/原始报告/进度查询允许最多 8 个等待者短暂等待 1 秒，超时或满额返回 `429 HEAVY_REQUEST_BUSY`。列表、任务轮询和同名查询不占此池。项目 Axios 封装只对 GET 的该错误按 `Retry-After` 自动重试一次，取消信号同时中止等待；本节 fetch 示例由调用方自行实现同等策略。POST/PUT 不自动重试。切换系统、轮次、筛选条件或离开页面时取消旧 GET，仍须校验响应对应当前选择，避免旧数据覆盖新页面；上传必须使用独立控制器，页面切换不取消上传。

## 2. 页面初始化与系统列表

推荐页面进入时按以下顺序调用：

1. `GET /api/systems`：获取系统列表；它也可以作为前端代理可用性的检查。
2. 用户进入系统详情后，使用列表中的 `latest_run_id` 固定当前轮次。
3. 并行读取系统轮次、提取台账、进度；审核详情需要已知 `run_id` 后再读取。

后端健康检查实际是 `GET /`，不是前端代理下的 `GET /api/`。它适合部署探针或服务端检查；浏览器页面不应把前端首页的 `/` 当作后端健康接口。

```ts
type System = {
  id: number;
  system_name: string;
  display_name: string;
  domain: "B" | "M" | "S" | string;
  review_domain: "B" | "M" | "S" | "S-OS" | string;
  system_type: "应用系统" | "OS纳管";
  review_domains: string[];
  business_domains: string[];
  system_types: string[];
  latest_runs_by_domain: Record<string, number>;
  overall_status: "passed" | "failed" | null;
  overall_score: number | null;
  latest_run_id: number | null;
  latest_status: "passed" | "failed" | null;
  latest_score: number | null;
  run_count: number;
};

const systems = await apiJson<{ items: System[] }>("/systems");
```

系统名称展示优先使用 `display_name`。它可能是用户修改后的别名；不要使用审核报告里的历史 `system_name` 覆盖系统列表名称。

`domain` 是业务域，S-OS 的业务域为 S、类型为 OS纳管。系统可同时属于多个域，胶囊使用集合字段；选择器使用 `review_domain`。B/M 材料相同，域由上传指定。列表筛选查询任一所属域，整体成绩与状态读 `overall_*`；原 `latest_*` 只代表最近单轮。

## 3. 投递新材料、完整审核与复审

### 大文件异步上传（推荐）

前端先 POST 创建上传会话，再 PUT 上传原始 ZIP 二进制。服务器通常返回 `202` 和已入队的审核任务。如果校验发现旧版 Office 文件，服务器返回 `200` 和待确认会话，等待用户选择继续或重新上传。PUT 请求体是原始 ZIP，服务端按约 1 MiB 分块写盘。响应丢失时先 GET 上传会话。有 `review_task_id` 时恢复任务轮询，处于 `awaiting_confirmation` 时恢复文件清单。

`new_full` 提交名称、域、负责人；`existing_full` 提交系统 ID 与域，新增域不传基准，更新已有域必须传该域最新 `base_run_id`。`recheck` 传系统 ID、该域最新基准与域，只复审该域。全部域历史保留，不再切换或删除原域。任务 `material_domain_action` 表示 new_system/add_domain/update_domain，域切换的 changed 字段不用于新界面。任务、轮次新增 `domain_run_no`，全局 `run_no` 继续递增。

### 上传前名称与同名选择

1. 在上传前输入系统名称（1～200 字），选择审核类别。可在输入停止 350 ms 后调用 `GET /api/systems/name-conflicts?system_name=...`，取消旧请求或丢弃过期响应。
2. `items` 为空则按 `new_full`；若同名展示候选 `display_name`、所属域和类型。选择后转成 `existing_full`，用候选 `id` 和 `latest_runs_by_domain[所选域]`（不存在则省略基准），负责人沿用该系统。
3. 用户要新建时修改名称并重新查询；禁止同名独立创建。ZIP 目录识别名不再覆盖显式名称，两个不同登记名可以使用相同 ZIP。
4. 创建/入队仍可能返回 `409 REVIEW_SYSTEM_NAME_CONFLICT`，候选在 `detail.context.candidates`，需重新让用户选择或改名；`409 REVIEW_SYSTEM_NAME_BUSY` 表示已有同名上传/任务占用，可等待、取消原上传或改名。预查不预留名称。
5. 上传进行中冻结 `system_id/base_run_id/system_name/domain`，切换页面不能改变目标。恢复时保留 `requested_system_name` 和 `requested_review_domain`；基准过期后重新查询所选材料域的最新轮次。

```ts
const { items } = await apiJson<{ items: (System & { latest_run_no: number })[] }>(
  `/systems/name-conflicts?system_name=${encodeURIComponent(name.trim())}`,
);
// UI 明确选择候选后：existing_full + candidate.id + domain。
// 更新已有域时 base_run_id = candidate.latest_runs_by_domain[domain]；新增域省略。
// 无候选：new_full + system_name + domain + contacts。
```

默认同时接收 2 个内容流，上传 ZIP 最大 200 MiB，审核排队最多 20 个。入队前仅检查 ZIP 格式与元数据：最多 5000 个条目、单条目声明解压大小最多 100 MiB、总声明解压大小最多 500 MiB，拒绝越界路径和加密条目；不进行全量解压或 CRC 校验，完整处理交给审核 worker。

```ts
type UploadSession = {
  id: string;
  status: "created" | "uploading" | "validating" | "awaiting_confirmation" | "review_queued" | "failed" | "cancelled";
  file_size: number;
  received_bytes: number;
  progress: number;
  review_task_id: number | null;
  legacy_office_files?: string[];
  can_continue?: boolean;
  requested_system_name: string | null;
  requested_domain: "B" | "M" | "S" | null;
  requested_review_domain: "B" | "M" | "S" | "S-OS" | null;
  previous_domain: "B" | "M" | "S" | null;
  previous_review_domain: "B" | "M" | "S" | "S-OS" | null;
  domain_changed: boolean;
  review_domain_changed: boolean;
  error_code: string | null;
  error_message: string | null;
};

async function createReviewUpload(
  file: File,
  options: {
    taskType: "new_full" | "existing_full" | "recheck";
    systemId?: number;
    baseRunId?: number;
    contacts?: object[];
    systemName?: string;
    reviewDomain?: "B" | "M" | "S" | "S-OS";
  },
) {
  const { taskType, systemId = null, baseRunId = null, contacts = [], systemName, reviewDomain } = options;
  return apiJson<{ upload: UploadSession }>("/review-uploads", {
    method: "POST",
    body: JSON.stringify({
      task_type: taskType,
      system_id: systemId,
      base_run_id: baseRunId,
      file_name: file.name,
      file_size: file.size,
      contacts: taskType === "new_full" ? contacts : [],
      system_name: taskType === "new_full" ? systemName : undefined,
      domain: reviewDomain,
    }),
  });
}

async function uploadReviewZip(uploadId: string, file: File, signal?: AbortSignal) {
  const response = await fetch(`/api/review-uploads/${encodeURIComponent(uploadId)}/content`, {
    method: "PUT",
    headers: { "Content-Type": "application/zip" },
    body: file,
    signal,
  });
  if (!response.ok) {
    const detail = await parseError(response);
    throw new ApiError(response.status, detail);
  }
  const result = await response.json() as {
    upload: UploadSession;
    task?: ReviewTask;
    warning?: { code: string; message: string };
  };
  return result;
}
```

上传进度使用现有 Axios/XHR。进度到 100% 时显示「正在校验材料」，并等待服务端会话状态。收到 `202` 和 `task.id` 后显示「审核已排队」。浏览器自行管理 `Content-Length`。

```ts
async function uploadWithAxios(uploadId: string, file: File, onProgress: (percent: number) => void, signal?: AbortSignal) {
  const response = await axios.put(`/api/review-uploads/${encodeURIComponent(uploadId)}/content`, file, {
    headers: { "Content-Type": "application/zip" },
    signal,
    onUploadProgress: (event) => {
      const total = event.total || file.size;
      onProgress(Math.min(100, Math.round((event.loaded * 100) / total)));
    },
  });
  return response.data as { upload: UploadSession; task?: ReviewTask; warning?: unknown };
}
```

收到 `202` 后用 `task.id` 轮询。已入队后的 `REVIEW_TASK_MANAGER_UNAVAILABLE` 和 `REVIEW_TASK_MANAGER_WAKE_FAILED` 是任务唤醒警告，调用方可以继续轮询。上传失败时优先展示 `detail.message`。常见错误包括 `400 REVIEW_UPLOAD_SIZE_MISMATCH`、`400 REVIEW_UPLOAD_ARCHIVE_INVALID`、同一系统已有活动任务或基准过期的 `409`、超出大小限制的 `413`，以及上传槽或审核队列繁忙的 `429`。

收到 `200` 和 `upload.status=awaiting_confirmation` 时，列出 `upload.legacy_office_files` 中 ZIP 内的相对路径。用户选择继续时调用 `POST /api/review-uploads/{upload_id}/confirm`，无需请求体。确认成功或重试已确认会话返回 `202` 和同一个任务。若 `upload.can_continue=false`，只提供「修改后重新上传」。若确认遇到 `429`，清单和 ZIP 仍可继续使用。旧版单请求上传遇到旧格式文件时返回 `409 REVIEW_UPLOAD_CONFIRMATION_REQUIRED`，清单在 `detail.context.legacy_office_files`。

取消时先 DELETE，服务器返回 `200` 和 `status: cancelled` 后再 abort 控制器并显示取消成功。可取消 `created`、`uploading`、`validating`、`awaiting_confirmation`，以及 `failed` 且错误码为 `UPLOAD_CLIENT_DISCONNECTED` 的会话，重复取消幂等。其他失败状态和已入队会话返回 `409`。已入队时查询会话和任务并恢复轮询。

```ts
async function cancelReviewUpload(uploadId: string, controller: AbortController) {
  try {
    const result = await apiJson<{ upload: UploadSession }>(`/review-uploads/${encodeURIComponent(uploadId)}`, {
      method: "DELETE",
    });
    if (result.upload.status !== "cancelled") throw new Error("服务端未确认取消。");
    controller.abort();
    return result;
  } catch (error) {
    if (error instanceof ApiError && error.status === 409) {
      const { upload } = await apiJson<{ upload: UploadSession }>(`/review-uploads/${encodeURIComponent(uploadId)}`);
      if (upload.review_task_id !== null) {
        const { task } = await apiJson<{ task: ReviewTask }>(`/review-tasks/${upload.review_task_id}`);
        return { upload, task };
      }
    }
    throw error;
  }
}
```

调用方收到 `task` 时恢复任务视图和轮询，只有 `upload.status === "cancelled"` 才显示已取消。若取消 DELETE 自身出错，保留当前状态并查询服务端，不因点击按钮或 abort 就宣称取消成功。

POST 创建会话尚未返回时，记录取消意图，等待创建结果取得 ID 再 DELETE，不中止创建请求或开始内容 PUT。调用流程示例（`file`、`contacts`、`onProgress` 来自当前弹窗）：

```ts
const controller = new AbortController();
let cancelRequested = false;
let cancellation: ReturnType<typeof cancelReviewUpload> | undefined;
const creation = createReviewUpload(file, { taskType: "new_full", contacts });

async function cancelCurrentUpload() {
  cancelRequested = true;
  cancellation ??= creation.then(({ upload }) => cancelReviewUpload(upload.id, controller));
  return cancellation;
}

async function sendCurrentUpload() {
  const { upload } = await creation;
  if (cancelRequested) return cancelCurrentUpload();
  return uploadWithAxios(upload.id, file, onProgress, controller.signal);
}
```

取消按钮绑定 `cancelCurrentUpload`，提交路径等待 `sendCurrentUpload`；界面根据返回的会话/任务状态更新。上传请求在取消期间被中止或返回冲突时，应等待正在进行的 DELETE 结果，避免同时显示失败和已取消。

`GET /api/review-uploads/{upload_id}` 可在页面刷新后恢复会话状态和待确认清单。已结束传输的会话通过确认或取消处理。服务启动时，遗留的 `created`、`uploading`、`validating` 会话记为 `failed/UPLOAD_INTERRUPTED`，并清理暂存文件。完整落盘的 `awaiting_confirmation` 会话可在期限内恢复。超时会话记为 `failed/UPLOAD_SESSION_EXPIRED`。`review_queued` 的任务关联保留，审核重启流程仍会将中断的 `queued` 或 `running` 任务标为 `failed/REVIEW_TASK_INTERRUPTED`。

### Legacy multipart：新系统完整审核

新系统至少需要一个负责人。`contacts_json` 必须是 JSON 字符串，而不是直接传数组。

```ts
async function submitNewReview(file: File, contacts: object[]) {
  const form = new FormData();
  form.append("file", file, file.name);
  form.append("contacts_json", JSON.stringify(contacts));
  return apiJson<{ task: ReviewTask }>("/review/full", {
    method: "POST",
    body: form,
  });
}
```

### Legacy multipart：已有系统完整审核

```ts
async function submitFullReview(systemId: number, file: File) {
  const form = new FormData();
  form.append("file", file, file.name);
  return apiJson<{ task: ReviewTask }>(`/systems/${systemId}/review/full`, {
    method: "POST",
    body: form,
  });
}
```

### Legacy multipart：复审

仅 legacy multipart 复审以服务端收到请求时的最新轮次为基准，不传 `base_run_id`，只复审上一轮未通过项。新前端上传会话必须在 JSON 中提交该系统最新的 `base_run_id`，不能沿用下面的 legacy 示例。

```ts
async function submitRecheck(systemId: number, file: File) {
  const form = new FormData();
  form.append("file", file, file.name);
  return apiJson<
    { status: "passed"; latest_run_id: number; message: string }
    | { task: ReviewTask }
  >(`/systems/${systemId}/recheck`, { method: "POST", body: form });
}
```

返回 `status: "passed"` 表示当前系统已通过，不会创建任务；返回 `task` 才需要轮询。

### 审核任务轮询

提交接口返回 HTTP `202`。保存 `task.id`，每 2 至 5 秒请求一次；任务进入 `succeeded` 或 `failed` 后停止轮询。不要同时轮询同一个任务的多个定时器。

```ts
type ReviewTask = {
  id: number;
  task_type: "new_full" | "existing_full" | "recheck";
  status: "queued" | "running" | "succeeded" | "failed";
  system_id: number | null;
  review_run_id: number | null;
  run_no: number | null;
  average_score: number | null;
  warning_count: number | null;
  review_status: "passed" | "failed" | null;
  error_code: string | null;
  error_message: string | null;
  phase: string | null;
  phase_label: string | null;
  current_file: string | null;
  completed_files: number | null;
  total_files: number | null;
  completed_items: number | null;
  total_items: number | null;
  last_progress_at: string | null;
  heartbeat_at: string | null;
};

async function waitForReview(taskId: number): Promise<ReviewTask> {
  for (;;) {
    const { task } = await apiJson<{ task: ReviewTask }>(`/review-tasks/${taskId}`);
    if (task.status === "succeeded" || task.status === "failed") return task;
    await new Promise((resolve) => setTimeout(resolve, 3000));
  }
}
```

展示进度时使用 `phase_label` 和计数，不要把计数计算成整轮百分比。`heartbeat_at` 只表示工作进程仍在刷新心跳，不承诺剩余时间。

也可以使用 `GET /api/review-tasks?active=true` 查看活动任务，或使用 `GET /api/review-tasks?recent=true&limit=20` 查看最近任务。详情页应优先使用单任务接口。

## 4. 审核结果页面

任务成功后按下面顺序读取：

```ts
const task = await waitForReview(taskId);
if (task.status === "failed") {
  showError(task.error_message ?? task.error_code ?? "审核失败");
  return;
}

const systemId = task.system_id!;
const runId = task.review_run_id!;
const [{ run, items, report }, extraction, timeline] = await Promise.all([
  apiJson<{ run: Run; items: ReviewItem[]; report: Report }>(`/review-runs/${runId}`),
  apiJson<ExtractionResponse>(`/systems/${systemId}/extractions?run_id=${runId}`),
  apiJson<MilestoneResponse>(`/systems/${systemId}/milestones?limit=1&offset=0`),
]);
```

- `run.status === "passed"` 才展示审核通过；`failed` 展示未通过。
- `items` 是结构化检查项，`report.check_results[].review_item_id` 可关联证据。
- `GET /api/review-runs/{run_id}/raw` 仅供原始报告或复审调试页面，不建议普通详情页加载。
- `GET /api/systems/{system_id}/runs` 用于审核历史卡片，`id` 是 `run_id`，`run_no` 只是显示的轮次编号。

## 5. 标准清单提取台账

```ts
type Sheet = {
  name: string;
  headers: (string | null)[];
  rows: { row_number: number; values: unknown[] }[];
};

type WorkbookSnapshot = {
  status: "ready" | "inherited" | "stale" | "missing" | "failed" | "ambiguous";
  source_run_id: number | null;
  source_file: string | null;
  sheets: Sheet[];
  changes: {
    status: string;
    from_run_id: number | null;
    added: string[];
    removed: string[];
    changed: string[];
  };
  error: { code?: string; message?: string } | null;
};

type ExtractionResponse = {
  system_id: number;
  review_run_id: number;
  run_no: number;
  workbooks: {
    interfaces?: WorkbookSnapshot;
    assets?: WorkbookSnapshot & { summary?: AssetSummary };
    k8s?: WorkbookSnapshot;
    devices?: WorkbookSnapshot;
    accounts?: WorkbookSnapshot;
  };
};

const extraction = await apiJson<ExtractionResponse>(
  `/systems/${systemId}/extractions?run_id=${runId}`,
);
```

大台账页面应优先使用元数据和分页接口，避免一次加载全部行：

```ts
const metadata = await apiJson<ExtractionResponse>(
  `/systems/${systemId}/extractions/metadata?run_id=${runId}`,
);
const page = await apiJson<{ headers: (string | null)[]; rows: Sheet['rows']; total: number; row_count: number }>(
  `/systems/${systemId}/extractions/rows?run_id=${runId}&workbook_type=assets&sheet_name=${encodeURIComponent(sheetName)}&offset=0&limit=100&q=${encodeURIComponent(query)}`,
);
const summary = await apiJson(`/systems/${systemId}/extractions/assets-summary?run_id=${runId}`);
```

`metadata` 仅返回工作表名称、表头和行数；`rows` 的 `limit` 最大为 200，服务端搜索全部单元格后分页；`assets-summary` 只返回资产概述状态和文本。原 `/extractions` 全量接口保留给外部调用方，但页面首屏应使用上述轻量接口。

按域渲染：

- BM/S：渲染 `interfaces` 和 `assets`；两域都只在响应中存在 `k8s` 时才渲染 K8S。BM 来源为 `8.资产配置管理/8.2 容器K8S资产表.xlsx`，S 来源为 `5.资产配置管理/5.2 容器K8S资产表.xlsx`。元数据、分页行、XLSX 导出及监控命令接口沿用现有调用方式。
- OS：渲染 `devices` 和 `accounts`。
- 不要因为某个可选工作簿键不存在而显示解析失败；K8S 缺失表示材料没有提交该可选表。
- `status` 为 `ready`、`inherited`、`stale` 时可以渲染 `sheets`；`missing`、`failed`、`ambiguous` 时显示状态和 `error`。
- 表格列必须用 `headers` 动态生成，单元格使用相同下标读取 `row.values[index]`；不能写死列顺序。
- OS 账号接口已删除密码列，前端不要预留或尝试恢复密码列。
- 不要把 `changes.added/removed/changed` 当作行级变化；它们只表示工作表级变化。

资产摘要异步生成。读取 `workbooks.assets.summary.status`：`pending`/`generating` 显示生成中，`ready` 展示 `summary.text` 并保留换行，`failed` 展示错误并允许重试。

```ts
async function retryAssetSummary(systemId: number, runId: number) {
  return apiJson<{ status: string; system_id: number; review_run_id: number }>(
    `/systems/${systemId}/runs/${runId}/extractions/assets-summary/retry`,
    { method: "POST" },
  );
}
```

## 6. 监控命令参考

监控命令接口只生成参考命令，不执行命令，不调用 AI，不拨测目标。

```ts
const monitor = await apiJson<MonitorResponse>(
  `/systems/${systemId}/monitor-commands?run_id=${runId}`,
);
```

前端将 `categories` 按类别展示。每个 `item` 至少使用以下字段：`item_id`、`title`、`monitor_service_name`、`ip_list`、`alarm_level`、`check_interval_seconds`、`expected_business_impact`、`readiness`、`missing_parameters`、`commands.bash`、`commands.powershell`。

`commands.bash.execution_label` 和 `commands.powershell.execution_label` 直接展示：

- `适用于本机`：在被监控主机自身执行。
- `适用于所有机器`：由其他监控主机检查我方主机。
- `适用于所有机器（需配置集群访问权限）`：需要 K8S 访问配置。

`ready` 只表示参数完整，不能表示目标存活。`template` 需要用户补齐参数；命令生成接口不会执行命令。

### 日志更新检测（monitor-commands-v3）

原 JSON/XLSX 路由及 `run_id/review_domain` 参数不变，`middleware_business.items` 中每条中间件登记增加 `check_type=log_recently_updated`，无需前端发起新请求，也不增加类别。

- 展示名使用 `title/monitor_service_name`；如前端维护检查类型字典，请添加 `log_recently_updated: 日志更新检测`，参数字典添加 `log_path: 日志文件`、`max_idle_minutes: 允许未更新时长（分钟）`，目标字典添加 `log_path: 日志文件`。这是字段文案适配，不要求布局变化。
- 仍展示后端给出的 `commands.*.execution_label`、`missing_parameters` 和 `warnings`。日志项始终需人工填写 `__FILL_MAX_IDLE_MINUTES__`；文件缺失/仅目录时还需填写 `__FILL_LOG_FILE__`。不要把阈值代填为检测间隔，或从目录猜文件名；Linux/Windows 路径不自动互译。
- 告警参考为 4 级、300 秒，即使 `output.type=status` 也不能自行改为 5 级/120 秒，应直接使用后端值。阈值是允许日志不更新的分钟数，不是检测间隔。
- 此项仅为“日志更新检测”，不展示成“应用卡死检测”。`LOG_ACTIVITY_NOT_HEALTH` 提醒低频业务、日志切割等误报可能。命令只生成不执行；下载接口已自动包含新项，不需前端拼表。
- 历史轮次读取同样会生成新项，原快照不改动，不需触发审核或摘要重生成。

下载监控 Excel：

```ts
await download(`/systems/${systemId}/monitor-commands.xlsx?run_id=${runId}`);
```

## 7. 交维进度与 AI 说明

交维时间线页面使用 `GET /api/milestones?view=feed&limit=30`。系统视图使用 `/api/systems/{id}/milestones`，参数相同。响应包含 `items`、匹配条数 `total`、`has_more` 和 `next_cursor`。继续加载时携带游标与原筛选。游标失效返回 `400`，页面重新读首屏。默认请求仍返回原有完整列表。

`view=feed` 的全局搜索先按审核状态选出最近最多 1,000 条候选，再应用材料域与 `q`。`stats.total` 是未筛选总数，其他统计来自未筛选的最近窗口，`stats.window_size` 是该窗口实际包含的事件数。系统模式另包含 `current`、`current_by_domain` 和 `summary_text`。

查看 `has_details` 为 `true` 的事件时，调用 `GET /api/milestones/events/{event_id}` 获取一个完整事件。系统视图可以加 `system_id` 约束归属。更新已显示的事件时，对原列表地址传 `view=feed` 和最多 30 个 `event_id`，沿用原筛选并省去游标。响应里的 `removed_event_ids` 只包含本次显式查询却已删除、移出筛选或换了 ID 的记录。任务生成轮次后，用 `task_id` 把原任务事件换成返回的轮次事件。

只读取审核报告时可用 `GET /api/review-runs/{run_id}?view=compact`。它返回 `run` 与 `report`，报告中的检查项仍带 `review_item_id`。省略 `view` 仍返回原响应中的 `items`。

```ts
type MilestoneQuery = {
  limit?: number;
  offset?: number;
  processing_status?: "queued" | "running" | "succeeded" | "failed";
  status?: "passed" | "failed";
  summary_status?: "pending" | "generating" | "ready" | "failed";
};

const timeline = await apiJson<MilestoneResponse>(
  `/milestones?limit=50&offset=0`,
);
const systemTimeline = await apiJson<MilestoneResponse>(
  `/systems/${systemId}/milestones?limit=50&offset=0`,
);
```

`summary_text` 已经按四段返回，前端保留换行显示，不要再次拼接或压缩成一段：

1. 当前材料
2. 已通过项
3. 未通过项
4. 整改要求

`summary_status` 为 `pending` 或 `generating` 时显示生成中；为 `failed` 时可提供“重新生成”按钮：

```ts
await apiJson(`/review-runs/${runId}/milestone-summary/retry`, {
  method: "POST",
});
```

该接口返回 `202`，随后继续读取系统进度接口，直到摘要状态为 `ready` 或 `failed`。AI 说明不能修改结构化审核结论。

## 8. 负责人

可复用负责人列表和系统负责人是两套数据。

```ts
const reusable = await apiJson<{ items: Contact[]; total: number }>(
  "/address-book/contacts?enabled=true&limit=200",
);

const current = await apiJson<{ items: Contact[] }>(
  `/systems/${systemId}/contacts`,
);

await apiJson(`/systems/${systemId}/contacts`, {
  method: "PUT",
  body: JSON.stringify({ contacts: current.items }),
});
```

新建、修改和删除可复用负责人：

```ts
await apiJson<Contact>("/address-book/contacts", {
  method: "POST",
  body: JSON.stringify({
    name: "张三", email: "ops@example.com",
    phone: "", enabled: true,
  }),
});
await apiJson<Contact>(`/address-book/contacts/${contactId}`, {
  method: "PUT",
  body: JSON.stringify({
    name: "张三", email: "ops@example.com",
    phone: "", enabled: true,
  }),
});
await fetch(`${API_PREFIX}/address-book/contacts/${contactId}`, { method: "DELETE" });
```

负责人邮箱必须合法且不重复。新系统上传会话使用负责人对象的可编辑字段组装 JSON `contacts` 数组，不传列表 `id` 或时间字段；仅 legacy multipart 使用 `contacts_json` 字符串。

## 9. 报告、证据与文件下载

### 报告与证据

```ts
const evidence = await apiJson<EvidenceResponse>(
  `/review-runs/${runId}/items/${itemId}/evidence`,
);
const preview = await apiBlob(
  `/review-runs/${runId}/items/${itemId}/evidence/${encodeURIComponent(evidenceId)}/preview.pdf`,
);
```

抽屉显示检查项所属系统轮次 `run_no` 和每条证据的来源轮次 `evidence_run_no`。缺少轮次时显示“未记录”。用 `evidence_run_id` 与 `run_id` 判断本轮或历史轮次，预览请求始终使用检查项的 `run_id`。切换检查项时一起清空旧轮次与证据。

预览成功返回 `200 application/pdf`。`X-Evidence-Preview-Status` 为 `ready` 时可以定位高亮，`evidence_not_found` 和 `scanned_pdf_unsupported` 时仍可阅读 PDF。客户端遇到空文件或非 PDF 内容类型时显示错误并保留报告摘录。

打开「源文件」先加载「审核证据」，自动执行第一条可用的「原生格式展示」。仅当证据列表成功返回且没有可预览项，才自动读取同级 `/materials` 并选择第一份可预览文件。手动切换优先。自动转换失败时保留重试入口，不继续尝试下一份文件，也不自动请求正文。

「全部材料」使用清单返回的 `mat_` 标识调用 `/materials/{material_id}/preview.pdf`、`/markdown`、`/comparison`。行内 `can_compare` 决定是否显示对比按钮。材料的 `ready` 预览没有原句高亮，只有匹配坐标非空时才显示定位操作。材料正文和对比响应的 `evidence_id` 为该材料标识。

列表中仅 `markdown_status=available` 显示「md 格式展示」。证据使用检查项所属的 `run_id`、`item_id` 和证据 ID 请求 `GET /api/review-runs/{run_id}/items/{item_id}/evidence/{evidence_id}/markdown`。收到后比对请求标识和来源轮次，按文本排版标题、列表与表格，不执行 HTML，不加载外部图片。查找与下载复用当前正文，不再次发请求。旧接口或部署关闭时隐藏入口。切换模式、证据或关闭抽屉时取消旧请求并释放正文。

复审证据列表顶层 `can_compare=true` 且行内支持阅读时提供「对比材料」。按原请求三元组调用同路径的 `/comparison`，核对原句来源，区分复审基准和基准材料实际来源。行差异按文本显示，下载复用同一响应。切回正文、预览或关闭抽屉时取消对比，忽略晚到响应。

预览接口的错误正文也是 Blob：`fetchEvidencePreview` 会先把 JSON `detail` 解码出来，再交给统一错误入口，页面才能读到稳定错误码；不要把 Blob 正文当二进制丢弃或假定错误是纯文本。错误码为 `processing_timeout`（文件处理超时）、`service_unavailable`/`service_configuration_error`（文档服务暂不可用/配置异常）、`service_response_invalid`/`preview_worker_failed`（服务响应异常/预览进程失败）、`source_ambiguous`/`source_missing`/`archive_missing`/`unsupported_format`/`conversion_failed` 等，可附 32 位 `detail.request_id`。排查日志时注意平台与文档服务的请求标识是两个不同的值：平台看 `x-request-id`，文档服务看 `detail.request_id`，二者同时存在时应分别展示。

对平台的 `429 HEAVY_REQUEST_BUSY`，客户端依据 `Retry-After` 等待后自动重试一次。最终仍为 `429` 时展示等待提示和手动重试按钮。`503 service_unavailable`、网络异常或传输超时也可手动重试。文件处理超时（`processing_timeout`）时提示检查文件或调整处理时限，配置或响应异常时提示联系管理员。切换证据、检查项或轮次，以及关闭或卸载抽屉时，客户端取消在途请求并释放旧 PDF，仅接受当前 `(run_id, item_id, evidence_id)` 的响应。

下载审核报告和提取台账：

```ts
await download(`/review-runs/${runId}/report.pdf`);
await download(`/review-runs/${runId}/report.xlsx`);
await download(`/systems/${systemId}/extractions.xlsx?run_id=${runId}`);
```

下载函数应优先使用 `Content-Disposition` 中的服务端文件名：

```ts
function filenameFromDisposition(header: string | null): string | null {
  const match = header?.match(/filename\*=UTF-8''([^;]+)|filename="?([^";]+)"?/i);
  return match ? decodeURIComponent(match[1] ?? match[2]) : null;
}

async function download(path: string) {
  const response = await apiBlob(path);
  const blob = await response.blob();
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = filenameFromDisposition(response.headers.get("Content-Disposition")) ?? "download";
  link.click();
  URL.revokeObjectURL(url);
}
```

当下载接口返回 `422 XLSX_EXPORT_LIMIT_EXCEEDED` 时，`blob` 实际是 JSON 错误，统一下载函数必须先判断 `response.ok`，不要直接保存为 xlsx。

### 材料模板下载

```ts
const templates = await apiJson<{ id: string; name: string; filename: string }[]>(
  "/material-templates",
);
// 下载：/api/material-templates/{id}/download
```

可用模板由服务器实际文件决定，前端不要写死不存在的模板。当前 ID 包括 `container-v1.2`、`s-container-v2.1`、`bm-v2.1`、`s-v2.1`、`os-v1`。`container-v1.2` 保持兼容，名称改为“BM域容器模板”，文件改为 `统一运维纳管文档_BM域_容器_V1.2.zip`；新增 `s-container-v2.1` 为“S域容器模板”，文件为 `统一运维纳管文档_S域_容器_V2.1.zip`。OS 不提供容器模板。

## 10. 系统维护操作

```ts
// 修改展示名称；空字符串表示清除别名
await apiJson(`/systems/${systemId}/alias`, {
  method: "PUT",
  body: JSON.stringify({ alias: "新的展示名称" }),
});

// 人工确认所选材料域通过；无请求体，不支持 all
await apiJson(`/systems/${systemId}/force-pass?review_domain=${chosenDomain}`, { method: "POST" });
```

人工确认通过只为所选域创建新的审核轮次并异步生成进度说明，其他域结论不变。不传域仅兼容最近单轮，新页面应显式指定域。成功后刷新系统列表、审核历史、整体汇总和交维进度，不要只更新当前卡片状态。

## 11. 前端页面到接口的对应关系

| 页面或组件 | 首次加载 | 用户操作 | 操作后刷新 |
|---|---|---|---|
| 系统登记簿 | `GET /api/systems` | 修改名称：`PUT /api/systems/{id}/alias` | 系统列表、当前系统名称 |
| 投递纳管材料 | `GET /api/address-book/contacts?enabled=true`、`GET /api/material-templates`，从系统 `latest_runs_by_domain` 读取所选域基准 | `POST /api/review-uploads` 创建会话，`PUT /api/review-uploads/{uploadId}/content` 上传 ZIP，`GET` 或 `DELETE` 查询或取消会话 | `200` 展示待确认清单，需要时 POST 同一会话的 `/confirm`。收到 `202` 后轮询任务 |
| 审核任务 | `GET /api/review-tasks?active=true` | `GET /api/review-tasks/{taskId}` | 任务终态后跳转系统详情 |
| 系统详情/审核报告 | `GET /api/systems/{id}/review-summary?review_domain=all`、`review-items?review_domain=all`、`runs?review_domain=all`；历史单轮使用 `GET /api/review-runs/{runId}` | 按域/状态筛选检查项，证据、报告 PDF/XLSX、按域人工确认通过 | 系统列表、整体汇总、审核历史、进度 |
| 信息提取 | `GET /api/systems/{id}/extractions/metadata?review_domain=all`，再按需查询分页行和资产概述；历史单轮传 `run_id` | 按域筛选、资产摘要重试、提取 XLSX 下载 | 当前台账；摘要重试后轮询摘要状态 |
| 监控命令参考 | `GET /api/systems/{id}/monitor-commands?review_domain=all`；历史单轮传 `run_id` | 按域筛选、下载监控 XLSX | 无需重新审核 |
| 交维进度 | `GET /api/milestones` 或 `GET /api/systems/{id}/milestones` | 摘要失败时 `POST /api/review-runs/{runId}/milestone-summary/retry` | 轮询直到摘要终态 |
| 负责人 | `GET /api/address-book/contacts`、`GET /api/systems/{id}/contacts` | 新增/编辑负责人、替换系统负责人 | 当前负责人列表 |
| 系统设置 | `GET /api/settings` | 保存分组 `PATCH /api/settings/groups/{group}`；通用文档解析服务测试 `POST /api/settings/groups/document_tools/test`；重载 `.env` `POST /api/settings/reload-env`；历史 `GET /api/settings/history` | 分组版本、字段来源、部署模式与测试结果 |

### 系统设置页 · 通用文档解析服务

设置页（`/settings`）用 `GET /api/settings` 渲染六个分组。响应顶层 `deployment_mode` 标明部署模式（`compose`/`container`/`native`）：容器模式下「部署参数」分组的进程注入、前端容器与镜像构建字段带 `read_only:true` 和 `managed_by`，页面用 `managed_by` 标注实际来源，保留的后端 `source` 不能代表前端容器的运行值。只读项不进入草稿或待生效计数，提交（含混合批次）会被 `422` 与 `detail.fields` 整体拒绝；未注入的数据库池与超时字段照常保存。`document_tools` 分组现名「通用文档解析服务」，只包含服务接口地址和访问 Token（秘密字段，只回显配置状态）；本机工具字段已随 2026-12-12 切换删除，`ZIP_FILENAME_ENCODING` 移入「审核与任务」分组。后端完整契约见[后端接口清单](backend-api-inventory.md)与[运行设置接口与部署](runtime-settings.md)。

- 「文档服务连接测试」可测试当前草稿或已保存配置。测试来源默认「已保存设置」，请求 `POST /api/settings/groups/document_tools/test` 带 `probe:"document_service"`、`mode:"saved"`，此时请求可传空的 `changes: {}`；存在服务字段草稿时可选择「当前草稿」，请求改为 `mode:"draft"`、只含 `DOCUMENT_SERVICE_URL`/`DOCUMENT_SERVICE_TOKEN` 的 `changes`，并附 `group_version`、`effective_version`、`file_version` 三个版本字段。测试不保存任何修改，也不发送真实材料。
- 修改地址、Token 或其恢复动作会清除旧测试结果；载入新版本后同样清除。
- 使用分组顶部的「保存」提交已编辑的服务地址或 Token。保存成功后清除测试结果。ZIP 编码在「审核与任务」分组单独保存。
- 进程环境提供的字段只读，`.env` 中的 Token 仍绑定文件中的基址。仅切换 HTTP 和 HTTPS 且规范化主机、实际端口和路径均不变时，已配置的网页 Token 可以留空。草稿测试与保存只需提交地址变更，无需从服务端取回 Token。更换目标时提示输入新 Token 或成对恢复。
- 探针结果为 `{status,message,code?,request_id?}`；`status` 非 `ok` 时按对应状态提示（未配置、配置无效、无法连接、超时、鉴权被拒、依赖不可用、繁忙、协议不符）。上游 `401` 显示 `auth_failed`，管理员会话失效仍是平台自己的 `401`。
- 解析与 Office 预览以独立文档服务为唯一链路，页面不再提供本机工具检查；未配置或服务故障时按探针/预览错误提示处理，ZIP 文件名编码在「审核与任务」分组维护。

## 12. 不要调用的接口

- 不要调用 `POST /api/review`、`POST /api/test/pipeline`、`POST /api/test/raw`，它们是调试接口；生产默认关闭或不应被页面使用。
- 不要调用 `/api/handover-*`、`/api/review-runs/{id}/system-information-profile` 等已移除的通知记录、交维邮件草稿或系统信息档案接口。
- 不要将 `/api/review-runs/{runId}/raw` 当成普通详情接口；它主要用于复审排查。
- 不要在前端执行返回的监控命令；后端只负责生成参考命令。

## 13. 联调检查清单

当前页面上传交互：关闭弹窗或点击“后台上传”只收起窗口，上传继续进行，页面上方显示文件名、百分比和状态，可点击“查看上传”重新打开。只有“取消上传”按钮会请求取消会话。后台上传仅指页面仍打开时继续上传；刷新、关闭页面不能续传。

刷新或复制标签页后，先查询保存的会话：已入队则恢复任务跟踪，未完成则保留记录并提示用户确认是否取消，不自动 DELETE。`sessionStorage` 在复制标签页或存在 opener 时可能被复制，因此不能把其中的 ID 当作旧页面已经停止上传的证据。取消失败、查询失败以及关联任务读取失败都保留记录并提供重试入口；只有确认取消、明确失败、会话不存在或成功恢复任务跟踪后清理记录。`failed/UPLOAD_CLIENT_DISCONNECTED` 和 `failed/UPLOAD_SESSION_EXPIRED` 表示接收请求已经结束，临时文件已清理，可直接创建新会话重传，无需先 DELETE；后端仍允许显式取消该失败会话。弹窗提供“取消上次上传”入口，重新提交会等待正在执行的恢复查询，避免初次查询与重新提交互相抢占。

等待 429 重试时可立即取消等待；创建 POST 已发出时继续等待返回 ID 后取消。前端不写死文件大小上限，创建会话阶段即由后端检查 `file_size`，413 时尚未传输 ZIP 内容。会话查询、取消和任务查询请求设为 15 秒超时；普通 API 请求默认 30 秒，报告/清单下载和证据预览默认 300 秒，ZIP 内容上传最长 30 分钟，并由服务端连续无数据 120 秒的闲置超时兜底。上传代理会先向后端预留接收名额，收到 `429 UPLOAD_BUSY` 时不要开始发送 ZIP 内容。

- 页面只使用 `/api` 相对路径，检查开发服务器代理和生产静态服务代理是否正常。
- 新上传使用 JSON POST 创建会话，再 PUT 原始 ZIP（`Content-Type: application/zip`）；`FormData` 只用于 legacy multipart 兼容接口。
- 复审 JSON 提供该系统最新 `base_run_id`；基准过期刷新后重建会话，legacy multipart 才由服务端取得基准。
- 浏览器进度 100% 表示已发送。收到 `200 awaiting_confirmation` 后等待用户选择。收到 `202` 后继续读取任务状态及审核结果。
- DELETE 确认 `cancelled` 后再 abort；创建 POST 未完成时等待会话 ID 后 DELETE；取消 `409` 时 GET 上传会话和关联任务，已入队不能显示取消成功。
- 检查默认 2 个内容流、200 MiB ZIP、20 个排队任务，以及 ZIP 元数据的 5000 条目/100 MiB 单条目/500 MiB 总量限制和加密拒绝；入队前不做全量 CRC 校验。
- 重启后未完成会话为 `UPLOAD_INTERRUPTED`，遗留排队/运行审核任务为 `REVIEW_TASK_INTERRUPTED`；查询失败原因后重新提交，不显示自动恢复执行。
- 任务终态后使用 `review_run_id`，不要把 `run_no` 当成接口参数。
- 读取台账时按 `headers` 动态映射列，正确处理可选的 `k8s` 和 OS 域。
- 摘要和进度正文按换行显示，等待异步 AI 状态，不阻塞台账展示。
- 下载先判断 `response.ok`，再读取 `blob` 和 `Content-Disposition`。
- 429 按 `Retry-After` 延迟重试；不要并发提交同一份材料。
- 生产联调完成后检查后端根路径 `/` 健康状态、上传、任务轮询、报告下载和历史轮次读取；不要把前端首页或 `/api/` 当作后端健康接口。
# 2026-10-26：重新完整审核支持显式切换域

后端已新增 `material_domain_action`、`source_review_domain`、`source_base_run_id`；前端本次未改。已有域更新、新增域材料与切换域不能混用，切换成功删除源域历史；必须上传目标域完整材料。JSON 上传会话和 multipart 完整审核均支持。

完整接入步骤、请求/返回示例、错误码、刷新范围及完整审核项数说明见 [域材料操作接口](review-domain-replacement-integration.md)。切换以 `task.status=succeeded && domain_switch_applied=true` 判断，不能要求审核结论通过，也不能把全局最新轮次当成所选源/目标域基准。
