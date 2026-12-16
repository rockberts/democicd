import base64
import copy
import json
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).parents[1] / "scripts"))
from promote_notebook import FabricClient, cell_hash, definition_for, inspect_token, main, promote


NOTEBOOK = "11111111-1111-4111-8111-111111111111"
CLIENT = "22222222-2222-4222-8222-222222222222"
TENANT = "33333333-3333-4333-8333-333333333333"
FIXTURE = Path(__file__).parents[1] / "notebooks" / "dummy.ipynb"


def token(**changes):
    claims = {"scp": "Item.ReadWrite.All", "tid": TENANT, "appid": CLIENT,
              "aud": "https://api.fabric.microsoft.com", "exp": 2000}
    claims.update(changes)
    return "header." + base64.urlsafe_b64encode(json.dumps(claims).encode()).decode().rstrip("=") + ".signature"


class PromotionTests(unittest.TestCase):
    def setUp(self):
        self.document = json.loads(FIXTURE.read_text())
        self.response = {"definition": definition_for(copy.deepcopy(self.document))}

    def test_generic_delegated_token_and_optional_openid(self):
        for scopes in ("Item.ReadWrite.All", "openid Item.ReadWrite.All"):
            self.assertEqual(inspect_token(token(scp=scopes), CLIENT, TENANT, now=1000)["authentication"],
                             "user-delegated")

    def test_missing_or_blank_secret_fails_with_reauthorization_instructions_before_api_calls(self):
        for value in (None, "", " \r\n"):
            environment = {"FABRIC_CLIENT_ID": CLIENT, "FABRIC_TENANT_ID": TENANT}
            if value is not None:
                environment["FABRIC_DELEGATED_TOKEN"] = value
            with self.subTest(value=value), patch.dict(os.environ, environment, clear=True), \
                    patch.object(sys, "argv", ["promote_notebook.py"]), \
                    patch("promote_notebook.FabricClient") as client:
                with self.assertRaisesRegex(ValueError, r"FABRIC_DELEGATED_TOKEN.*authorize"):
                    main()
                client.assert_not_called()

    def test_rejects_app_only_specific_scopes_wrong_app_and_expiry(self):
        for change in ({"scp": ""}, {"scp": "Item.ReadWrite.All Notebook.ReadWrite.All"},
                       {"appid": NOTEBOOK}, {"tid": NOTEBOOK}, {"exp": 1100},
                       {"aud": "https://graph.microsoft.com"}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                inspect_token(token(**change), CLIENT, TENANT, now=1000)

    def test_creates_and_verifies_without_listing_workspaces(self):
        client = Mock()
        client.call.side_effect = [self.response, {"id": NOTEBOOK}, self.response]
        result = promote(client, "dev", "prod", "source")
        self.assertEqual(result["action"], "created")
        self.assertTrue(result["verified"])
        self.assertEqual([c.args[0] for c in client.call.call_args_list], ["POST"] * 3)
        self.assertEqual(client.call.call_args_list[1].args[1], "/workspaces/prod/notebooks")

    def test_updates_existing_target_and_removes_source_identity_and_outputs(self):
        document = copy.deepcopy(self.document)
        document["cells"][1]["outputs"] = [{"output_type": "stream", "text": ["not copied"]}]
        document["cells"][1]["execution_count"] = 42
        source_response = {"definition": {"parts": [{
            "path": "notebook-content.ipynb", "payloadType": "InlineBase64",
            "payload": base64.b64encode(json.dumps(document).encode()).decode(),
        }]}}
        client = Mock()
        client.call.side_effect = [source_response, None, self.response]
        result = promote(client, "dev", "prod", "source", NOTEBOOK)
        self.assertEqual(result["action"], "updated")
        update = client.call.call_args_list[1]
        self.assertTrue(update.args[1].endswith(NOTEBOOK + "/updateDefinition"))
        self.assertEqual([p["path"] for p in update.args[2]["definition"]["parts"]],
                         ["notebook-content.ipynb"])
        copied = json.loads(base64.b64decode(update.args[2]["definition"]["parts"][0]["payload"]))
        self.assertEqual(copied["cells"][1]["outputs"], [])
        self.assertIsNone(copied["cells"][1]["execution_count"])

    def test_rejects_unrelated_source_and_mismatched_destination(self):
        changed = copy.deepcopy(self.document)
        changed["cells"][1]["source"] = ["print('different')"]
        changed_response = {"definition": definition_for(changed)}
        for responses in ([changed_response], [self.response, {"id": NOTEBOOK}, changed_response]):
            client = Mock()
            client.call.side_effect = responses
            with self.assertRaises((ValueError, RuntimeError)):
                promote(client, "dev", "prod", "source")

    @patch("promote_notebook.time.sleep")
    def test_waits_for_asynchronous_definition_and_fails_failed_operations(self, sleep):
        client = FabricClient("not-a-real-token")
        client._send = Mock(side_effect=[
            (202, {"x-ms-operation-id": NOTEBOOK}, None),
            (200, {}, {"status": "Running"}),
            (200, {}, {"status": "Succeeded"}),
            (200, {}, self.response),
        ])
        self.assertEqual(client.call("POST", "/test", {}), self.response)
        client._send.side_effect = [
            (202, {"x-ms-operation-id": NOTEBOOK}, None),
            (200, {}, {"status": "Failed"}),
        ]
        with self.assertRaises(RuntimeError):
            client.call("POST", "/test", {})


if __name__ == "__main__":
    unittest.main()
