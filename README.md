# Native Fabric Git: DEV -> approved PR -> PROD

The user edits notebooks in Fabric and commits through **Source control**.
There are no local scripts, device-code logins, temporary user-token renewals,
or notebook-ID inputs in the end-user demonstration.

```text
DEMO_CICD_DEV <-> GitHub DEV /fabric
                       |
              validation + bot opens PR
                       |
              human review + approval
                       |
                   merge into PROD
                       |
             GitHub Actions + Entra OIDC
                       |
           Fabric native Update from Git
                       |
DEMO_CICD_PROD <-> GitHub PROD /fabric
```

**Approval alone does not deploy.** Merging the approved PR produces the PROD
push that triggers deployment. The bot never approves or merges its own PR.

## End-user demonstration

1. In Fabric open `DEMO_CICD_DEV` -> `DemoCICD_DummyNotebook`.
2. Change a harmless message, save, and return to the workspace.
3. Open **Source control -> Changes**, select the notebook, enter a commit
   message and choose **Commit**. The connected branch is `DEV`, folder `/fabric`.
4. Open GitHub **Actions -> Propose native Fabric promotion**. Tests and native
   definition checks run; the bot opens or reuses a `DEV -> PROD` pull request.
5. In **Pull requests**, review the actual notebook diff. As `rockberts`,
   **Review changes -> Approve**, then **Merge pull request**.
6. Open **Actions -> Deploy PROD through native Fabric Git**.
7. Its summary must report `service-principal-oidc`, `updated-from-git`
   (or `already-synced`), `verified: true`, and the approved PROD commit.
8. Reopen the notebook in `DEMO_CICD_PROD`; the message must match the change.

The notebook is not executed and Spark is not started. Do not edit PROD
directly: uncommitted workspace changes or conflicts deliberately stop the job.
If a new DEV commit appears before approval, the existing PR updates and stale
approval is dismissed.

## One-time administrator setup

This is platform configuration, not an activity end users repeat per release.

### Git and repository

- Create branches `DEV` and `PROD`.
- Connect the two Fabric workspaces to the same repository and folder `/fabric`,
  each to its corresponding branch. Only a workspace Admin connects/initializes.
- Use a repository-scoped GitHub fine-grained PAT with Contents read/write,
  stored **directly in a Fabric GitHub source-control connection**. It is not
  committed, printed, or stored in an Actions secret.
- GitHub requires enabling **Allow GitHub Actions to create and approve pull
  requests** for the bot to create PRs. The workflow only creates PRs; actual
  approval remains human.
- Protect `PROD`: require a PR, one approving review, dismissal of stale
  approvals, and the `Validate native Fabric promotion` check; enforce the
  rule for administrators too. Do not allow force pushes or deletion.
- Initial baseline import may require confirming the alignment of the existing
  dummy's logical ID with Git. Do not silently delete and recreate resources.

### Entra / Fabric runtime identity

- Use a **dedicated app-only service principal**, not the earlier delegated app.
- Federated credential issuer: `https://token.actions.githubusercontent.com`.
- Use the exact subject emitted by the repository. This demo uses immutable
  IDs: `repo:rockberts@10236235/democicd@1499437111:ref:refs/heads/PROD`.
- Audience: `api://AzureADTokenExchange`.
- No Entra client secret or delegated Fabric token is used.
- Give the SPN **Contributor only on PROD**, plus **User** on the repository's
  Fabric GitHub connection. It does not need a DEV workspace role.
- The appropriate Fabric tenant setting must allow this SPN to call Fabric
  APIs. Any tenant-policy change needs explicit administrator approval.
- Configure Git credentials for the SPN itself: credentials are per principal
  and workspace, not inherited from the administrator who connected Git.

OIDC authenticates Actions to **Fabric**. The separate PAT stored in Fabric
authenticates native Fabric Git to **GitHub**. OIDC does not remove that
provider credential or its rotation requirement.

### Repository variables

