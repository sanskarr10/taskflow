import json
import logging

from app.logging_config import JsonFormatter


def test_health_and_ready(client):
    assert client.get("/health").json() == {"status": "ok"}
    assert client.get("/ready").json() == {"status": "ready"}


def test_request_id_is_generated_echoed_and_sanitised(client):
    generated = client.get("/health").headers["X-Request-ID"]
    assert len(generated) == 16
    assert client.get("/health", headers={"X-Request-ID": "trace-123"}).headers["X-Request-ID"] == "trace-123"
    hostile = client.get("/health", headers={"X-Request-ID": "bad id\twith spaces"}).headers["X-Request-ID"]
    assert hostile != "bad id\twith spaces" and len(hostile) == 16


def test_prometheus_metrics(client, alice):
    alice.make_task(title="counted")
    alice.list_tasks()
    client.post("/api/auth/login", data={"username": alice.email, "password": "wrong-password"})
    text = client.get("/metrics").text

    # Route templates (not raw URLs) keep label cardinality bounded.
    assert 'path="/api/workspaces/{workspace_id}/tasks"' in text
    assert 'taskflow_http_requests_total{method="GET",path="/api/workspaces/{workspace_id}/tasks",status="200"}' in text
    assert "taskflow_http_request_duration_seconds_bucket" in text
    assert 'taskflow_logins_total{result="failure"}' in text
    assert "taskflow_tasks_created_total" in text
    assert f"/api/workspaces/{alice.workspace_id}/tasks" not in text


def test_unknown_routes_share_one_metric_label(client):
    client.get("/definitely/not/here/1")
    client.get("/definitely/not/here/2")
    assert 'path="unmatched"' in client.get("/metrics").text


def test_json_log_format():
    record = logging.LogRecord("taskflow", logging.INFO, __file__, 1, "request", None, None)
    record.request_id, record.status, record.duration_ms = "abc", 200, 1.5
    line = json.loads(JsonFormatter().format(record))
    assert line["msg"] == "request" and line["request_id"] == "abc" and line["status"] == 200
    assert line["level"] == "INFO" and line["ts"].endswith("+00:00")
