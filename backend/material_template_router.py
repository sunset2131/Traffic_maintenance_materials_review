"""Download routes for the versioned review-material templates."""
from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse

from config import BASE_DIR

router = APIRouter()
TEMPLATE_DIR = BASE_DIR / "resources" / "material-templates"
TEMPLATES = {
    "container-v1.2": {
        "name": "B/M域容器模板",
        "filename": "统一运维纳管文档_BM域_容器_V1.2.zip",
        "review_domains": ["B", "M"],
    },
    "s-container-v2.1": {
        "name": "S域容器模板",
        "filename": "统一运维纳管文档_S域_容器_V2.1.zip",
        "review_domains": ["S"],
    },
    "bm-v2.1": {
        "name": "B/M域模板",
        "filename": "统一运维纳管文档_BM域_V2.1.zip",
        "review_domains": ["B", "M"],
    },
    "s-v2.1": {
        "name": "S域模板",
        "filename": "统一运维纳管文档_S域_V2.1.zip",
        "review_domains": ["S"],
    },
    "os-v1": {
        "name": "OS操作系统模板",
        "filename": "统一运维纳管文档_OS操作系统_V1.zip",
        "review_domains": ["S-OS"],
    },
}


@router.get("/material-templates")
async def list_material_templates():
    return [
        {"id": template_id, "name": template["name"], "filename": template["filename"], "review_domains": template["review_domains"]}
        for template_id, template in TEMPLATES.items()
        if (TEMPLATE_DIR / template["filename"]).is_file()
    ]


@router.get("/material-templates/{template_id}/download")
async def download_material_template(template_id: str):
    template = TEMPLATES.get(template_id)
    if template is None:
        raise HTTPException(status_code=404, detail="模板不存在")

    path = TEMPLATE_DIR / template["filename"]
    if not path.is_file():
        raise HTTPException(status_code=404, detail="模板文件不存在")

    return FileResponse(
        path,
        media_type="application/zip",
        filename=template["filename"],
    )
