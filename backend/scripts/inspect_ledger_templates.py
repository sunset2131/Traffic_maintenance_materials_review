"""Print fixed template headers for registry verification without business data."""
import sys
import zipfile
from io import BytesIO
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from services.workbook_extraction_service import parse_workbook


def main():
    root = Path(__file__).resolve().parents[2] / "resources/material-templates"
    for path in sorted(root.glob("*.zip")):
        with zipfile.ZipFile(path) as archive:
            for entry in archive.infolist():
                name = entry.filename
                if not name.endswith(".xlsx") or not any(value in name for value in ("8.1 ", "5.1 ", "8.2 ", "5.2 ", "1.1 ", "11.1 ", "1.2", "2.4 ")):
                    continue
                if any(value in name for value in ("8.1 ", "5.1 ")):
                    kind = "assets"
                elif any(value in name for value in ("8.2 ", "5.2 ")):
                    kind = "k8s"
                elif "11.1 " in name:
                    kind = "accounts"
                elif "1.1 " in name and "操作系统" in path.name:
                    kind = "devices"
                elif any(value in name for value in ("1.2", "2.4 ")):
                    kind = "interfaces"
                else:
                    continue
                try:
                    result = parse_workbook(archive.read(entry), kind, name)
                except Exception as error:
                    print(path.name, kind, "SKIP", type(error).__name__)
                    continue
                print(path.name, kind)
                for sheet in result["comparison"]:
                    print(sheet["name"], sheet["headers"])
                    if sheet["name"] == "系统信息":
                        print("运维列", next((row["values"] for row in sheet["rows"] if row["row_number"] == 4), []))


if __name__ == "__main__":
    main()
