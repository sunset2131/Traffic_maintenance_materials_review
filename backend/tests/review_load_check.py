"""Isolated upload/query/parser load check without external AI or notifications."""
import asyncio
import io
import json
import os
import statistics
import sys
import tempfile
import time
import zipfile
from pathlib import Path
from unittest.mock import patch

import httpx
from docx import Document
from openpyxl import Workbook
from reportlab.pdfgen import canvas
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import main
import review_task_router
import services.review_upload_service as upload_service
from db.models import Base, ReviewRun, System
from pipeline.doc_parser import parse_material_directory
from pipeline.archive_handler import extract_and_filter, material_workspace
from services.authentication import Session


class IdleManager:
    ready = True
    accepting = True

    def wake(self):
        pass


def build_materials(directory):
    document = Document()
    document.add_heading("系统运维说明", 1)
    for number in range(500):
        document.add_paragraph(f"主机 server-{number}，IP 192.168.1.2，监控端口 8080，故障恢复操作记录。")
    source = io.BytesIO()
    document.save(source)
    with zipfile.ZipFile(source) as original, zipfile.ZipFile(directory / "large.docx", "w", zipfile.ZIP_STORED) as output:
        for entry in original.infolist():
            content = original.read(entry)
            if entry.filename == "[Content_Types].xml":
                content = content.replace(b"</Types>", b'<Default Extension="png" ContentType="image/png"/></Types>')
            if entry.filename == "word/_rels/document.xml.rels":
                content = content.replace(b"</Relationships>", b'<Relationship Id="rIdLoadImage" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" Target="media/load.png"/></Relationships>')
            output.writestr(entry.filename, content)
        output.writestr("word/media/load.png", os.urandom(40 * 1024 * 1024))
    workbook = Workbook()
    for number in range(3):
        sheet = workbook.active if number == 0 else workbook.create_sheet()
        sheet.title = f"主机与程序{number}"
        sheet.append(["主机名", "IP地址", "端口", "程序", "版本", "路径", "状态", "负责人"])
        for row in range(2500):
            sheet.append([f"host-{row}", "192.168.1.2", 8080, "nginx", "1.26", "/usr/local/nginx", "使用中", "测试"])
    workbook.save(directory / "assets.xlsx")
    pdf = canvas.Canvas(str(directory / "operations.pdf"))
    for page in range(12):
        pdf.drawString(50, 750, f"Recovery procedure page {page + 1}, host 192.168.1.2 port 8080")
        pdf.showPage()
    pdf.save()
    archive = directory / "materials.zip"
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as output:
        for filename in ("large.docx", "assets.xlsx", "operations.pdf"):
            output.write(directory / filename, "1.统一服务台/" + filename)
    return archive


def percentile95(values):
    return sorted(values)[max(0, int(len(values) * 0.95 + 0.999) - 1)]


