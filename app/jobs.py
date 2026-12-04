"""Background jobs: a small in-process queue with worker threads, for slow work (company checks, research,
board warm-ups) so an API request never waits on it.

Why not Celery/RQ/Kafka: one user, one process, a few jobs an hour. A queue.Queue and two threads cover it with no
broker to run. The upgrade path (docs/ARCHITECTURE.md): the same submit()/status() interface backed by Redis + RQ or
a Postgres table with SKIP LOCKED, once jobs must survive restarts or run on several machines.

- submit(kind, key, fn, *args): one job per key at a time; submitting a key that is queued or running returns
  that job instead of starting another (dedupe).
- Results are kept for RESULT_TTL so the UI can poll /api/jobs/{id}; jobs are lost on restart (by design here).
"""
from __future__ import annotations

import itertools
import logging
import queue
import threading
import time
from dataclasses import dataclass, field

log = logging.getLogger("internrank.jobs")
RESULT_TTL = 3600


@dataclass
class Job:
    id: int
    kind: str
    key: str
    status: str = "queued"            # queued | running | done | failed
    result: object = None
    error: str | None = None
    created: float = field(default_factory=time.time)
    finished: float | None = None

    def public(self) -> dict:
        return {"id": self.id, "kind": self.kind, "status": self.status, "result": self.result, "error": self.error,
                "seconds": round((self.finished or time.time()) - self.created, 2)}


class JobQueue:
    def __init__(self, workers: int = 2):
        self.q: queue.Queue = queue.Queue()
        self.jobs: dict[int, Job] = {}
        self.active: dict[str, Job] = {}
        self.lock = threading.Lock()
        self.ids = itertools.count(1)
        self.workers = workers
        self.threads: list[threading.Thread] = []

    def start(self):
        if self.threads:
            return
        for i in range(self.workers):
            t = threading.Thread(target=self._run, name=f"job-worker-{i}", daemon=True)
            t.start()
            self.threads.append(t)

    def submit(self, kind: str, key: str, fn, *args) -> Job:
        with self.lock:
            if key in self.active:
                return self.active[key]
            job = Job(next(self.ids), kind, key)
            self.jobs[job.id] = job
            self.active[key] = job
            self._prune()
        self.q.put((job, fn, args))
        return job

    def get(self, job_id: int) -> Job | None:
        return self.jobs.get(job_id)

    def run_pending(self):
        """Run everything queued in this thread (tests, or when no workers were started)."""
        while not self.q.empty():
            self._one(*self.q.get())

    def _run(self):
        while True:
            self._one(*self.q.get())

    def _one(self, job: Job, fn, args):
        job.status = "running"
        t0 = time.perf_counter()
        try:
            job.result, job.status = fn(*args), "done"
        except Exception as e:     # recorded on the job; a failing job never kills the worker
            job.error, job.status = f"{type(e).__name__}: {str(e)[:200]}", "failed"
            log.warning("job failed", extra={"job": job.kind, "key": job.key, "error": job.error})
        job.finished = time.time()
        log.info("job finished", extra={"job": job.kind, "key": job.key, "status": job.status,
                                        "ms": round((time.perf_counter() - t0) * 1000)})
        with self.lock:
            if self.active.get(job.key) is job:
                del self.active[job.key]

    def _prune(self):
        cutoff = time.time() - RESULT_TTL
        for jid in [j.id for j in self.jobs.values() if j.finished and j.finished < cutoff]:
            del self.jobs[jid]


jobs = JobQueue()
