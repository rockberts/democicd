import argparse
import os
import subprocess

import msal

from promote_notebook import inspect_token


def main():
    parser = argparse.ArgumentParser(description="Run locally, NEVER in public Actions logs.")
    parser.add_argument("--tenant-id", required=True)
    parser.add_argument("--client-id", required=True)
    parser.add_argument("--repo", required=True)
    args = parser.parse_args()
    if os.environ.get("GITHUB_ACTIONS"):
        raise RuntimeError("Interactive authorization must run locally")
    app = msal.PublicClientApplication(
        args.client_id, authority="https://login.microsoftonline.com/" + args.tenant_id,
        exclude_scopes=["offline_access", "profile"],
    )
    flow = app.initiate_device_flow(scopes=["https://api.fabric.microsoft.com/Item.ReadWrite.All"])
    if "user_code" not in flow:
        raise RuntimeError("Could not initiate device authorization: " + flow.get("error", "unknown"))
    print(flow["message"], flush=True)
    result = app.acquire_token_by_device_flow(flow)
    if "access_token" not in result:
        raise RuntimeError("Authorization failed: " + result.get("error", "unknown"))
    token = result["access_token"]
    evidence = inspect_token(token, args.client_id, args.tenant_id)
    subprocess.run(
        ["gh", "secret", "set", "FABRIC_DELEGATED_TOKEN", "--repo", args.repo],
        input=token, text=True, check=True,
    )
    print("Temporary token saved securely to GitHub Secrets.")
    print(evidence)
    print("No client secret, refresh token or persistent MSAL cache was saved.")


if __name__ == "__main__":
    main()
