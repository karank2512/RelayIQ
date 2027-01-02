"""Integration: the async path on real Redis. A job queued through the API has to reach a
worker process over the Celery broker and come back finished."""

import subprocess  # noqa: S404
import sys
import time
from pathlib import Path

from relayiq.workers.celery_app import celery_app

API_ROOT = Path(__file__).resolve().parents[2]
WAITING = ("received", "queued", "running")
WORKER = [
    sys.executable, "-m", "celery", "-A", "relayiq.workers.celery_app", "worker",
    "--pool", "solo", "-Q", "enrichment,sync", "-l", "info",
    "--without-gossip", "--without-mingle", "--without-heartbeat",
]


def test_broker_connection_opens_on_redis():
    with celery_app.connection_for_write() as conn:
        conn.ensure_connection(max_retries=1, timeout=5)
        assert conn.connected
        assert conn.default_channel.client.ping()


def test_async_job_is_run_by_a_worker_process(client, env, helpers, contact_pool):
    # Queue first, start the worker second: the job has to wait in the broker and be
    # picked up by a process that was not running when it was submitted.
    r = helpers.enrich(client, env, helpers.contact_payload(next(contact_pool)),
                       ["job_title"], mode="async")
    assert r.status_code == 201, r.text
    job = r.json()

    worker = subprocess.Popen(  # noqa: S603
        WORKER, cwd=API_ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
    )
    try:
        deadline = time.monotonic() + 90
        while job["status"] in WAITING and worker.poll() is None and time.monotonic() < deadline:
            time.sleep(0.25)
            job = client.get(f"/v1/enrichment/jobs/{job['id']}", headers=env.headers()).json()
    finally:
        worker.terminate()
        try:
            output, _ = worker.communicate(timeout=30)
        except subprocess.TimeoutExpired:
            worker.kill()
            output, _ = worker.communicate()

    assert job["status"] not in (*WAITING, "failed"), f"job {job['status']}\n{output[-3000:]}"
    assert "ready." in output, output[-3000:]
