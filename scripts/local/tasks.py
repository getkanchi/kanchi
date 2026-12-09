"""Small, deterministic Celery tasks for local feature development."""

import os
import time

from celery import Celery
from kanchi_sdk import send_kanchi_progress

app = Celery("kanchi_local", broker=os.environ["CELERY_BROKER_URL"])
app.conf.update(
    task_track_started=True,
    task_send_sent_event=True,
    worker_send_task_events=True,
    task_default_queue="kanchi-local",
)


@app.task(name="local.add")
def add(x, y):
    return x + y


@app.task(name="local.fail")
def fail():
    raise ValueError("Intentional local sample failure")


@app.task(name="local.progress", bind=True)
def progress(self, seconds=3):
    for step in range(seconds):
        send_kanchi_progress((step + 1) / seconds * 100, task_id=self.request.id)
        time.sleep(1)
    return {"completed": True}


if __name__ == "__main__":
    results = [add.delay(2, 3), fail.delay(), progress.delay()]
    for result in results:
        print(result.id)
