import tempfile
import unittest

from backend.coseat.api import create_app


class CoseatApiV2ContractTests(unittest.TestCase):
    def test_versioned_backend_routes_are_registered(self):
        with tempfile.TemporaryDirectory() as data_dir:
            app = create_app(data_dir)
            schema = app.openapi()
        self.assertEqual(schema["info"]["title"], "COSEAT API")
        self.assertEqual(schema["info"]["version"], "2.0.0")
        paths = schema["paths"]
        expected = (
            "/api/v2/setup",
            "/api/v2/local/pair",
            "/api/v2/local/claim",
            "/api/v2/local/logout",
            "/api/v2/workspaces/{workspace_id}/goals",
            "/api/v2/goals/{goal_id}",
            "/api/v2/goals/{goal_id}/messages",
            "/api/v2/goals/{goal_id}/messages/{message_id}",
            "/api/v2/goals/{goal_id}/tasks",
            "/api/v2/tasks/{task_id}",
            "/api/v2/goals/{goal_id}/decisions",
            "/api/v2/inbox",
            "/api/v2/obligations/{obligation_id}/accept",
            "/api/v2/obligations/{obligation_id}/respond",
            "/api/v2/goals/{goal_id}/checkpoints",
            "/api/v2/goals/{goal_id}/context-bundles",
            "/api/v2/workspaces/{workspace_id}/authorization-proposals",
            "/api/v2/authorization-proposals/{proposal_id}/decision",
            "/api/v2/events",
        )
        for path in expected:
            self.assertIn(path, paths, path)
        self.assertIn('get', paths['/api/v2/goals/{goal_id}/messages'])
        self.assertIn('post', paths['/api/v2/goals/{goal_id}/messages'])


if __name__ == "__main__":
    unittest.main()
