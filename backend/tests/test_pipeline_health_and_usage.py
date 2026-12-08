"""Unit tests for the pure parts of pipeline health and usage summaries."""

from datetime import UTC, datetime, timedelta

from app.services.pipeline_health import STUCK_AFTER, classify, issue_key, unalerted
from app.services.usage_report import summarize_usage

NOW = datetime(2026, 9, 30, 12, 0, tzinfo=UTC)
TITLES = {"job-1": "AI Engineer"}


def _iso(dt: datetime) -> str:
    return dt.isoformat()


def _app(app_id: str, created: datetime, **extra) -> dict:
    return {
        "id": app_id,
        "hiring_post_id": "job-1",
        "created_at": _iso(created),
        "candidates": {"full_name": "Asha", "email": "asha@example.com"},
        **extra,
    }


def test_recorded_failure_is_reported_with_its_error():
    apps = [
        _app(
            "a1",
            NOW - timedelta(minutes=2),
            screening_error="ValueError: Unsupported resume format: .txt",
            screening_failed_at=_iso(NOW - timedelta(minutes=1)),
        )
    ]
    issues = classify(apps, [], TITLES, now=NOW)
    assert [i["kind"] for i in issues] == ["screening_failed"]
    assert "Unsupported resume format" in issues[0]["detail"]
    assert issues[0]["job_title"] == "AI Engineer"


def test_applied_is_stuck_only_after_threshold():
    fresh = _app("fresh", NOW - timedelta(minutes=5))
    old = _app("old", NOW - STUCK_AFTER - timedelta(minutes=1))
    issues = classify([fresh, old], [], TITLES, now=NOW)
    assert [(i["kind"], i["application_id"]) for i in issues] == [("screening_stuck", "old")]


def test_works_without_failure_columns():
    # Before migration 027 the rows have no screening_* keys at all.
    issues = classify([_app("a1", NOW - timedelta(hours=3))], [], TITLES, now=NOW)
    assert issues[0]["kind"] == "screening_stuck"


def test_completed_interview_without_report():
    session = {
        "id": "s1",
        "application_id": "a1",
        "ended_at": _iso(NOW - timedelta(hours=1)),
        "interview_reports": None,
        "applications": {"hiring_post_id": "job-1", "candidates": [{"full_name": "Ravi"}]},
    }
    recent = {**session, "id": "s2", "ended_at": _iso(NOW - timedelta(minutes=3))}
    issues = classify([], [session, recent], TITLES, now=NOW)
    assert [(i["kind"], i["session_id"], i["candidate_name"]) for i in issues] == [
        ("evaluation_missing", "s1", "Ravi")
    ]


def test_session_ended_from_end_button_uses_started_at():
    # end_session() marks the session completed without setting ended_at.
    session = {
        "id": "s1",
        "application_id": "a1",
        "started_at": _iso(NOW - timedelta(minutes=40)),
        "ended_at": None,
        "interview_reports": [],
        "applications": {"hiring_post_id": "job-1", "candidates": {"full_name": "Ravi"}},
    }
    no_times = {**session, "id": "s2", "started_at": None}
    issues = classify([], [session, no_times], TITLES, now=NOW)
    assert [(i["session_id"], i["occurred_at"]) for i in issues] == [("s1", session["started_at"])]


def test_unalerted_skips_known_issues_and_realerts_repeat_failures():
    stuck = {
        "kind": "screening_stuck",
        "application_id": "a1",
        "session_id": None,
        "occurred_at": "t0",
    }
    failed = {
        "kind": "screening_failed",
        "application_id": "a2",
        "session_id": None,
        "occurred_at": "t1",
    }
    missing = {
        "kind": "evaluation_missing",
        "application_id": "a3",
        "session_id": "s3",
        "occurred_at": "t2",
    }
    issues = [stuck, failed, missing]

    assert unalerted(issues, set()) == issues
    already = {issue_key(i) for i in issues}
    assert unalerted(issues, already) == []

    failed_again = {**failed, "occurred_at": "t9"}
    assert unalerted([stuck, failed_again, missing], already) == [failed_again]


