import asyncio
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock, patch

from fastapi import Request

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import main


class RemovedEmailFeaturesTests(unittest.TestCase):
    def test_notification_status_and_handover_routes_are_not_registered(self):
        paths = {
            route.path
            for route in main.app.routes
            if hasattr(route, "path")
        }

        self.assertNotIn("/api/review-runs/{run_id}/notifications", paths)
        self.assertFalse(any(path.startswith("/api/handover-email") for path in paths))
        self.assertFalse(any("/handover-email" in path for path in paths))
        self.assertFalse(any("system-information-profile" in path for path in paths))

    def test_force_pass_schedules_email_without_returning_send_status(self):
        previous_dispatcher = getattr(main.app.state, "notification_dispatcher", None)
        dispatcher = SimpleNamespace(schedule=Mock())
        main.app.state.notification_dispatcher = dispatcher
        request = Request({
            "type": "http",
            "asgi": {"version": "3.0"},
            "http_version": "1.1",
            "method": "POST",
            "scheme": "http",
            "path": "/api/systems/1/force-pass",
            "raw_path": b"/api/systems/1/force-pass",
            "query_string": b"",
            "headers": [],
            "server": ("testserver", 80),
            "client": ("testclient", 50000),
            "root_path": "",
            "app": main.app,
            "path_params": {"system_id": 1},
        })
        session_factory = MagicMock()
        session_factory.return_value.__enter__.return_value = object()
        session_factory.return_value.__exit__.return_value = False

        try:
            with patch.object(main, "SessionLocal", session_factory), patch.object(
                main,
                "force_pass_system",
                return_value={"run": {"id": 42}, "message": "temporary"},
            ):
                result = asyncio.run(main.force_pass_system_review(1, request))
        finally:
            if previous_dispatcher is None:
                del main.app.state.notification_dispatcher
            else:
                main.app.state.notification_dispatcher = previous_dispatcher

        dispatcher.schedule.assert_called_once_with(42)
        self.assertNotIn("notification", result)
        self.assertEqual(result["message"], "已人工确认通过。")


if __name__ == "__main__":
    unittest.main()
