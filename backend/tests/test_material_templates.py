import sys
import unittest
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import material_template_router as template_router


class MaterialTemplatesTest(unittest.TestCase):
    def test_container_template_listing_and_downloads(self):
        app = FastAPI()
        app.include_router(template_router.router, prefix="/api")
        with TestClient(app) as client:
            response = client.get("/api/material-templates")
            self.assertEqual(response.status_code, 200)
            templates = {entry["id"]: entry for entry in response.json()}
            self.assertEqual(set(templates), {"container-v1.2", "s-container-v2.1", "bm-v2.1", "s-v2.1", "os-v1"})
            for template_id, name in (("container-v1.2", "B/M域容器模板"), ("s-container-v2.1", "S域容器模板")):
                with self.subTest(template_id=template_id):
                    self.assertEqual(templates[template_id]["name"], name)
                    download = client.get(f"/api/material-templates/{template_id}/download")
                    self.assertEqual(download.status_code, 200)
                    self.assertEqual(download.headers["content-type"], "application/zip")
                    self.assertEqual(download.content, (template_router.TEMPLATE_DIR / templates[template_id]["filename"]).read_bytes())
            self.assertEqual(client.get("/api/material-templates/os-container-v1/download").status_code, 404)
