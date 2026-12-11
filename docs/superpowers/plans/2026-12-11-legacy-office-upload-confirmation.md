# 上传旧版 Office 文件时确认预审 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** ZIP 上传完成后列出不参与预审的 `.doc` 和 `.xls` 文件，由用户决定继续预审或修改后重新上传。

**Architecture:** 在现有服务端 ZIP 校验中生成检查结果，带旧格式的上传停在 `awaiting_confirmation`，确认后复用当前排队事务。浏览器从同一上传资源恢复确认信息。审核在解压阶段过滤旧格式，归档仍使用原 ZIP。

**Tech Stack:** FastAPI、SQLAlchemy、Alembic、Vue 3。复用现有文件、事务和前端组件，无新增运行依赖。

**Spec:** [上传旧版 Office 文件时确认预审](../specs/2026-12-11-legacy-office-upload-confirmation-design.md)

## 全局约束

- 按校验后的 ZIP 相对路径显示文件，无需重新上传即可确认。
- 旧扩展名按大小写不敏感匹配，常规 ZIP 保持自动入队。
- 同一会话确认可重试。确认、取消和过期通过现有写事务串行化。
- 沿用 `UPLOAD_CREATED_TTL`，从进入待确认状态时起计算等待期限。

## 优先覆盖的边界

- 同名文件分处不同子目录，以及旧格式的 Office 临时文件。
- 文件全部为旧格式、可解析文件为空，以及扩展名以 `.doc` 命名的目录。
- 确认响应丢失或用户连续确认，且预审基准或队列容量同期变化。
- 页面刷新、后台上传和待确认会话超时后的恢复。
- 旧版单请求上传和审核解析的目录回退路径。

### 任务 1 · 服务端检查、会话状态和入队

**文件**

- `backend/pipeline/archive_handler.py` 提供 `is_legacy_office_file(name: str) -> bool`，解压新审核的 ZIP 时对文件调用该判断。
- `backend/db/models.py`、`backend/migrations/versions/20261211_01_review_upload_confirmation.py` 扩展 `ReviewUpload` 及其状态约束。新迁移接在 `20261203_03` 后，增加可空 `preflight_json` 字段。降级时将待确认会话转回旧版可回收的 `validating`，保留归档路径给旧版启动恢复清理，再恢复原状态约束。
- `backend/services/review_upload_service.py`、`backend/services/upload_expiry.py`、`backend/services/review_task_service.py`、`backend/services/system_identity.py` 更新待确认会话的状态转换、互斥检查、取消和超时清理，公共状态集合与模型同处。临时传输的重启恢复与已完成但待确认的会话使用各自的状态集合。
- `backend/review_task_router.py` 将检查结果接入现有内容上传、确认和旧版提交入口。
- `backend/services/asset_documents.py` 读取已确认轮次的上传标记，从归档 ZIP 建索引时同步排除该轮次跳过的文件。
- `backend/tests/test_review_uploads.py` 增加端到端状态测试，复用既有 SQLite 测试会话和假审核管理器。

**接口**

- `validate_zip_file(path: Path, expected_size: int) -> UploadPreflight` 返回 `legacy_office_files: list[str]` 和 `can_continue: bool`。检查沿用现有成员大小、路径、编码和临时文件规则。只有存在其他非空可预审文件时才允许跳过并继续。
- `stage_upload_confirmation(db, upload_id, source_file_path, actual_size, preflight)` 仅接受 `validating`，保存清单和 `can_continue`，把已落盘的 ZIP 交由待确认状态管理。
- `PUT /api/review-uploads/{id}/content` 的常规响应仍为 `202` 和任务。待确认响应为 `200`，包含 `upload.status=awaiting_confirmation`、`upload.legacy_office_files` 和 `upload.can_continue`。查询会话返回同样的元数据。
- `POST /api/review-uploads/{id}/confirm` 返回 `202` 和现有任务响应。同一个 ZIP 在确认前已归档到对应会话的最终文件名。确认用持久记录内的文件路径及大小，入队成功后清除会话的待清理路径。
- `DELETE` 取消待确认会话并清理 ZIP。旧版单请求入口在发现同样的旧格式文件时以 `409` 返回 `REVIEW_UPLOAD_CONFIRMATION_REQUIRED`、路径清单和改用上传会话的提示。

- [ ] 增加 `test_legacy_office_upload_waits_and_confirmation_is_idempotent`，用两个不同目录的旧格式文件、一个临时文件和一个现代格式文件生成 ZIP。另覆盖无可预审文件、取消、过期、旧版入口和解压过滤。

```python
upload_id = self._create_session(len(content))
resource = f"/api/review-uploads/{upload_id}"
completed = self.client.put(f"{resource}/content", content=content)
self.assertEqual(completed.status_code, 200)
upload = completed.json()["upload"]
self.assertEqual(upload["status"], "awaiting_confirmation")
self.assertEqual(set(upload["legacy_office_files"]), {"手册/维护.doc", "设备/维护.XLS"})
self.assertIsNone(upload["review_task_id"])
self.assertTrue(upload["can_continue"])
confirmed = self.client.post(f"{resource}/confirm")
self.assertEqual(confirmed.status_code, 202)
self.assertEqual(self.client.post(f"{resource}/confirm").json()["task"]["id"], confirmed.json()["task"]["id"])
```

- [ ] 运行 `localinstall\runtime\python\python.exe -B -m unittest discover -s backend/tests -p "test_review_uploads.py"`，确认新增状态、确认接口和跳过测试在现有代码上失败。
- [ ] 实现上述服务端接口。校验通过后，普通 ZIP 和待确认 ZIP 都沿用现有的原子重命名。待确认持久化后停止唤醒审核队列。确认事务重新检查会话期限、清单、队列和业务基准。排队容量不足时保留待确认会话，取消与入队均提交后再执行后续操作。
- [ ] 再运行上传回归，核对 Alembic 只有一个迁移头，确认现有上传和新增测试均通过。
- [ ] 用 `git diff --check` 检查改动并提交服务端相关文件。

### 任务 2 · 上传弹窗与恢复

**文件**

- `frontend/src/api/index.js` 增加 `confirmReviewUpload(uploadId)`，按现有上传查询和取消的请求风格实现。
- `frontend/src/App.vue` 接入待确认响应、恢复、确认和取消。收到连接错误时先查会话，已经入队则注册任务，仍待确认则恢复清单。
- `frontend/src/components/system/UploadModal.vue` 在原上传会话区域显示文件相对路径和两个动作，复用 AppModal 的现有样式和焦点管理。
- `docs/frontend-api-guide.md` 补充 `200` 待确认、`202` 已入队及兼容入口返回行为。

- [ ] 在前端工作流检查中记录预期。上传完成后给出清单和「继续预审」「修改后重新上传」。`can_continue=false` 时只给出重新上传。确认期间按钮防重复点击，确认失败仍能显示清单及原因。修改后重新上传时清空 ZIP 选择，保持系统名、材料域和负责人。刷新页面后能重新打开同一次待确认上传。
- [ ] 实现响应分支和确认交互。待确认分支在通用上传失败处理前处理，避免把仍可继续的会话自动取消。无旧格式的普通流程复用现有任务注册代码。
- [ ] 在 `frontend` 运行 `npm run build`，并验证普通包、混合包、仅旧格式、刷新和修改后重新上传五条流程。
- [ ] 检查工作区只包含本功能改动并提交前端与文档。
