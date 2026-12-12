# Word / Excel 转换进程清理修复

> 历史记录。自平台数据库版本 `20261212_02` 对应的发布起，平台已移除本机 Office 转换。当前故障排查请参阅[运行设置](runtime-settings.md)和[容器部署说明](../deploy/README.md)。

日期：2026-11-12。

## 故障证据

服务器提供的 `材料/log20261112.txt` 是 PowerShell 筛选日志后的文本，记录范围为 2026-11-03 至 2026-11-11，不能当作 11 月 12 日完整运行日志。

其中有 31 次 Word 转换启动，全部在 `identify_instance` 阶段报 `AttributeError`。54 条同类报错包含解析回退复用时重复记录，不能视为 54 个 Word 进程。另有 3 次 Excel 转换，其中 1 次超时。34 次 Office 启动中有 18 次未带 `REVIEW_TASK_ID`，部分来自资产文档索引。

旧实现先 `DispatchEx("Word.Application")`，再读取 `app.Hwnd` 登记 PID；Word 实例识别失败时，尚未写入进程身份，也未置为已托管，既不会调用 Quit，外层也无法定位该实例。初始化挂起时同样存在清理空窗。旧版 finished 日志在 finally 中输出，不代表转换成功或 Office 已退出。

日志和模拟测试能确认上述缺陷；日志本身没有服务器进程资源占用及 PID 快照，不能证明整机卡死的唯一原因，也不能确定每次启动都实际遗留一个进程。

## 修复实现

1. 从 Windows 的 Office App Paths 注册信息查找 WINWORD.EXE / EXCEL.EXE，兼容用户级、机器级及 32 / 64 位注册表视图。
2. 在临时目录生成只含空白内容的 DOCX / XLSX 引导文件，启动参数只携带引导文件，不携带上传的业务材料。
3. 用 `CreateProcess(CREATE_SUSPENDED)` 创建专用进程。先加入 `JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE` 的独立 Job，再核验可执行文件并记录 PID 和创建时间，最后恢复主线程。Job 分配或身份写入失败时不恢复启动，清理本次挂起进程。
4. Word 和 Excel 使用 `/x` 启动参数。通过本次 PID 下的 `_WwG` / `EXCEL7` 文档窗口获取原生对象，并再次核对窗口所属 PID；不使用全局活动实例或 `DispatchEx` 再激活一个未知实例。Word 读取文档 Window 的 Hwnd，不读取 Application.Hwnd。
5. 确认实例只打开本次引导文件后，关闭引导文件，只读打开源材料并转换。继续禁用材料宏、链接更新及提示，原件保持不变。
6. 正常路径关闭文档并退出应用，再结束本次 Job。初始化失败、COM 连接失败或转换工作进程被强杀时，Job 也负责清理专用 Office 进程；原有解析任务的外层 Job 继续约束整条进程树。
7. 外层保留 PID、创建时间和可执行文件三项核验清理，防止误操作复用的 PID。Job 清理与 PID 清理同时发生时，已退出进程按正常退出处理。

审核材料解析和资产文档索引都使用同一套转换器，无需分别调整接口。已有健康的原生 DOCX / XLSX 解析仍使用原解析器。

Windows 原生对象窗口说明参考 [Microsoft：AccessibleObjectFromWindow](https://learn.microsoft.com/en-us/windows/win32/api/oleacc/nf-oleacc-accessibleobjectfromwindow)，启动参数参考 [Microsoft：Office 命令行开关](https://support.microsoft.com/en-us/office/lifecycle/command-line-switches-for-microsoft-office-products)。

## 日志判读

示例：

```text
office_conversion_finished task_id=... kind=word file=... outcome=succeeded cleanup=already_exited elapsed_ms=...
```

`outcome`：

- `succeeded`：转换工作进程正常退出，并生成目标文件。
- `failed`：工作进程返回错误、未生成文件或启动异常；详细错误继续包含 stage 和异常信息。
- `timeout`：超过 `OFFICE_AUTOMATION_TIMEOUT`。

`cleanup`：

- `already_exited`：登记的 Office 进程已退出。
- `terminated`：外层核验身份后结束了本次进程。
- `not_recorded`：没有可供核验的身份文件，例如在创建 Office 前就失败或工作进程立即超时；不能据此判断转换成功。
- `identity_mismatch`：PID 对应身份变化，拒绝清理并记录警告。
- `failed`：核验或清理异常，同时记录警告。

清理状态与转换结果分别记录。即使 Word 启动失败后成功清理，也仍返回转换失败并走原有解析回退。

## 验证

普通回归测试不启动真实 Office：

```powershell
.\localinstall\runtime\python\python.exe -B -X utf8 -m unittest discover -s .\backend\tests -p test_office_parsing.py
.\localinstall\runtime\python\python.exe -B -X utf8 -m unittest discover -s .\backend\tests -p test_structured_doc_parser.py
```

覆盖进程托管和登记先于恢复启动、Job 分配失败、身份文件写入失败、窗口识别异常、原生对象返回其他 PID、Quit 失败、启动失败、PID 复用、异常日志及原有文档解析回退。

真实测试需要已安装并授权 Word 和 Excel 的 Windows 登录会话，显式开启；会创建临时专用 Office 实例，结束后清理：

```powershell
$env:RUN_OFFICE_LIVE_TESTS = "1"
.\localinstall\runtime\python\python.exe -B -X utf8 -m unittest discover -s .\backend\tests -p test_office_process_live.py -v
Remove-Item Env:RUN_OFFICE_LIVE_TESTS
```

真实测试覆盖 Word / Excel 内容转换及退出、源文件打开失败、工作进程在 COM 连接前被强杀、已启动 Office 的转换超时、保留其他 Office 实例和文档、嵌套 Job 下的审核解析，以及没有审核任务编号的资产文档索引。

2026-11-12 本机验证：便携 Python 运行 39 项 Office / 结构化解析回归、8 项真实 Office 集成测试及 1 项资产文档索引回归，共 48 项全部通过。真实测试同时覆盖生成并重新读取 OLE 二进制 `.doc`，以及 Word / Excel 其他实例和文档保持不变。最终测试结束后未发现残留 WINWORD.EXE / EXCEL.EXE。`git diff --check` 通过。

本机测试不能代替 Windows Server 2016 上的安装、授权及登录会话验证。Office 未就绪仍可能报错或超时，但本次启动的进程已有托管和清理路径。

## 服务器增量更新

停止后端后同步以下两个运行文件，必须一起更新：

```text
backend/pipeline/office_worker.py
backend/pipeline/office_converter.py
```

需要保留验证工具和说明时，同时同步 `backend/tests/test_office_parsing.py`、`backend/tests/test_office_process_live.py`、本文档及 README。

本次不涉及数据库迁移、前端改动或新增依赖；沿用现有 pywin32、python-docx 和 openpyxl。保留服务器实际 `.env`。如果排查时将 `OFFICE_AUTOMATION_ENABLED=false`，部署修复并确认 Office 就绪后再恢复为 `true` 并重启后端。

修复不会扫描或批量结束旧版本遗留的 Word / Excel。历史残留应结合运行账号、启动时间和文件占用人工确认，避免结束人工打开且尚未保存的文档。
