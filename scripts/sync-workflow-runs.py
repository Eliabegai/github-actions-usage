#!/usr/bin/env python3
"""Synchronize GitHub Actions workflow runs into the public dashboard contract."""

from __future__ import annotations

import argparse
import json
import math
import os
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

API_ROOT = "https://api.github.com"
API_VERSION = "2022-11-28"
RETENTION_DAYS = 30
RUN_PAGES = (1, 2)


class SyncError(RuntimeError):
    """Raised when the complete workflow-runs snapshot cannot be produced."""


def parse_utc(value: object) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return None
    return parsed.astimezone(timezone.utc)


def utc_string(value: datetime | None) -> str | None:
    if value is None:
        return None
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def require_string(value: object, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise SyncError(f"Resposta da API sem {field} válido")
    return value.strip()


def is_strict_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def normalize_attempt(value: object, field: str) -> int:
    if value is None:
        return 1
    if not is_strict_int(value) or value < 1:
        raise SyncError(f"{field} sem inteiro positivo")
    return value


def normalize_repositories(raw: str) -> list[str]:
    repositories: list[str] = []
    seen: set[str] = set()
    for part in raw.split(","):
        repository = part.strip()
        if repository and repository not in seen:
            repositories.append(repository)
            seen.add(repository)
    return repositories


def category_for(branch: str | None, event: str) -> str:
    if branch == "development":
        return "development"
    if branch == "main":
        return "production"
    if event in {"pull_request", "pull_request_target"}:
        return "pr"
    if event == "schedule":
        return "cron"
    if event == "workflow_dispatch":
        return "manual"
    return "other"


class GitHubClient:
    def __init__(self, token: str, open_url: Callable = urlopen, sleep: Callable = time.sleep, logger: Callable = print):
        self.token = token
        self.open_url = open_url
        self.sleep = sleep
        self.logger = logger

    def get_json(self, path: str, query: dict[str, object]) -> dict:
        url = f"{API_ROOT}{path}?{urlencode(query)}"
        endpoint = f"{path}?{urlencode(query)}"
        for attempt in range(2):
            request = Request(url, headers={
                "Accept": "application/vnd.github+json",
                "Authorization": f"Bearer {self.token}",
                "X-GitHub-Api-Version": API_VERSION,
            })
            try:
                with self.open_url(request, timeout=30) as response:
                    status = getattr(response, "status", response.getcode() if hasattr(response, "getcode") else 200)
                    headers = getattr(response, "headers", {})
                    body = response.read()
                if status < 200 or status >= 300:
                    retry_delay = self._retry_delay(status, headers)
                    if attempt == 0 and retry_delay is not None:
                        self.sleep(retry_delay)
                        continue
                    self.logger(f"GitHub API {endpoint} retornou HTTP {status}")
                    raise SyncError(f"GitHub API retornou HTTP {status}")
                self.logger(f"GitHub API {endpoint} HTTP {status}")
                try:
                    decoded = json.loads(body.decode("utf-8"))
                except (UnicodeDecodeError, json.JSONDecodeError) as error:
                    raise SyncError("GitHub API retornou JSON inválido") from error
                if not isinstance(decoded, dict):
                    raise SyncError("GitHub API retornou schema inválido")
                return decoded
            except HTTPError as error:
                headers = error.headers or {}
                retry_delay = self._retry_delay(error.code, headers)
                if attempt == 0 and retry_delay is not None:
                    self.sleep(retry_delay)
                    continue
                self.logger(f"GitHub API {endpoint} retornou HTTP {error.code}")
                raise SyncError(f"GitHub API retornou HTTP {error.code}") from error
            except (URLError, TimeoutError, OSError) as error:
                if attempt == 0:
                    self.sleep(2)
                    continue
                self.logger(f"Falha de rede ao consultar {endpoint}")
                raise SyncError("Falha de rede ao consultar GitHub API") from error
        raise SyncError("Falha inesperada ao consultar GitHub API")

    @staticmethod
    def _retry_delay(status: int, headers: object) -> int | None:
        if status in {408} or 500 <= status <= 599:
            return 2
        if status not in {403, 429}:
            return None
        get_header = getattr(headers, "get", lambda _key, _default=None: _default)
        retry_after = get_header("Retry-After")
        if retry_after is not None:
            try:
                return max(0, int(retry_after))
            except (TypeError, ValueError):
                return None
        reset = get_header("X-RateLimit-Reset")
        if reset is not None:
            try:
                return max(0, int(float(reset) - time.time()))
            except (TypeError, ValueError):
                return None
        return None


def fetch_runs(client: GitHubClient, org: str, repository: str) -> list[dict]:
    collected: list[dict] = []
    for page in RUN_PAGES:
        payload = client.get_json(
            f"/repos/{org}/{repository}/actions/runs", {"per_page": 100, "page": page}
        )
        runs = payload.get("workflow_runs")
        if not isinstance(runs, list) or not all(isinstance(run, dict) for run in runs):
            raise SyncError("Resposta de workflow runs com schema inválido")
        collected.extend(runs)
    client.logger(f"Repositório {repository}: runs páginas=2 runs={len(collected)}")
    return collected[:200]


def fetch_jobs(client: GitHubClient, org: str, repository: str, run_id: int) -> list[dict]:
    jobs: list[dict] = []
    page = 1
    while True:
        payload = client.get_json(
            f"/repos/{org}/{repository}/actions/runs/{run_id}/jobs",
            {"filter": "all", "per_page": 100, "page": page},
        )
        page_jobs = payload.get("jobs")
        if not isinstance(page_jobs, list) or not all(isinstance(job, dict) for job in page_jobs):
            raise SyncError("Resposta de jobs com schema inválido")
        jobs.extend(page_jobs)
        if len(page_jobs) < 100:
            client.logger(f"Repositório {repository}: jobs páginas={page} jobs={len(jobs)}")
            return jobs
        page += 1


def normalize_job(raw: dict, fetched_at: datetime) -> tuple[dict, str]:
    identifier = raw.get("id")
    if not is_strict_int(identifier):
        raise SyncError("Job sem id inteiro")
    started = parse_utc(raw.get("started_at"))
    completed = parse_utc(raw.get("completed_at"))
    status = require_string(raw.get("status"), "status do job")
    is_completed = status == "completed"
    state = "complete"
    duration: int | None = None
    minutes: int | None = None
    if is_completed and (started is None or completed is None):
        state = "unavailable"
    elif started is not None:
        end = completed if is_completed else fetched_at
        duration = max(0, int((end - started).total_seconds()))
        minutes = math.ceil(duration / 60)
        if not is_completed:
            state = "partial"
    elif not is_completed:
        state = "partial"
    return ({
        "id": identifier,
        "runAttempt": normalize_attempt(raw.get("run_attempt"), "run_attempt do job"),
        "name": require_string(raw.get("name"), "nome do job"),
        "status": status,
        "conclusion": raw.get("conclusion") if isinstance(raw.get("conclusion"), str) else None,
        "startedAt": utc_string(started),
        "completedAt": utc_string(completed),
        "durationSeconds": duration,
        "billingMinutes": minutes,
    }, state)


def display_title(raw: dict, run_number: int) -> str:
    title = raw.get("display_title")
    if isinstance(title, str) and title.strip():
        return title.strip()
    commit = raw.get("head_commit")
    message = commit.get("message") if isinstance(commit, dict) else None
    if isinstance(message, str) and message.strip():
        return message.strip().splitlines()[0]
    sha = raw.get("head_sha")
    if isinstance(sha, str) and sha:
        return sha[:12]
    return f"Run #{run_number}"


def normalize_run(repository: str, raw: dict, raw_jobs: list[dict], fetched_at: datetime) -> dict:
    identifier = raw.get("id")
    workflow_id = raw.get("workflow_id")
    run_number = raw.get("run_number")
    if not all(is_strict_int(value) for value in (identifier, workflow_id, run_number)):
        raise SyncError("Run sem identificador inteiro")
    created = parse_utc(raw.get("created_at"))
    if created is None:
        raise SyncError("Run sem created_at UTC válido")
    started = parse_utc(raw.get("run_started_at"))
    updated = parse_utc(raw.get("updated_at"))
    branch_value = raw.get("head_branch")
    branch = branch_value.strip() if isinstance(branch_value, str) and branch_value.strip() else None
    event = require_string(raw.get("event"), "evento da run")
    status = require_string(raw.get("status"), "status da run")
    jobs: list[dict] = []
    jobs_state = "complete"
    for raw_job in raw_jobs:
        job, state = normalize_job(raw_job, fetched_at)
        jobs.append(job)
        if state == "unavailable":
            jobs_state = "unavailable"
        elif state == "partial" and jobs_state == "complete":
            jobs_state = "partial"
    active = None
    if started is not None:
        end = updated if status == "completed" else fetched_at
        if end is not None:
            active = max(0, int((end - started).total_seconds()))
    billing = None if jobs_state == "unavailable" else sum(job["billingMinutes"] or 0 for job in jobs)
    workflow_name = raw.get("name")
    if not isinstance(workflow_name, str) or not workflow_name.strip():
        workflow_name = "(workflow sem nome)"
    sha = raw.get("head_sha")
    return {
        "id": identifier,
        "repository": repository,
        "workflowId": workflow_id,
        "workflowName": workflow_name.strip(),
        "runNumber": run_number,
        "runAttempt": normalize_attempt(raw.get("run_attempt"), "run_attempt da run"),
        "displayTitle": display_title(raw, run_number),
        "headSha": sha if isinstance(sha, str) and sha else None,
        "headBranch": branch,
        "event": event,
        "category": category_for(branch, event),
        "status": status,
        "conclusion": raw.get("conclusion") if isinstance(raw.get("conclusion"), str) else None,
        "createdAt": utc_string(created),
        "startedAt": utc_string(started),
        "updatedAt": utc_string(updated),
        "activeDurationSeconds": active,
        "billingMinutes": billing,
        "jobsStatus": jobs_state,
        "jobs": jobs,
        "htmlUrl": require_string(raw.get("html_url"), "html_url da run"),
    }


def validate_payload(payload: dict) -> None:
    def required_string(value: object, field: str) -> None:
        if not isinstance(value, str) or not value.strip():
            raise SyncError(f"{field} local inválido")

    def optional_string(value: object, field: str) -> None:
        if value is not None and not isinstance(value, str):
            raise SyncError(f"{field} local inválido")

    def utc_datetime(value: object, field: str, nullable: bool = False) -> None:
        if value is None and nullable:
            return
        if not isinstance(value, str) or not value.endswith("Z") or parse_utc(value) is None:
            raise SyncError(f"{field} local inválido")

    def optional_nonnegative_integer(value: object, field: str) -> None:
        if value is not None and (not is_strict_int(value) or value < 0):
            raise SyncError(f"{field} local inválido")

    if not is_strict_int(payload.get("schemaVersion")) or payload["schemaVersion"] != 1:
        raise SyncError("Schema local inválido")
    utc_datetime(payload.get("fetchedAt"), "fetchedAt")
    required_string(payload.get("organization"), "organization")
    retention = payload.get("retention")
    if not isinstance(retention, dict):
        raise SyncError("Retenção local inválida")
    if retention.get("maxRunsPerRepository") != 200 or not is_strict_int(retention["maxRunsPerRepository"]):
        raise SyncError("Limite local inválido")
    utc_datetime(retention.get("startedAfter"), "startedAfter")
    repositories = payload.get("repositories")
    runs = payload.get("runs")
    if not isinstance(repositories, list) or not repositories or not all(isinstance(repository, str) and repository.strip() for repository in repositories):
        raise SyncError("Repositórios locais inválidos")
    if not isinstance(runs, list):
        raise SyncError("Runs locais inválidas")
    for run in runs:
        if not isinstance(run, dict):
            raise SyncError("Run local inválida")
        for field in ("id", "workflowId", "runNumber"):
            if not is_strict_int(run.get(field)) or run[field] < 0:
                raise SyncError(f"{field} da run inválido")
        if not is_strict_int(run.get("runAttempt")) or run["runAttempt"] < 1:
            raise SyncError("runAttempt da run inválido")
        for field in ("repository", "workflowName", "displayTitle", "event", "status", "htmlUrl"):
            required_string(run.get(field), field)
        if run["repository"] not in repositories:
            raise SyncError("Repositório da run não configurado")
        optional_string(run.get("headSha"), "headSha")
        optional_string(run.get("headBranch"), "headBranch")
        optional_string(run.get("conclusion"), "conclusion")
        if run.get("category") not in {"development", "production", "pr", "cron", "manual", "other"}:
            raise SyncError("Categoria da run inválida")
        utc_datetime(run.get("createdAt"), "createdAt")
        utc_datetime(run.get("startedAt"), "startedAt", nullable=True)
        utc_datetime(run.get("updatedAt"), "updatedAt", nullable=True)
        optional_nonnegative_integer(run.get("activeDurationSeconds"), "activeDurationSeconds")
        optional_nonnegative_integer(run.get("billingMinutes"), "billingMinutes")
        if run.get("jobsStatus") not in {"complete", "partial", "unavailable"}:
            raise SyncError("Estado de jobs inválido")
        jobs = run.get("jobs")
        if not isinstance(jobs, list):
            raise SyncError("Jobs locais inválidos")
        for job in jobs:
            if not isinstance(job, dict):
                raise SyncError("Job local inválido")
            if not is_strict_int(job.get("id")) or job["id"] < 0:
                raise SyncError("id do job inválido")
            if not is_strict_int(job.get("runAttempt")) or job["runAttempt"] < 1:
                raise SyncError("runAttempt do job inválido")
            for field in ("name", "status"):
                required_string(job.get(field), field)
            optional_string(job.get("conclusion"), "conclusion")
            utc_datetime(job.get("startedAt"), "startedAt", nullable=True)
            utc_datetime(job.get("completedAt"), "completedAt", nullable=True)
            optional_nonnegative_integer(job.get("durationSeconds"), "durationSeconds")
            optional_nonnegative_integer(job.get("billingMinutes"), "billingMinutes")


def sync_workflow_runs(org: str, repositories: str, token: str, out: Path, now: datetime, open_url: Callable = urlopen, sleep: Callable = time.sleep, logger: Callable = print) -> dict:
    org = org.strip()
    token = token.strip()
    normalized_repositories = normalize_repositories(repositories)
    if not org or not token or not normalized_repositories:
        raise SyncError("ORG_SLUG, MONITORED_REPOSITORIES e ACTIONS_READ_PAT são obrigatórios")
    fetched_at = now.astimezone(timezone.utc)
    client = GitHubClient(token, open_url, sleep, logger)
    cutoff = fetched_at - timedelta(days=RETENTION_DAYS)
    all_runs: list[dict] = []
    for repository in normalized_repositories:
        repository_started = time.monotonic()
        raw_runs = fetch_runs(client, org, repository)
        retained = []
        for raw in raw_runs:
            timestamp = parse_utc(raw.get("run_started_at")) or parse_utc(raw.get("created_at"))
            if timestamp is None:
                raise SyncError("Run sem datas válidas")
            if timestamp >= cutoff:
                retained.append(raw)
        def with_jobs(raw: dict) -> tuple[dict, list[dict]]:
            identifier = raw.get("id")
            if not is_strict_int(identifier):
                raise SyncError("Run sem id inteiro")
            return raw, fetch_jobs(client, org, repository, identifier)
        with ThreadPoolExecutor(max_workers=4) as executor:
            collected = list(executor.map(with_jobs, retained))
        normalized_runs = [normalize_run(repository, raw, jobs, fetched_at) for raw, jobs in collected]
        all_runs.extend(normalized_runs)
        job_count = sum(len(run["jobs"]) for run in normalized_runs)
        duration_seconds = round(time.monotonic() - repository_started, 3)
        logger(
            f"Repositório {repository}: retidas={len(retained)} jobs={job_count} "
            f"duração={duration_seconds}s"
        )
    all_runs.sort(key=lambda run: (run["startedAt"] is not None, run["startedAt"] or run["createdAt"]), reverse=True)
    payload = {
        "schemaVersion": 1,
        "fetchedAt": utc_string(fetched_at),
        "organization": org,
        "retention": {
            "maxRunsPerRepository": 200,
            "startedAfter": utc_string(cutoff),
        },
        "repositories": normalized_repositories,
        "runs": all_runs,
    }
    validate_payload(payload)
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary_name = tempfile.mkstemp(prefix=f".{out.name}.", suffix=".tmp", dir=out.parent)
    temporary = Path(temporary_name)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            json.dump(payload, stream, indent=2)
            stream.write("\n")
        validate_payload(json.loads(temporary.read_text(encoding="utf-8")))
        temporary.replace(out)
    except Exception:
        temporary.unlink(missing_ok=True)
        raise
    logger(f"Sincronizados {len(all_runs)} workflow runs em {len(normalized_repositories)} repositórios")
    return payload


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", default="data/workflow-runs.json")
    args = parser.parse_args()
    try:
        sync_workflow_runs(
            os.environ.get("ORG_SLUG", ""),
            os.environ.get("MONITORED_REPOSITORIES", ""),
            os.environ.get("ACTIONS_READ_PAT", ""),
            Path(args.out),
            datetime.now(timezone.utc),
        )
    except SyncError as error:
        print(f"::error::{error}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
