import argparse
import base64
import json
import os
import re
import subprocess
import time
from uuid import UUID

from promote_notebook import FabricClient


REPOSITORY = "rockberts/democicd"
BRANCH = "PROD"
DIRECTORY = "fabric"


def inspect_application_token(token, client_id, tenant_id, principal_id, now=None):
    claims = json.loads(base64.urlsafe_b64decode(token.split(".")[1] + "=="))
    if claims.get("scp") or claims.get("idtyp", "app") != "app":
        raise ValueError("Expected app-only authentication, not a delegated user token")
    if (claims.get("azp") or claims.get("appid")) != client_id or claims.get("tid") != tenant_id:
        raise ValueError("Unexpected application or tenant")
    if claims.get("oid") != principal_id:
        raise ValueError("Unexpected service principal")
    if claims.get("aud") not in {
        "https://api.fabric.microsoft.com",
        "https://analysis.windows.net/powerbi/api",
        "00000009-0000-0000-c000-000000000000",
    }:
        raise ValueError("Unexpected Fabric token audience")
    if claims.get("exp", 0) - (time.time() if now is None else now) < 300:
        raise ValueError("Application token has insufficient remaining validity")


def verify_connection(connection):
    details = connection.get("gitProviderDetails") or {}
    expected = {
        "gitProviderType": "GitHub", "ownerName": "rockberts",
        "repositoryName": "democicd", "branchName": BRANCH,
    }
    if connection.get("gitConnectionState") != "ConnectedAndInitialized":
        raise ValueError("PROD must be connected and initialized using native Fabric Git")
    if any(details.get(key) != value for key, value in expected.items()) or \
            details.get("directoryName", "").strip("/") != DIRECTORY:
        raise ValueError("Workspace Git connection is not democicd / PROD / fabric")


def check_status(status, expected_commit):
    if status["remoteCommitHash"] != expected_commit:
        raise ValueError("PROD branch advanced or differs from this approved commit; run the latest workflow")
    for change in status["changes"]:
        if change.get("workspaceChange") not in (None, "None"):
            raise ValueError("Uncommitted changes exist in PROD; refusing to overwrite them")
        if change.get("conflictType") not in (None, "None"):
            raise ValueError("Git conflict detected; resolve it explicitly")
        if change.get("remoteChange") == "Deleted":
            raise ValueError("Item deletion is outside this notebook promotion demo")
        if change.get("remoteChange") not in (None, "None") and \
                change["itemMetadata"]["itemType"] not in ("Notebook", "SynapseNotebook"):
            raise ValueError("Only Notebook items may be deployed by this demonstration")


def sync_workspace(client, workspace_id, connection_id, expected_commit, configure_only=False):
    if not re.fullmatch(r"[a-f0-9]{40}", expected_commit):
        raise ValueError("Expected the full approved Git commit SHA")
    path = f"/workspaces/{workspace_id}/git"
    verify_connection(client.call("GET", path + "/connection"))
    client.call("PATCH", path + "/myGitCredentials", {
        "source": "ConfiguredConnection", "connectionId": connection_id,
    })
    status = client.call("GET", path + "/status")
    check_status(status, expected_commit)
    if configure_only:
        return {"action": "configured", "expected_commit": expected_commit,
                "workspace_head": status.get("workspaceHead"), "deployed": False}
    action = "already-synced"
    if status.get("workspaceHead") != expected_commit:
        client.call("POST", path + "/updateFromGit", {
            "workspaceHead": status.get("workspaceHead"),
            "remoteCommitHash": expected_commit,
            "options": {"allowOverrideItems": True},
        }, result=False)
        action = "updated-from-git"
    final = client.call("GET", path + "/status")
    check_status(final, expected_commit)
    if final.get("workspaceHead") != expected_commit or final["changes"]:
        raise RuntimeError("Fabric did not finish cleanly at the approved PROD commit")
    return {"action": action, "expected_commit": expected_commit,
            "workspace_head": final["workspaceHead"], "verified": True,
            "notebook_executed": False, "deployed": True}


def main():
    parser = argparse.ArgumentParser(description="Internal GitHub Actions native Fabric Git deployment")
    parser.add_argument("--configure-only", action="store_true")
    args = parser.parse_args()
    if os.environ.get("GITHUB_ACTIONS") != "true" or \
            os.environ.get("GITHUB_REPOSITORY") != REPOSITORY or \
            os.environ.get("GITHUB_REF") != "refs/heads/" + BRANCH:
        raise RuntimeError("Deployment is restricted to this repository's PROD branch in Actions")
    result = subprocess.run(
        ["az", "account", "get-access-token", "--resource", "https://api.fabric.microsoft.com",
         "--output", "json"], capture_output=True, text=True, check=True,
    )
    token = json.loads(result.stdout)["accessToken"]
    inspect_application_token(
        token, os.environ["FABRIC_OIDC_CLIENT_ID"], os.environ["FABRIC_TENANT_ID"],
        os.environ["FABRIC_OIDC_PRINCIPAL_ID"],
    )
    report = {
        "authentication": "service-principal-oidc", "delegated_user_token": False,
        "git_branch": BRANCH, "git_directory": "/" + DIRECTORY,
        **sync_workspace(
            FabricClient(token), str(UUID(os.environ["PROD_WORKSPACE_ID"])),
            str(UUID(os.environ["FABRIC_GIT_CONNECTION_ID"])), os.environ["GITHUB_SHA"],
            args.configure_only,
        ),
    }
    print(json.dumps(report, indent=2))
    with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as file:
        file.write("## Native Fabric Git deployment\n\n```json\n")
        file.write(json.dumps(report, indent=2))
        file.write("\n```\n")


if __name__ == "__main__":
    main()
