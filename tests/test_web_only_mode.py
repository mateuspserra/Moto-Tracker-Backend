import unittest
from unittest.mock import patch

from app import app, dispatch_task


class WebOnlyModeTestCase(unittest.TestCase):
    def setUp(self):
        self.client = app.test_client()

    def test_dispatch_task_falls_back_inline_on_delay_error(self):
        class DummyTask:
            name = "dummy.task"

            def __init__(self):
                self.called = False

            def delay(self, *args, **kwargs):
                raise RuntimeError("broker offline")

            def __call__(self, *args, **kwargs):
                self.called = True
                return {"ok": True, "args": args}

        task = DummyTask()
        result = dispatch_task(task, "abc")

        self.assertTrue(task.called)
        self.assertEqual(result["args"], ("abc",))

    def test_health_no_longer_triggers_inline_expiry_hook(self):
        with patch("app._run_inline_expiry_sweep_if_due") as inline_sweep:
            response = self.client.get("/health")

        self.assertEqual(response.status_code, 200)
        inline_sweep.assert_not_called()

    def test_ops_inline_expiry_endpoint_triggers_inline_sweep(self):
        with patch("app._run_inline_expiry_sweep_if_due") as inline_sweep:
            response = self.client.get("/api/ops/inline-expiry-sweep")

        self.assertEqual(response.status_code, 200)
        inline_sweep.assert_called_once()


if __name__ == "__main__":
    unittest.main()
