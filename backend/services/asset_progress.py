"""Public execution milestones, never model reasoning or source material."""
from datetime import datetime
import logging

from sqlalchemy import update

from db.models import AssetQuestion
from services.asset_common import decode, encode

TOOL_NAMES = {"fields": "读取可查询字段", "search": "检索资产台账", "related": "查询资产关联", "group": "分组汇总登记", "progress": "查询交维审核结果", "source": "核对材料来源", "overview": "读取系统信息及资产概况"}
MESSAGES = {"started": "开始处理，正在读取允许查询的材料范围。", "planning": "正在理解问题并选择查询工具。", "reviewing": "正在检查查询结果，确认是否需要继续查询。", "replay": "正在按上一问的查询条件更新系统集合。", "details": "正在核对登记中的命令、路径及材料来源。", "assembling": "正在整理回答和引用来源。", "fallback": "AI 查询暂不可用，正在使用明确条件查询台账。", "tool_error": "部分查询条件无法执行，正在保留已取得的结果。"}
TERMINAL = {"succeeded": "回答已完成。", "needs_clarification": "查询已结束，需要补充或确认对象。", "failed": "本次处理未完成，请查看失败提示。", "cancelled": "已停止本次处理。"}


def progress_resource(question):
    result = decode(question.result_json, {})
    events = result.get("processing_events", [])
    if not isinstance(events, list):
        events = []
    events = list(events[:64])
    start = question.started_at or question.created_at
    end = question.finished_at or datetime.utcnow()
    elapsed = max(0, round((end - start).total_seconds() * 1000))
    if events and question.status in TERMINAL:
        events.append({"seq": 65, "stage": question.status, "message": TERMINAL[question.status], "elapsed_ms": elapsed})
    return {"events": events, "stage": question.status, "elapsed_ms": elapsed}


class ProgressPublisher:
    def __init__(self, factory, question_id, token):
        self.factory, self.question_id, self.token = factory, question_id, token

    def __call__(self, stage, tool=None, rows=None, systems=None, truncated=False):
        try:
            self.publish(stage, tool, rows, systems, truncated)
        except Exception as exc:
            logging.getLogger(__name__).warning("asset_progress_publish_failed error_type=%s", type(exc).__name__)

    def publish(self, stage, tool=None, rows=None, systems=None, truncated=False):
        if stage in {"tool_started", "tool_finished"}:
            if tool not in TOOL_NAMES:
                return
            message = ("正在" if stage == "tool_started" else "已完成") + TOOL_NAMES[tool]
            if stage == "tool_finished" and isinstance(rows, int) and isinstance(systems, int):
                if tool == "progress":
                    message += f"，涉及 {max(0, systems)} 个系统"
                elif tool != "fields":
                    message += f"，返回 {max(0, rows)} 条登记，涉及 {max(0, systems)} 个系统"
                if truncated:
                    message += "（结果已截断）"
            message += "。"
        else:
            message = MESSAGES.get(stage)
        if not message:
            return
        with self.factory() as db:
            question = db.get(AssetQuestion, self.question_id)
            if question is None or question.execution_token != self.token or question.status not in ("retrieving", "generating"):
                return
            result = decode(question.result_json, {})
            events = list(result.get("processing_events", []))
            if len(events) >= 64:
                return
            elapsed = max(0, round((datetime.utcnow() - (question.started_at or question.created_at)).total_seconds() * 1000))
            events.append({"seq": len(events) + 1, "stage": stage, "message": message, "elapsed_ms": elapsed})
            result["processing_events"] = events
            values = {"result_json": encode(result), "heartbeat_at": datetime.utcnow()}
            if stage == "assembling":
                values["status"] = "generating"
            db.execute(update(AssetQuestion).where(AssetQuestion.id == self.question_id, AssetQuestion.execution_token == self.token, AssetQuestion.status.in_(("retrieving", "generating"))).values(**values), execution_options={"synchronize_session": False})
            db.commit()
