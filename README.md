# Fabric: dummy notebook DEV to PROD with GitHub Actions

Minimal proof of **generic delegated permission**, not SPN-only authentication.

```text
Local user sign-in + dedicated Entra application
  -> short-lived delegated access token in GitHub Secrets
  -> manually triggered GitHub Actions
  -> get DEV notebook definition
  -> create/update the dummy PROD notebook
  -> get PROD definition and compare notebook cell SHA-256
```

Only the Fabric delegated permission **`Item.ReadWrite.All`** is requested.
No `Notebook.*` or `Workspace.*` delegated permission is used by the workflow.
MSAL also requests `openid`, a standard identity-protocol scope, not an
additional Fabric resource permission. `offline_access` is explicitly excluded.

## What this proves (and what it does not)

- The three Notebook REST operations accept `Item.ReadWrite.All`.
- Calls execute **on behalf of the signed-in user** through the registered app.
- The app has an enterprise application/service principal, but this workflow
  does **not** authenticate with client credentials or an app-only OIDC token.
- Workspace/item permissions still apply to the user. Get/update definition
  requires read/write; creating a notebook requires workspace Contributor.
- `Item.ReadWrite.All` does not bypass those permissions or grant access to
  every tenant item; it covers items the signed-in user is authorized to access.
- Initial application/workspace creation is a separate administrator setup
  step, **not** an operation authorized by this one item-level permission.
- Source/destination IDs are configured directly. Listing notebooks or
  workspaces would require additional Workspace delegated scopes.
- No notebook is executed. No Spark session starts, and no data is moved.

## Initial setup

1. Create two otherwise empty Fabric-capacity-backed workspaces: `DEMO_CICD_DEV`
   and `DEMO_CICD_PROD`. Use an existing active capacity.
2. Import `notebooks/dummy.ipynb` into DEV as `DemoCICD_DummyNotebook`.
3. Register a single-tenant **public client** application, enable public client
   flows, and add only Power BI Service / delegated `Item.ReadWrite.All`.
   Do not create a client secret or assign the SPN workspace roles for this
   delegated demonstration. The signed-in user needs workspace/item access.
4. Configure these GitHub Actions repository variables:

   | Variable | Value |
   | --- | --- |
   | `FABRIC_CLIENT_ID` | Dedicated app's application/client ID |
   | `FABRIC_TENANT_ID` | Demo tenant ID |
   | `DEV_WORKSPACE_ID` | Dummy DEV workspace ID |
   | `PROD_WORKSPACE_ID` | Dummy PROD workspace ID |
   | `DEV_NOTEBOOK_ID` | Dummy DEV notebook ID |

5. Authenticate **locally**, never in public workflow logs:

   ```powershell
   python -m pip install -r requirements-auth.txt
   python scripts\authorize.py --tenant-id <tenant-id> --client-id <client-id> --repo rockberts/democicd
   ```

   Complete Microsoft's sign-in/consent. The helper sends only the short-lived
   access token directly to `gh secret set` through stdin, as
   `FABRIC_DELEGATED_TOKEN`. It saves no token file, refresh token or persistent
   MSAL cache. Your local `gh` account needs repository administration rights.

## Run the demo

1. Open **Actions -> Promote dummy notebook DEV to PROD -> Run workflow**.
2. First run: leave `prod_notebook_id` empty. PROD receives a new dummy notebook.
3. The run summary reports the target notebook ID, cell hash, exact generic
   Fabric permission, and verification outcome. It never prints a bearer token.
4. Subsequent runs: paste that **same dummy notebook ID** into the input to
   update it. An empty input tries creation again and fails if the name exists.
5. Reauthorize locally when the token expires. No unattended renewal is claimed.
6. Remove `FABRIC_DELEGATED_TOKEN` from repository secrets after the demonstration.

The workflow refuses a DEV notebook whose cells differ from the committed dummy
fixture, to avoid accidentally promoting unrelated content. Update the reviewed
fixture too if deliberately changing the dummy notebook. Outputs are removed,
and the DEV `.platform` identity is not copied. Verification compares cell types
and source text, not service-generated metadata or execution outputs.

For production unattended CI/CD, use an app-only SPN/OIDC design with appropriate
Fabric permissions instead; delegated scopes are not that authorization model.

## Missing token troubleshooting

GitHub supplies an empty string when the `FABRIC_DELEGATED_TOKEN` secret is
absent. The workflow stops before calling Fabric and asks for local
reauthorization. A previous Microsoft sign-in does not restore a deleted secret.

Run `scripts\authorize.py` again as described above and wait for
`Temporary token saved securely to GitHub Secrets.` before triggering Actions.
The helper's local GitHub session must have repository administration rights.
Keep the secret during your demonstration, reauthorize when the token expires,
and delete the secret only when you have finished testing.

## Official Microsoft documentation

- [Generic scopes and the delegated-only restriction](https://learn.microsoft.com/en-us/rest/api/fabric/articles/scopes)
- [Get Notebook Definition: permissions and supported identities](https://learn.microsoft.com/en-us/rest/api/fabric/notebook/items/get-notebook-definition)
- [Create Notebook: permissions and supported identities](https://learn.microsoft.com/en-us/rest/api/fabric/notebook/items/create-notebook)
- [Update Notebook Definition: permissions and supported identities](https://learn.microsoft.com/en-us/rest/api/fabric/notebook/items/update-notebook-definition)
- [List Notebooks: Workspace scopes, intentionally not used](https://learn.microsoft.com/en-us/rest/api/fabric/notebook/items/list-notebooks)
- [OAuth device authorization grant](https://learn.microsoft.com/en-us/entra/identity-platform/v2-oauth2-device-code)

## Local checks

```powershell
python -m unittest discover -s tests -v
```
