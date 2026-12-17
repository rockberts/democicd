import base64
import copy
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).parents[1] / "scripts"))
from sync_workspace_from_git import inspect_application_token, sync_workspace
from validate_git_items import validate_items


OLD = "a" * 40
NEW = "b" * 40
ID = "11111111-1111-4111-8111-111111111111"
CONNECTION = {
    "gitConnectionState": "ConnectedAndInitialized",
    "gitProviderDetails": {"gitProviderType": "GitHub", "ownerName": "rockberts",
                           "repositoryName": "democicd", "branchName": "PROD",
                           "directoryName": "/fabric"},
}
PENDING = {"workspaceHead": OLD, "remoteCommitHash": NEW, "changes": [
    {"remoteChange": "Modified", "workspaceChange": "None", "conflictType": "None",
     "itemMetadata": {"itemType": "Notebook"}}
]}
CLEAN = {"workspaceHead": NEW, "remoteCommitHash": NEW, "changes": []}


class NativeGitTests(unittest.TestCase):
    def test_native_update_targets_exact_commit_without_copying_notebook_definitions(self):
        client = Mock()
        client.call.side_effect = [CONNECTION, None, PENDING, None, CLEAN]
        result = sync_workspace(client, ID, ID, NEW)
        self.assertTrue(result["verified"])
        self.assertEqual(result["action"], "updated-from-git")
        update = client.call.call_args_list[3]
        self.assertTrue(update.args[1].endswith("/git/updateFromGit"))
        self.assertEqual(update.args[2], {
            "workspaceHead": OLD, "remoteCommitHash": NEW,
            "options": {"allowOverrideItems": True},
        })
        self.assertFalse(any("getDefinition" in call.args[1] for call in client.call.call_args_list))

    def test_native_status_accepts_backend_synapse_notebook_type(self):
        pending = copy.deepcopy(PENDING)
        pending["changes"][0]["workspaceChange"] = None
        pending["changes"][0]["itemMetadata"]["itemType"] = "SynapseNotebook"
        client = Mock()
        client.call.side_effect = [CONNECTION, None, pending, None, CLEAN]
        self.assertTrue(sync_workspace(client, ID, ID, NEW)["verified"])

    def test_noop_and_one_time_credential_configuration_do_not_deploy(self):
        for configure, responses, expected in [
            (False, [CONNECTION, None, CLEAN, CLEAN], "already-synced"),
            (True, [CONNECTION, None, CLEAN], "configured"),
        ]:
            with self.subTest(configure=configure):
                client = Mock()
                client.call.side_effect = responses
                self.assertEqual(sync_workspace(client, ID, ID, NEW, configure)["action"], expected)
                self.assertFalse(any(call.args[0] == "POST" for call in client.call.call_args_list))

    def test_wrong_connection_stops_before_changing_credentials(self):
        for field, value in [("branchName", "DEV"), ("ownerName", "other"),
                             ("directoryName", "/other")]:
            connection = copy.deepcopy(CONNECTION)
            connection["gitProviderDetails"][field] = value
            client = Mock()
            client.call.return_value = connection
            with self.subTest(field=field), self.assertRaises(ValueError):
                sync_workspace(client, ID, ID, NEW)
            self.assertEqual(client.call.call_count, 1)

    def test_workspace_drift_conflicts_deletions_and_other_item_types_block_deployment(self):
        for changes in [
            {"workspaceChange": "Modified"}, {"conflictType": "Conflict"},
            {"remoteChange": "Deleted"}, {"itemMetadata": {"itemType": "Lakehouse"}},
        ]:
            pending = copy.deepcopy(PENDING)
            pending["changes"][0].update(changes)
            client = Mock()
            client.call.side_effect = [CONNECTION, None, pending]
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                sync_workspace(client, ID, ID, NEW)
            self.assertEqual(client.call.call_count, 3)

    def test_newer_branch_commit_and_incomplete_verification_fail_explicitly(self):
        client = Mock()
        client.call.side_effect = [CONNECTION, None, PENDING]
        with self.assertRaises(ValueError):
            sync_workspace(client, ID, ID, "c" * 40)
        client.call.side_effect = [CONNECTION, None, PENDING, None, PENDING]
        with self.assertRaises(RuntimeError):
            sync_workspace(client, ID, ID, NEW)

    def test_application_token_rejects_delegated_user_wrong_principal_and_wrong_audience(self):
        claims = {"appid": ID, "tid": ID, "oid": ID, "exp": 2000, "idtyp": "app",
                  "aud": "https://api.fabric.microsoft.com"}
        for changes in ({}, {"scp": "Item.ReadWrite.All"}, {"oid": "other"},
                        {"aud": "https://graph.microsoft.com"}, {"exp": 1100}):
            value = dict(claims, **changes)
            token = "header." + base64.urlsafe_b64encode(json.dumps(value).encode()).decode() + ".signature"
            if changes:
                with self.subTest(changes=changes), self.assertRaises(ValueError):
                    inspect_application_token(token, ID, ID, ID, now=1000)
            else:
                inspect_application_token(token, ID, ID, ID, now=1000)

    def test_native_notebook_validation_and_rejection_of_unsupported_items(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            with self.assertRaises(ValueError):
                validate_items(root)
            self.assertTrue(validate_items(root, allow_empty=True)["bootstrap_pending"])
            notebook = root / "Dummy.Notebook"
            notebook.mkdir()
            document = {"metadata": {"type": "Notebook"}, "config": {"logicalId": ID}}
            platform = notebook / ".platform"
            platform.write_text(json.dumps(document))
            with self.assertRaises(ValueError):
                validate_items(root)
            (notebook / "notebook-content.py").write_text("print('synthetic')\n")
            self.assertEqual(validate_items(root)["native_notebooks"], 1)
            document["metadata"]["type"] = "Lakehouse"
            platform.write_text(json.dumps(document))
            with self.assertRaises(ValueError):
                validate_items(root)


if __name__ == "__main__":
    unittest.main()