def test_summarize_usage_totals_and_breakdowns():
    since = datetime(2026, 9, 28, tzinfo=UTC)
    rows = [
        {
            "provider": "openai",
            "model": "gpt-4o-mini",
            "operation": "score_resume",
            "input_tokens": 1000,
            "output_tokens": 200,
            "cost_usd": "0.000270",
            "status": "success",
            "hiring_post_id": "job-1",
            "created_at": "2026-09-29T10:00:00+00:00",
        },
        {
            "provider": "deepgram",
            "model": "nova-2",
            "operation": "stt",
            "duration_seconds": 60,
            "cost_usd": 0.0043,
            "status": "success",
            "hiring_post_id": "job-1",
            "created_at": "2026-09-30T10:00:00+00:00",
        },
        {
            "provider": "openai",
            "model": "gpt-4o-mini",
            "operation": "score_resume",
            "cost_usd": 0,
            "status": "error",
            "hiring_post_id": None,
            "created_at": "2026-09-30T11:00:00+00:00",
        },
    ]
    summary = summarize_usage(rows, since=since, until=NOW, job_titles=TITLES)

    assert summary["total_calls"] == 3
    assert summary["error_calls"] == 1
    assert summary["total_cost_usd"] == 0.00457
    assert [d["date"] for d in summary["by_day"]] == ["2026-09-28", "2026-09-29", "2026-09-30"]
    assert [d["cost_usd"] for d in summary["by_day"]] == [0.0, 0.00027, 0.0043]
    assert summary["by_provider"][0]["provider"] == "deepgram"

    score = next(o for o in summary["by_operation"] if o["operation"] == "score_resume")
    assert (score["calls"], score["errors"], score["input_tokens"]) == (2, 1, 1000)

    jobs = {j["title"]: j["calls"] for j in summary["by_job"]}
    assert jobs == {"AI Engineer": 2, "Not tied to a job": 1}


def test_summarize_usage_empty_period():
    summary = summarize_usage([], since=NOW - timedelta(days=6), until=NOW)
    assert summary["total_cost_usd"] == 0
    assert len(summary["by_day"]) == 7


def test_per_question_evaluation_calls_are_grouped():
    rows = [
        {
            "provider": "openai",
            "operation": f"evaluate:score_q{n}",
            "cost_usd": 0.01,
            "status": "success",
            "created_at": "2026-09-30T10:00:00+00:00",
        }
        for n in (1, 2, 10)
    ] + [
        {
            "provider": "openai",
            "operation": "evaluate:synthesis",
            "cost_usd": 0.02,
            "status": "success",
            "created_at": "2026-09-30T10:00:00+00:00",
        }
    ]
    summary = summarize_usage(rows, since=NOW - timedelta(days=1), until=NOW)
    ops = {o["operation"]: o["calls"] for o in summary["by_operation"]}
    assert ops == {"evaluate:score_question": 3, "evaluate:synthesis": 1}


class _FakeRedis:
    def __init__(self):
        self.sets: dict[str, set[str]] = {}
        self.locks: set[str] = set()

    def set(self, key, value, nx=False, ex=None):
        if nx and key in self.locks:
            return None
        self.locks.add(key)
        return True

    def delete(self, key):
        self.locks.discard(key)
        self.sets.pop(key, None)

    def exists(self, key):
        return 1 if key in self.locks else 0

    def smembers(self, key):
        return set(self.sets.get(key, set()))

    def sadd(self, key, *values):
        self.sets.setdefault(key, set()).update(values)

    def pipeline(self):
        return self

    def execute(self):
        return []


