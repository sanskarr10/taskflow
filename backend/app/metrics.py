from prometheus_client import Counter, Histogram

REQUESTS = Counter("taskflow_http_requests_total", "HTTP requests handled", ["method", "path", "status"])
LATENCY = Histogram(
    "taskflow_http_request_duration_seconds",
    "HTTP request latency in seconds",
    ["method", "path"],
    buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5),
)
LOGINS = Counter("taskflow_logins_total", "Login attempts by outcome", ["result"])
TASKS_CREATED = Counter("taskflow_tasks_created_total", "Tasks created")
TASKS_COMPLETED = Counter("taskflow_tasks_completed_total", "Tasks moved to done")
