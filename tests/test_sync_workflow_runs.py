"""Contract tests for the GitHub Actions workflow-runs synchronizer."""

from __future__ import annotations

import importlib.util
import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "sync-workflow-runs.py"
FIXTURES = Path(__file__).parent / "fixtures" / "workflow-runs"
NOW = datetime(2026, 12, 8, 12, 0, tzinfo=timezone.utc)


def load_module():
    spec = importlib.util.spec_from_file_location("sync_workflow_runs", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


class FakeResponse:
    def __init__(self, payload, status=200, headers=None):
        self.payload = payload
        self.status = status
        self.headers = headers or {}

    def read(self):
        return json.dumps(self.payload).encode("utf-8")

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False


class FakeTransport:
    def __init__(self, responses):
        self.responses = list(responses)
        self.requests = []

    def __call__(self, request, timeout=30):
        self.requests.append(request.full_url)
        response = self.responses.pop(0)
        if isinstance(response, BaseException):
            raise response
        return response


def run_payload(module, responses, repositories="repo-a", out=None):
    transport = FakeTransport(responses)
    target = out or Path(tempfile.mkdtemp()) / "workflow-runs.json"
    payload = module.sync_workflow_runs(
        org="appnextil",
        repositories=repositories,
        token="secret-token",
        out=target,
        now=NOW,
        open_url=transport,
        sleep=lambda _seconds: None,
        logger=lambda _message: None,
    )
    return payload, transport, target


class ScriptPresenceTests(unittest.TestCase):
    def test_sync_script_exists_for_workflow_runs_contract(self):
        self.assertTrue(SCRIPT.is_file())


class WorkflowRunSynchronizationTests(unittest.TestCase):
    def setUp(self):
        self.module = load_module()

    def test_keeps_all_event_types_and_applies_category_precedence(self):
        runs = json.loads((FIXTURES / "runs-events.json").read_text())
        jobs = [{"jobs": []} for _ in runs["workflow_runs"]]
        payload, transport, _ = run_payload(
            self.module,
            [FakeResponse(runs), FakeResponse({"workflow_runs": []}), *map(FakeResponse, jobs)],
        )
        self.assertEqual(len(payload["runs"]), 8)
        self.assertEqual(
            [run["category"] for run in payload["runs"]],
            ["development", "production", "development", "pr", "cron", "manual", "other", "other"],
        )
        self.assertEqual(len(transport.requests), 10)
        self.assertNotIn("branch=", transport.requests[0])
        self.assertNotIn("event=", transport.requests[0])
        self.assertNotIn("exclude_pull_requests", transport.requests[0])

    def test_sums_each_job_rounded_up_and_preserves_parallel_wall_duration(self):
        runs = {"workflow_runs": [run_fixture(1, started="2026-12-08T11:00:00Z", updated="2026-12-08T11:01:01Z")]}
        jobs = {"jobs": [job_fixture(1, 0), job_fixture(2, 1), job_fixture(3, 59), job_fixture(4, 60), job_fixture(5, 61)]}
        payload, _transport, _ = run_payload(self.module, [FakeResponse(runs), FakeResponse({"workflow_runs": []}), FakeResponse(jobs)])
        run = payload["runs"][0]
        self.assertEqual(run["activeDurationSeconds"], 61)
        self.assertEqual(run["billingMinutes"], 5)
        self.assertEqual([job["billingMinutes"] for job in run["jobs"]], [0, 1, 1, 1, 2])

    def test_keeps_jobs_from_previous_attempts(self):
        runs = {"workflow_runs": [run_fixture(20, attempt=2)]}
        jobs = {"jobs": [job_fixture(201, 61, attempt=1), job_fixture(202, 61, attempt=2)]}
        payload, transport, _ = run_payload(self.module, [FakeResponse(runs), FakeResponse({"workflow_runs": []}), FakeResponse(jobs)])
        self.assertEqual(payload["runs"][0]["billingMinutes"], 4)
        self.assertEqual([job["runAttempt"] for job in payload["runs"][0]["jobs"]], [1, 2])
        self.assertIn("filter=all", transport.requests[-1])

    def test_marks_running_and_queued_jobs_partial_without_counting_queued(self):
        runs = {"workflow_runs": [run_fixture(3, started="2026-12-08T11:00:00Z", updated=None, status="in_progress")]}
        running = job_fixture(31, None, completed=None, status="in_progress")
        running["started_at"] = "2026-12-08T11:59:01Z"
        queued = job_fixture(32, None, completed=None, status="queued")
        queued["started_at"] = None
        payload, _transport, _ = run_payload(self.module, [FakeResponse(runs), FakeResponse({"workflow_runs": []}), FakeResponse({"jobs": [running, queued]})])
        run = payload["runs"][0]
        self.assertEqual(run["jobsStatus"], "partial")
        self.assertEqual(run["billingMinutes"], 1)
        self.assertEqual(run["activeDurationSeconds"], 3600)

    def test_marks_completed_job_with_missing_dates_unavailable(self):
        runs = {"workflow_runs": [run_fixture(4, started=None, updated=None)]}
        broken = job_fixture(41, None)
        broken["started_at"] = None
        payload, _transport, _ = run_payload(self.module, [FakeResponse(runs), FakeResponse({"workflow_runs": []}), FakeResponse({"jobs": [broken]})])
        run = payload["runs"][0]
        self.assertIsNone(run["activeDurationSeconds"])
        self.assertEqual(run["jobsStatus"], "unavailable")
        self.assertIsNone(run["billingMinutes"])

    def test_keeps_completed_run_duration_unavailable_without_updated_at(self):
        runs = {"workflow_runs": [run_fixture(42, updated=None)]}
        payload, _transport, _ = run_payload(
            self.module,
            [
                FakeResponse(runs),
                FakeResponse({"workflow_runs": []}),
                FakeResponse({"jobs": []}),
            ],
        )
        self.assertIsNone(payload["runs"][0]["activeDurationSeconds"])

    def test_reads_two_run_pages_and_all_job_pages_then_applies_retention(self):
        recent = run_fixture(1)
        old = run_fixture(2, started="2026-10-01T00:00:00Z")
        jobs_first = {"jobs": [job_fixture(i, 1) for i in range(1, 101)]}
        jobs_second = {"jobs": [job_fixture(101, 1)]}
        payload, transport, _ = run_payload(
            self.module,
            [
                FakeResponse({"workflow_runs": [recent]}),
                FakeResponse({"workflow_runs": [old]}),
                FakeResponse(jobs_first),
                FakeResponse(jobs_second),
            ],
        )
        self.assertEqual(len(payload["runs"]), 1)
        self.assertEqual(len(payload["runs"][0]["jobs"]), 101)
        self.assertIn("page=2", transport.requests[3])

    def test_retries_once_for_transient_http_and_preserves_previous_file_on_failure(self):
        previous = '{"previous": true}\n'
        with tempfile.TemporaryDirectory() as directory:
            out = Path(directory) / "workflow-runs.json"
            out.write_text(previous)
            transport = FakeTransport([FakeResponse({}, status=500), FakeResponse({}, status=500)])
            with self.assertRaises(self.module.SyncError):
                self.module.sync_workflow_runs("appnextil", "repo-a", "secret-token", out, NOW, transport, lambda _s: None, lambda _m: None)
            self.assertEqual(out.read_text(), previous)
            self.assertEqual(len(transport.requests), 2)

    def test_retries_rate_limit_once_and_never_logs_secret_or_response_body(self):
        messages = []
        runs = {"workflow_runs": []}
        transport = FakeTransport([
            FakeResponse({"message": "sensitive response"}, status=429, headers={"Retry-After": "0"}),
            FakeResponse(runs), FakeResponse(runs),
        ])
        self.module.sync_workflow_runs("appnextil", "repo-a", "secret-token", Path(tempfile.mkdtemp()) / "out.json", NOW, transport, lambda _s: None, messages.append)
        self.assertEqual(len(transport.requests), 3)
        self.assertNotIn("secret-token", " ".join(messages))
        self.assertNotIn("sensitive response", " ".join(messages))

    def test_records_safe_operational_logs_per_repository(self):
        messages = []
        self.module.sync_workflow_runs(
            "appnextil",
            "repo-a",
            "secret-token",
            Path(tempfile.mkdtemp()) / "out.json",
            NOW,
            FakeTransport([
                FakeResponse({"workflow_runs": [run_fixture(1)]}),
                FakeResponse({"workflow_runs": []}),
                FakeResponse({"jobs": [job_fixture(1, 1)]}),
            ]),
            lambda _seconds: None,
            messages.append,
        )
        log = "\n".join(messages)
        self.assertIn("HTTP 200", log)
        self.assertIn("runs páginas=2", log)
        self.assertIn("jobs páginas=1", log)
        self.assertIn("duração=", log)
        self.assertNotIn("secret-token", log)
        self.assertNotIn("A change", log)

    def test_does_not_retry_permanent_http_errors(self):
        for status in (400, 401, 403, 404):
            with self.subTest(status=status):
                transport = FakeTransport([FakeResponse({}, status=status)])
                with self.assertRaises(self.module.SyncError):
                    self.module.sync_workflow_runs("appnextil", "repo-a", "secret-token", Path(tempfile.mkdtemp()) / "out.json", NOW, transport, lambda _s: None, lambda _m: None)
                self.assertEqual(len(transport.requests), 1)

    def test_rejects_boolean_identifiers_and_missing_contract_fields_before_publish(self):
        payload, _transport, _ = run_payload(
            self.module,
            [
                FakeResponse({"workflow_runs": [run_fixture(1)]}),
                FakeResponse({"workflow_runs": []}),
                FakeResponse({"jobs": [job_fixture(1, 1)]}),
            ],
        )
        payload["runs"][0]["id"] = True
        with self.assertRaises(self.module.SyncError):
            self.module.validate_payload(payload)
        payload["runs"][0]["id"] = 1
        del payload["runs"][0]["workflowName"]
        with self.assertRaises(self.module.SyncError):
            self.module.validate_payload(payload)
        invalid_run = run_fixture(2)
        invalid_run["run_attempt"] = True
        with self.assertRaises(self.module.SyncError):
            run_payload(
                self.module,
                [
                    FakeResponse({"workflow_runs": [invalid_run]}),
                    FakeResponse({"workflow_runs": []}),
                    FakeResponse({"jobs": []}),
                ],
            )

    def test_retries_408_network_and_invalid_schema_has_no_retry(self):
        for failure in (FakeResponse({}, status=408), TimeoutError("timeout")):
            with self.subTest(failure=type(failure).__name__):
                transport = FakeTransport([failure, FakeResponse({"workflow_runs": []}), FakeResponse({"workflow_runs": []})])
                self.module.sync_workflow_runs("appnextil", "repo-a", "secret-token", Path(tempfile.mkdtemp()) / "out.json", NOW, transport, lambda _s: None, lambda _m: None)
                self.assertEqual(len(transport.requests), 3)
        transport = FakeTransport([FakeResponse({"workflow_runs": "wrong"})])
        with self.assertRaises(self.module.SyncError):
            self.module.sync_workflow_runs("appnextil", "repo-a", "secret-token", Path(tempfile.mkdtemp()) / "out.json", NOW, transport, lambda _s: None, lambda _m: None)
        self.assertEqual(len(transport.requests), 1)

    def test_rejects_invalid_configuration_before_http(self):
        transport = FakeTransport([])
        with self.assertRaises(self.module.SyncError):
            self.module.sync_workflow_runs("", "", "", Path(tempfile.mkdtemp()) / "out.json", NOW, transport, lambda _s: None, lambda _m: None)
        self.assertEqual(transport.requests, [])


def run_fixture(identifier, started="2026-12-08T11:00:00Z", updated="2026-12-08T11:01:01Z", attempt=1, status="completed"):
    return {
        "id": identifier,
        "workflow_id": 99,
        "name": "CI",
        "run_number": identifier,
        "run_attempt": attempt,
        "display_title": "A change",
        "head_sha": f"{identifier:040d}",
        "head_branch": "development",
        "event": "push",
        "status": status,
        "conclusion": "success" if status == "completed" else None,
        "created_at": "2026-12-08T10:59:00Z",
        "run_started_at": started,
        "updated_at": updated,
        "html_url": f"https://github.com/appnextil/repo-a/actions/runs/{identifier}",
    }


def job_fixture(identifier, seconds, attempt=1, completed="2026-12-08T11:01:01Z", status="completed"):
    started = "2026-12-08T11:00:00Z"
    if seconds is not None:
        completed = (datetime(2026, 12, 8, 11, 0, tzinfo=timezone.utc) + timedelta(seconds=seconds)).isoformat().replace("+00:00", "Z")
    return {
        "id": identifier,
        "run_attempt": attempt,
        "name": f"job-{identifier}",
        "status": status,
        "conclusion": "success" if status == "completed" else None,
        "started_at": started,
        "completed_at": completed,
    }


if __name__ == "__main__":
    unittest.main()
