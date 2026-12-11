"""Adapt the shared document service to the existing TXT review parser."""

from collections.abc import Mapping
from pathlib import Path

from services.document_service_client import DocumentServiceError as TextServiceError
from services.document_service_client import enabled, parse_document


def parse_text(path: Path, *, values: Mapping | None = None, remaining_budget: float | None = None) -> str:
    return parse_document(path, values=values, remaining_budget=remaining_budget)["doc"]["text"]
