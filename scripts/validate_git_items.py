import json
import os
from pathlib import Path
from uuid import UUID


def validate_items(directory, allow_empty=False):
    platforms = list(directory.rglob(".platform")) if directory.exists() else []
    if not platforms and not allow_empty:
        raise ValueError("No native Fabric notebook definitions found in /fabric")
    logical_ids = set()
    for platform in platforms:
        document = json.loads(platform.read_text(encoding="utf-8-sig"))
        if document["metadata"]["type"] != "Notebook":
            raise ValueError("Only Notebook items are allowed in this demo's /fabric directory")
        logical_id = str(UUID(document["config"]["logicalId"]))
        if logical_id in logical_ids:
            raise ValueError("Duplicate Fabric logical ID")
        logical_ids.add(logical_id)
        if not any((platform.parent / name).is_file()
                   for name in ("notebook-content.py", "notebook-content.ipynb")):
            raise ValueError("Notebook content file is missing")
    return {"native_notebooks": len(platforms), "bootstrap_pending": not bool(platforms)}


if __name__ == "__main__":
    root = Path(__file__).parents[1] / "fabric"
    print(json.dumps(validate_items(root, allow_empty=os.environ.get("NATIVE_GIT_READY") != "true")))
