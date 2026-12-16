import argparse
import base64
import hashlib
import json
import os
from pathlib import Path
import time
import urllib.error
import urllib.request
from uuid import UUID

API = "https://api.fabric.microsoft.com/v1"
NOTEBOOK_NAME = "DemoCICD_DummyNotebook"


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def inspect_token(token, client_id, tenant_id, now=None):
    """Inspect claims for demo evidence; Fabric verifies the token signature."""
    if not token.strip():
        raise ValueError(
            "FABRIC_DELEGATED_TOKEN is missing or empty. Run scripts\\authorize.py locally "
            "and wait for 'Temporary token saved securely to GitHub Secrets.' before running this workflow."
        )
    try:
        encoded = token.split(".")[1]
        claims = json.loads(base64.urlsafe_b64decode(encoded + "=" * (-len(encoded) % 4)))
    except (IndexError, ValueError, UnicodeDecodeError) as error:
        raise ValueError("Invalid access token format") from error
    scopes = set(claims.get("scp", "").split())
    if scopes - {"openid"} != {"Item.ReadWrite.All"}:
        raise ValueError("Expected ONLY Item.ReadWrite.All as the Fabric delegated permission")
    if claims.get("tid") != tenant_id or (claims.get("azp") or claims.get("appid")) != client_id:
        raise ValueError("Token does not belong to the configured tenant/application")
    if claims.get("aud") not in {
        "https://api.fabric.microsoft.com",
        "https://analysis.windows.net/powerbi/api",
        "00000009-0000-0000-c000-000000000000",
    }:
        raise ValueError("Unexpected token audience")
    if claims.get("exp", 0) - (time.time() if now is None else now) < 600:
        raise ValueError("Token expired or has less than ten minutes remaining; authorize again")
    return {"authentication": "user-delegated", "fabric_scopes": "Item.ReadWrite.All"}


class FabricClient:
    def __init__(self, token):
        self.token = token
        self.opener = urllib.request.build_opener(NoRedirect)

    def _send(self, method, path, body=None):
        if not path.startswith("/") or path.startswith("//"):
            raise ValueError("Only relative Fabric API paths are allowed")
        payload = None if body is None else json.dumps(body).encode()
        for attempt in range(4):
            request = urllib.request.Request(
                API + path, data=payload, method=method,
                headers={"Authorization": "Bearer " + self.token, "Content-Type": "application/json"},
            )
            try:
                with self.opener.open(request, timeout=60) as response:
                    raw = response.read()
                    return response.status, response.headers, json.loads(raw) if raw else None
            except urllib.error.HTTPError as error:
                if error.code == 429 and attempt < 3:
                    time.sleep(min(60, max(1, float(error.headers.get("Retry-After", "5")))))
                    continue
                raise RuntimeError(f"Fabric HTTP {error.code}; no credential or identity fallback") from None
        raise RuntimeError("Fabric retry limit reached")

    def call(self, method, path, body=None, result=True):
        status, headers, data = self._send(method, path, body)
        if status != 202:
            return data
        operation_id = str(UUID(headers["x-ms-operation-id"]))
        operation_path = "/operations/" + operation_id
        for _ in range(60):
            time.sleep(min(30, max(1, float(headers.get("Retry-After", "2")))))
            _, headers, operation = self._send("GET", operation_path)
            if operation["status"] == "Succeeded":
                return self._send("GET", operation_path + "/result")[2] if result else None
            if operation["status"] not in {"NotStarted", "Running"}:
                raise RuntimeError("Fabric operation ended with status " + operation["status"])
        raise TimeoutError("Fabric operation did not complete within the polling budget")


def notebook_document(definition_response):
    parts = [
        part for part in definition_response["definition"]["parts"]
        if part["path"] == "notebook-content.ipynb"
    ]
    if len(parts) != 1 or parts[0]["payloadType"] != "InlineBase64":
        raise ValueError("Expected exactly one inline ipynb notebook definition")
    return json.loads(base64.b64decode(parts[0]["payload"], validate=True))


def cell_hash(document):
    cells = [
        {"cell_type": cell["cell_type"],
         "source": "".join(cell["source"]) if isinstance(cell["source"], list) else cell["source"]}
        for cell in document["cells"]
    ]
    return hashlib.sha256(json.dumps(cells, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def definition_for(document):
    for cell in document["cells"]:
        if cell["cell_type"] == "code":
            cell["outputs"] = []
            cell["execution_count"] = None
    return {"format": "ipynb", "parts": [{
        "path": "notebook-content.ipynb",
        "payload": base64.b64encode(json.dumps(document, ensure_ascii=False).encode()).decode(),
        "payloadType": "InlineBase64",
    }]}


def promote(client, dev_workspace, prod_workspace, dev_notebook, target_id=""):
    dev_path = f"/workspaces/{dev_workspace}/notebooks/{dev_notebook}"
    source = notebook_document(client.call("POST", dev_path + "/getDefinition?format=ipynb", {}))
    expected = cell_hash(source)
    fixture = json.loads((Path(__file__).parents[1] / "notebooks" / "dummy.ipynb").read_text())
    if expected != cell_hash(fixture):
        raise ValueError("DEV notebook does not match the reviewed dummy fixture; refusing to copy unrelated content")
    definition = definition_for(source)
    prod_path = f"/workspaces/{prod_workspace}/notebooks"
    if target_id:
        client.call("POST", prod_path + f"/{target_id}/updateDefinition",
                    {"definition": definition}, result=False)
        action = "updated"
    else:
        created = client.call("POST", prod_path, {
            "displayName": NOTEBOOK_NAME, "description": "Synthetic generic-scope CI/CD demo",
            "definition": definition,
        })
        target_id = str(UUID(created["id"]))
        action = "created"
    actual = notebook_document(client.call(
        "POST", prod_path + f"/{target_id}/getDefinition?format=ipynb", {}
    ))
    if cell_hash(actual) != expected:
        raise RuntimeError("PROD notebook cell hash differs from DEV")
    return {"action": action, "prod_notebook_id": target_id, "cell_sha256": expected,
            "verified": True, "notebook_executed": False}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--target-notebook-id", default=os.environ.get("PROD_NOTEBOOK_ID", ""))
    args = parser.parse_args()
    target = str(UUID(args.target_notebook_id)) if args.target_notebook_id else ""
    token = os.environ.get("FABRIC_DELEGATED_TOKEN", "")
    evidence = inspect_token(token, os.environ["FABRIC_CLIENT_ID"], os.environ["FABRIC_TENANT_ID"])
    dev, prod, notebook = [
        str(UUID(os.environ[key]))
        for key in ("DEV_WORKSPACE_ID", "PROD_WORKSPACE_ID", "DEV_NOTEBOOK_ID")
    ]
    if dev == prod:
        raise ValueError("DEV and PROD must be different workspaces")
    report = {**evidence, **promote(FabricClient(token), dev, prod, notebook, target)}
    print(json.dumps(report, indent=2))
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as file:
            file.write("## Verified dummy notebook promotion\n\n```json\n")
            file.write(json.dumps(report, indent=2))
            file.write("\n```\n\nReuse `prod_notebook_id` as the next manual run's input to update, not recreate.\n")


if __name__ == "__main__":
    main()