async def exercise(directory, factory, archive):
    measurements = []
    upload_results = []
    finished = asyncio.Event()
    main.app.state.review_task_manager = IdleManager()

    def authenticated_client(**options):
        return httpx.AsyncClient(
            transport=httpx.ASGITransport(app=main.app), base_url="https://load",
            headers={"Origin": "https://load"}, cookies={"goc_review_session": "fixture"}, **options,
        )

    async def query_client(position):
        paths = ["/api/systems", "/api/systems/1/review-summary", "/api/review-tasks?active=true", "/api/milestones?view=feed&limit=5"]
        async with authenticated_client() as client:
            count = 0
            while not finished.is_set() or count < 8:
                path = paths[(position + count) % len(paths)]
                started = time.perf_counter()
                response = await client.get(path)
                measurements.append({"path": path, "status": response.status_code, "milliseconds": (time.perf_counter() - started) * 1000})
                count += 1
                await asyncio.sleep(0.05)

    async def upload(system_id):
        async with authenticated_client(timeout=60) as client:
            with archive.open("rb") as source:
                started = time.perf_counter()
                created = await client.post("/api/review-uploads", json={"task_type": "existing_full", "system_id": system_id, "file_name": archive.name, "file_size": archive.stat().st_size})
                if created.status_code != 201:
                    raise AssertionError(created.text)
                upload_id = created.json()["upload"]["id"]

                async def chunks():
                    while chunk := source.read(256 * 1024):
                        yield chunk
                        await asyncio.sleep(0.002)

                response = await client.put(f"/api/review-uploads/{upload_id}/content", content=chunks(), headers={"Content-Type": "application/zip"})
                upload_results.append({"status": response.status_code, "milliseconds": (time.perf_counter() - started) * 1000})
                if response.status_code != 202:
                    raise AssertionError(response.text)

    async def export(*, allow_overload=False):
        async with authenticated_client() as client:
            response = await client.get("/api/review-runs/1/report.xlsx")
            if allow_overload and response.status_code == 429 and response.headers.get("Retry-After"):
                if response.json().get("detail", {}).get("code") == "HEAVY_REQUEST_BUSY":
                    return response.status_code
            if response.status_code != 200:
                raise AssertionError(response.text)
            return response.status_code

    def simulated_model_wait():
        time.sleep(2)

    def parse_archive():
        token = material_workspace.set(str(directory))
        try:
            extracted = extract_and_filter(archive.read_bytes())
            return parse_material_directory(extracted)
        finally:
            material_workspace.reset(token)

    clients = [asyncio.create_task(query_client(position)) for position in range(10)]
    started = time.perf_counter()
    with patch("auth_router.auth.read_session", return_value=Session("fixture", "101", "alice", "Alice")), patch.object(main, "SessionLocal", factory), patch.object(review_task_router, "SessionLocal", factory), patch.object(review_task_router, "UPLOAD_DIR", directory / "uploads"), patch.object(upload_service, "UPLOAD_DIR", directory / "uploads"), patch.dict(os.environ, {"REVIEW_TASK_ID": "isolated-load-check", "REVIEW_WORKSPACE_PARENT": str(directory)}):
        try:
            docs_and_blocks, _, _, export_status, _ = await asyncio.gather(
                asyncio.to_thread(parse_archive), upload(1), upload(2), export(allow_overload=True), asyncio.to_thread(simulated_model_wait),
            )
        finally:
            finished.set()
            await asyncio.gather(*clients)
        export_retry_status = await export() if export_status == 429 else None
    if any(item["status"] != 200 for item in measurements):
        raise AssertionError([item for item in measurements if item["status"] != 200])
    by_path = {}
    for item in measurements:
        by_path.setdefault(item["path"], []).append(item["milliseconds"])
    result = {
        "archive_bytes": archive.stat().st_size,
        "clients": 10,
        "simultaneous_uploads": 2,
        "query_count": len(measurements),
        "query_errors": 0,
        "query_p95_ms": round(percentile95([item["milliseconds"] for item in measurements]), 2),
        "endpoints": {path: {"count": len(values), "p95_ms": round(percentile95(values), 2), "mean_ms": round(statistics.mean(values), 2)} for path, values in by_path.items()},
        "uploads": upload_results,
        "export_status": export_status,
        "export_retry_status": export_retry_status,
        "parsed_files": len(docs_and_blocks[0]),
        "parsed_blocks": len(docs_and_blocks[1]),
        "elapsed_seconds": round(time.perf_counter() - started, 2),
        "transport": "ASGI in process; streamed upload sessions, disk copy, SQLite and owned parser processes; model wait simulated",
    }
    if result["parsed_files"] != 3:
        raise AssertionError("Not all synthetic materials parsed")
    if result["query_p95_ms"] >= 2000:
        raise AssertionError(result)
    return result


def run():
    with tempfile.TemporaryDirectory(prefix="review-load-check-") as temporary:
        directory = Path(temporary)
        archive = build_materials(directory)
        engine = create_engine(f"sqlite:///{(directory / 'load.db').as_posix()}", connect_args={"check_same_thread": False, "timeout": 5})

        @event.listens_for(engine, "connect")
        def configure(connection, record):
            connection.execute("PRAGMA journal_mode=WAL")
            connection.execute("PRAGMA busy_timeout=5000")

        Base.metadata.create_all(engine)
        factory = sessionmaker(engine, expire_on_commit=False)
        try:
            with factory() as db:
                report = {"system_name": "测试系统", "domain": "S", "check_results": [], "summary": {"total": 0, "passed": 0, "failed": 0}}
                for number in (1, 2):
                    system = System(system_key=f"load-{number}", system_name=f"load-{number}", normalized_name=f"load-{number}", domain="S")
                    db.add(system)
                    db.flush()
                    review = ReviewRun(system_id=system.id, run_no=1, review_type="full", status="passed", result_message="测试通过", domain="S", system_name=system.system_name, raw_report_json=json.dumps(report), merged_report_json=json.dumps(report), summary_cache_json=json.dumps(report["summary"]))
                    db.add(review)
                    db.flush()
                    system.latest_run_id = review.id
                db.commit()
            result = asyncio.run(exercise(directory, factory, archive))
        finally:
            engine.dispose()
    output = Path(__file__).resolve().parents[2] / "outputs" / "review-load-check.json"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    run()