def test_run_alert_check_emails_each_issue_once(monkeypatch):
    import sys
    import types

    from app.services import pipeline_health as ph

    stuck = {
        "kind": "screening_stuck",
        "application_id": "a1",
        "session_id": None,
        "occurred_at": "t0",
    }
    current = {"issues": [stuck]}
    sent: list[list[dict]] = []
    fail_send = {"on": False}

    def send_pipeline_alert(recipients, issues):
        if fail_send["on"]:
            raise RuntimeError("resend down")
        sent.append(issues)

    monkeypatch.setitem(
        sys.modules,
        "app.services.email",
        types.SimpleNamespace(send_pipeline_alert=send_pipeline_alert),
    )
    redis = _FakeRedis()
    monkeypatch.setattr(ph, "_redis", lambda: redis)
    monkeypatch.setattr(ph, "worker_alive", lambda: True)
    monkeypatch.setattr(ph, "_all_rows", lambda build: [{"id": "org1"}])
    monkeypatch.setattr(ph, "find_issues", lambda org_id: list(current["issues"]))
    monkeypatch.setattr(ph, "_auth_emails", lambda: {"u1": "admin@example.com"})
    monkeypatch.setattr(ph, "_active_admin_user_ids", lambda org_id: {"u1"})

    assert ph.run_alert_check() == 1
    assert ph.run_alert_check() == 0  # same issue, already alerted
    assert sent == [[stuck]]

    failed = {
        "kind": "screening_failed",
        "application_id": "a2",
        "session_id": None,
        "occurred_at": "t1",
    }
    current["issues"] = [stuck, failed]
    fail_send["on"] = True
    assert ph.run_alert_check() == 0  # send failed: nothing recorded
    fail_send["on"] = False
    assert ph.run_alert_check() == 1  # retried next run, only the new issue
    assert sent[-1] == [failed]

    current["issues"] = []  # both resolved
    ph.run_alert_check()
    current["issues"] = [stuck]  # stuck again later: alerted again
    assert ph.run_alert_check() == 1
    assert ph._ALERT_LOCK_KEY not in redis.locks  # lock released


def test_run_alert_check_alerts_once_while_worker_is_down(monkeypatch):
    import sys
    import types

    from app.services import pipeline_health as ph

    alive = {"on": False}
    down_alerts: list[list[str]] = []
    issue_alerts: list[list[dict]] = []
    monkeypatch.setitem(
        sys.modules,
        "app.services.email",
        types.SimpleNamespace(
            send_worker_down_alert=lambda recipients: down_alerts.append(recipients),
            send_pipeline_alert=lambda recipients, issues: issue_alerts.append(issues),
        ),
    )
    redis = _FakeRedis()
    monkeypatch.setattr(ph, "_redis", lambda: redis)
    monkeypatch.setattr(ph, "worker_alive", lambda: alive["on"])
    monkeypatch.setattr(ph, "_all_rows", lambda build: [{"id": "org1"}, {"id": "org2"}])
    stuck = {
        "kind": "screening_stuck",
        "application_id": "a1",
        "session_id": None,
        "occurred_at": "t0",
    }
    monkeypatch.setattr(ph, "find_issues", lambda org_id: [stuck] if org_id == "org1" else [])
    monkeypatch.setattr(
        ph, "_auth_emails", lambda: {"u1": "one@example.com", "u2": "two@example.com"}
    )
    monkeypatch.setattr(
        ph, "_active_admin_user_ids", lambda org_id: {"u1"} if org_id == "org1" else {"u1", "u2"}
    )

    # Down: one worker alert to every org's admins, and the per-org check still runs.
    assert ph.run_alert_check() == 2
    assert down_alerts == [["one@example.com", "two@example.com"]]
    assert issue_alerts == [[stuck]]
    assert ph.run_alert_check() == 0  # still down: not repeated

    alive["on"] = True
    assert ph.run_alert_check() == 0  # recovered: nothing new
    alive["on"] = False
    assert ph.run_alert_check() == 1  # down again later: alerted again
    assert len(down_alerts) == 2