| Variable | Purpose |
| --- | --- |
| `FABRIC_OIDC_CLIENT_ID` | Dedicated app-only application/client ID |
| `FABRIC_OIDC_PRINCIPAL_ID` | Its service-principal object ID |
| `FABRIC_TENANT_ID` | Fabric tenant |
| `PROD_WORKSPACE_ID` | Native Git-connected destination workspace |
| `FABRIC_GIT_CONNECTION_ID` | Repository-scoped Fabric source-control connection |
| `NATIVE_GIT_READY` | Set to `true` only after baseline setup and checks |

During bootstrap, the administrator can dispatch the PROD workflow with
`configure_only: true`. It configures the SPN's Git credentials, checks its
connection/status, and **does not deploy**. Normal user releases need no dispatch.

## What Actions actually runs

- `native-open-pr.yml`: validate DEV, then create/reuse a PR as the bot.
- `native-deploy-prod.yml`: on PROD push, authenticate with `azure/login`
  using OIDC and call `scripts/sync_workspace_from_git.py`.
- The internal script verifies the native Git repository, branch and folder;
  configures the SPN's own Git credentials; reads status; calls
  `POST /workspaces/{id}/git/updateFromGit`; waits for completion; then verifies
  `workspaceHead == approved commit` and a clean Git status.
- It refuses a different/newer remote commit, workspace drift, conflicts,
  deletions, or non-Notebook items. It does not copy notebook definitions itself.
- `validate_git_items.py` checks native `.platform` metadata and content files.
  Notebook source code is not executed by validation.

The runner executes automation internally; **the end user never runs these
scripts**. This uses native Git integration, not Fabric Deployment Pipelines.

## Permissions: do not confuse delegated scopes with app-only

This design intentionally replaces the earlier generic delegated-scope proof.
`Item.ReadWrite.All` does not authorize native Git operations. Microsoft's
`Workspace.GitUpdate.All` listing is a **delegated** requirement for
`Update from Git`; it is not an application permission to assign to an app-only
token. SPN access is governed by API identity support, Fabric tenant settings,
workspace roles and connection permissions.

The older `promote_notebook.py` and `authorize.py` files remain as historical
implementation/reference and are not called by either native workflow.
The old manual workflow has been retired. No `FABRIC_DELEGATED_TOKEN` secret
is used by this architecture.

## Troubleshooting

| Failure | Check |
| --- | --- |
| Bot cannot create PR | Repository Actions PR setting and job `pull-requests: write` |
| Cannot approve own PR | The PR must be authored by the bot; use the human reviewer |
| OIDC login denied | Tenant/client, exact PROD subject, issuer and audience |
| Fabric 403 | SPN tenant allowance, PROD Contributor and connection User |
| Git credentials not configured | Configure this SPN's credentials, not just the user's |
| Provider authentication failed | PAT validity, repository scope and connection permission |
| Uncommitted PROD changes | Review/resolve workspace drift; the workflow will not overwrite it |
| Commit mismatch | Run the latest approved PROD workflow; do not deploy another SHA silently |

## Official documentation

- [Fabric Git automation, including GitHub PAT and SPN credentials](https://learn.microsoft.com/en-us/fabric/cicd/git-integration/git-automation)
- [Native Git setup and GitHub PAT requirements](https://learn.microsoft.com/en-us/fabric/cicd/git-integration/git-get-started)
- [Update from Git: role, scopes and supported identities](https://learn.microsoft.com/en-us/rest/api/fabric/core/git/update-from-git)
- [Update My Git Credentials: per-principal configuration](https://learn.microsoft.com/en-us/rest/api/fabric/core/git/update-my-git-credentials)
- [Connection role assignments](https://learn.microsoft.com/en-us/rest/api/fabric/core/connections/add-connection-role-assignment)
- [GitHub Actions OIDC with Entra](https://learn.microsoft.com/en-us/azure/developer/github/connect-from-azure-openid-connect)
- [GitHub OIDC subject formats and immutable IDs](https://docs.github.com/en/actions/reference/security/oidc)
- [Logical ID alignment](https://learn.microsoft.com/en-us/fabric/cicd/git-integration/logical-id-conflict-resolution)
- [GitHub protected branches](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-protected-branches/about-protected-branches)

## Maintainer checks

```powershell
python -m unittest discover -s tests -v
python scripts\validate_git_items.py
```
