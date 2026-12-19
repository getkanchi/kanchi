# Kanchi WebSocket protocol

Kanchi pushes Celery task and worker events, and the runs of its workflows, to the browser over
one WebSocket at `/ws`. This
document is the contract between the backend (`agent/api/websocket_routes.py`,
`agent/connection_manager.py`, `agent/ws_protocol.py`) and any client.

There are two versions:

- **Version 1** is what every client spoke before version 2 existed. A client that never sends
  `hello` speaks version 1 for the whole connection and gets exactly the frames it always got.
  Old browser tabs left open across an upgrade rely on this.
- **Version 2** is opt-in with a `hello` message. It batches messages into frames, filters by
  environment on the server, never pauses the stream, tells the client when it must refetch,
  and sends a heartbeat.

New clients should speak version 2.

## Conventions

- Every frame is a UTF-8 text frame holding one JSON object.
- Timestamps are ISO 8601 strings with an offset (`+00:00` or `Z`).
- "Message" means one JSON object with a meaning of its own. In version 1 each frame is one
  message. In version 2 each frame after `hello_ok` is a `batch` holding many messages.
- Control messages have a `type` member. Event messages have no `type`; they have an
  `event_type` member instead (`task-*`, `worker-*`, `kanchi-task-progress`,
  `kanchi-task-steps`, `kanchi-task-action`, `kanchi-workflow-run`). The one exception is the version 1 welcome
  message, which has neither (see below).
- Unknown members must be ignored: the server may add members to any message.

## Connecting and authenticating (both versions)

1. Open `ws(s)://<host><root path>/ws`. The server does not check the browser's `Origin`: a page
   on another site can open the socket too. With authentication on (`AUTH_ENABLED`), such a page
   still needs a token before it receives anything (step 3).
2. If more than `MAX_WS_CLIENTS` clients are connected, the server accepts and immediately
   closes with code **1013**.
3. If authentication is on (`AUTH_ENABLED`), the first message the client sends must be

   ```json
   {"type": "auth", "token": "<access token>"}
   ```

   within 5 seconds. The server answers

   ```json
   {"type": "auth_ok"}
   ```

   or closes with code **4401**. (Old clients pass `?token=<access token>` in the URL or an
   `Authorization: Bearer` header instead; they get no `auth_ok`. Do not do this in new code:
   URLs end up in logs.) If authentication is off, send no `auth` message; one sent anyway is
   ignored. An `auth` message sent later in the connection is always ignored.
4. The server then sends the welcome message (a version 1 frame, also for clients that will
   send `hello`):

   ```json
   {"status": "connected", "timestamp": "2026-12-01T19:10:59.067168Z", "message": "Connected to Celery Event Monitor", "total_connections": 1}
   ```

   It has no `type`. Recognise it by `status == "connected"`.

From here the connection speaks version 1 until the client sends `hello`.

## Event messages (both versions)

The same six event messages are sent in both versions; in version 2 they are elements of a
batch's `messages`. Field lists are those of the backend models named below; the generated
frontend types for the REST API describe the same objects.

### Task event (`TaskEvent`)

Sent for every Celery task event (`task-sent`, `task-received`, `task-started`,
`task-succeeded`, `task-failed`, `task-retried`, `task-revoked`, `task-rejected`) and when
Kanchi marks a task orphaned because its worker went away (`event_type: "task-orphaned"`,
`is_orphan: true`, `orphaned_at` set). It carries the task's state after that event; a client keeps one row per
`task_id` and replaces it with each new message.

```json
{"task_id": "t-1", "task_name": "app.tasks.add", "event_type": "task-succeeded", "timestamp": "2026-11-30T12:00:01+00:00", "args": [1, 2], "kwargs": {"z": 3}, "retries": 0, "eta": null, "expires": null, "hostname": "celery@prod-1", "worker_name": null, "queue": "prod-q", "exchange": "", "routing_key": "prod-q", "root_id": null, "parent_id": null, "result": {"sum": 3}, "runtime": 0.25, "exception": null, "traceback": null, "retry_of": null, "retried_by": [], "is_retry": false, "has_retries": false, "retry_count": 0, "rerun_of": null, "rerun_by": [], "is_rerun": false, "has_reruns": false, "rerun_count": 0, "is_orphan": false, "orphaned_at": null, "resolved": false, "resolved_by": null, "resolved_at": null, "submitted_rerun_args": null, "submitted_rerun_kwargs": null, "submitted_rerun_kind": null}
```

### Worker event (`WorkerEvent`)

`worker-online`, `worker-heartbeat`, `worker-offline`. A worker that stops sending heartbeats
is reported with a `worker-offline` message too. `active` and `processed` are the worker's
counts (the REST API's `WorkerInfo` calls them `active_tasks` and `processed_tasks`); they are
`null` on `worker-offline`.

```json
{"hostname": "celery@prod-1", "event_type": "worker-heartbeat", "timestamp": "2026-11-30T12:00:03+00:00", "active": 2, "processed": 10, "pool": null, "loadavg": [0.1, 0.2, 0.3], "freq": 2.0, "sw_ident": "py-celery", "sw_ver": "5.4.0", "sw_sys": "Linux"}
```

### Task progress (`TaskProgressEvent`) and task steps (`TaskStepsEvent`)

Sent by tasks that use the Kanchi SDK.

```json
{"task_id": "t-1", "task_name": "app.tasks.add", "progress": 50.0, "timestamp": "2026-11-30T12:00:06+00:00", "step_key": "a", "message": "half", "meta": {"k": "v"}, "event_type": "kanchi-task-progress"}
```

```json
{"task_id": "t-1", "task_name": "app.tasks.add", "steps": [{"key": "a", "label": "A", "description": null, "total": 2, "order": 1}], "timestamp": "2026-11-30T12:00:05+00:00", "event_type": "kanchi-task-steps"}
```

### Task action (`TaskActionWebSocketEvent`, a `TaskActionDetail` plus `event_type`)

Sent whenever a bulk action (rerun, resolve, ...) changes. Each message is the action's full
current state. `initiated_by_current_session` is computed for each recipient: `true` only on
connections authenticated with the session that started the action. The initiating session's
ID is never sent.

```json
{"id": "action-1", "action_type": "rerun", "status": "completed", "initiated_by_user_id": null, "initiated_by": "admin", "initiated_by_current_session": true, "created_at": "2026-11-30T12:00:07+00:00", "started_at": null, "completed_at": null, "original_task_ids": ["t-1"], "selection_size": 1, "item_total": 0, "item_changed": 0, "item_noop": 0, "item_created": 0, "item_skipped": 0, "item_failed": 0, "summary": {}, "items": [], "rerun_lifecycle_counts": {}, "event_type": "kanchi-task-action"}
```

### Workflow run (`WorkflowRunWebSocketEvent`, a `WorkflowExecutionRecord` plus `event_type`)

Sent whenever Kanchi records a run of a workflow or changes one: when a run starts
(`status: "running"`), when it ends (`completed` or `failed`, with `actions_executed`), when the
circuit breaker skips one (`circuit_open`), and when a run that a stopped or crashed process left
running is marked failed. Each message is the run's full current state, as
`GET /api/workflows/{id}/executions` returns it; a client keeps one run per `id` and replaces it
with each new message. Hourly-limit and cooldown skips are not recorded as runs, so they send
nothing.

```json
{"id": 42, "workflow_id": "wf-1", "triggered_at": "2026-11-30T12:00:08+00:00", "trigger_type": "task.failed", "trigger_event": {"task_id": "t-1", "task_name": "app.tasks.add", "routing_key": "prod-q", "queue": "prod-q", "hostname": "celery@prod-1"}, "status": "completed", "actions_executed": [{"action_type": "task.retry", "status": "success", "result": {}, "error_message": null, "duration_ms": 12}], "error_message": null, "stack_trace": null, "started_at": "2026-11-30T12:00:08+00:00", "completed_at": "2026-11-30T12:00:08+00:00", "duration_ms": 14, "workflow_snapshot": {"name": "Retry timeouts"}, "circuit_breaker_key": null, "event_type": "kanchi-workflow-run"}
```

### The resync message (both versions)

```json
{"type": "resync", "reason": "client_queue_full", "timestamp": "2026-12-01T19:10:58.998245+00:00"}
```

Means: messages before this one may be missing; refetch everything you show from the REST API.
`reason` is `client_queue_full` (this client fell behind) or `server_backlog` (the server as a
whole fell behind). Treat every reason the same way. Version 1 clients do not know this message
and ignore it; it is sent to them anyway.

## Version 1

### Client to server

| Message | Example | Server answer |
|---|---|---|
| `ping` | `{"type": "ping"}` | `{"type": "pong", "timestamp": "2026-12-01T19:10:59.067125Z"}` |
| `set_mode` | `{"type": "set_mode", "mode": "static"}` | In `static` mode the client receives no event messages at all, until it sends `{"type": "set_mode", "mode": "live"}`. Switching to `static` first sends up to 100 stored task events (one frame each). Answer: `{"type": "mode_changed", "mode": "static", "timestamp": "2026-12-01T19:10:59.067177Z", "events_count": 1}`; `events_count` is `null` for `live`. |
| `subscribe` | `{"type": "subscribe", "filters": {"event_types": ["task-failed"], "task_names": ["app.add"]}}` | Task, progress and steps messages are then sent only if their `event_type` is in `event_types` and their `task_name` in `task_names` (an empty or missing list allows all). Worker, task-action and workflow-run messages are not filtered. Answer: `{"status": "acknowledged", "filters": {...}, "timestamp": "2026-12-01T19:10:59.067183Z"}`. |
| `get_stored` | `{"type": "get_stored", "limit": 100}` | Up to `limit` (1–1000, default 1000) recent task events matching the `subscribe` filters, one frame each, then `{"type": "stored_events_sent", "count": 1, "timestamp": "2026-12-01T19:10:59.067189Z"}`. |
| `hello` | see version 2 | Switches the connection to version 2. |

Anything else is ignored.

### Server to client

One frame per message: the welcome message, `auth_ok`, the replies above, event messages, and
`resync`.

## Version 2

### Opting in: `hello`

After `auth_ok` (or after connecting, when authentication is off) the client sends:

```json
{"type": "hello", "protocol": 2, "environment": {"queue_patterns": ["prod-*"], "worker_patterns": []}}
```

- `protocol` (required): the highest protocol version the client speaks, an integer of at
  least 2. The server answers with the highest version it speaks that is not above it, so a
  version 3 client talking to this server gets `"protocol": 2` and must fall back.
- `environment` (optional, default `null`): see [Environment filtering](#environment-filtering).

The server answers with one frame that is **not** a batch:

```json
{"type": "hello_ok", "protocol": 2, "environment": {"queue_patterns": ["prod-*"], "worker_patterns": []}, "batch_interval_ms": 100, "heartbeat_interval_ms": 15000}
```

- `environment` is the environment now applied, normalised (`null` means no filtering).
- `batch_interval_ms`: how long the server collects messages before sending a frame.
- `heartbeat_interval_ms`: the longest the server stays silent; see [Heartbeat](#heartbeat).

Every frame after `hello_ok` is a `batch`. Frames received between connecting and `hello_ok`
are version 1 frames (the welcome message, and possibly version 1 event messages queued before
the server handled `hello`); a version 2 client ignores them, because it fetches its data after
`hello_ok` (see [How a client should behave](#how-a-client-should-behave)).

If `hello` is invalid, the connection stays on version 1 and the server answers with a version
1 frame:

```json
{"type": "error", "error": "unsupported_protocol", "detail": "hello.protocol must be an integer of at least 2", "supported_protocols": [1, 2]}
```

```json
{"type": "error", "error": "invalid_environment", "detail": "queue_patterns must be a list of strings"}
```

`hello` may be sent once per connection.

### Server to client: `batch`

```json
{"type": "batch", "messages": [
  {"task_id": "t-1", "event_type": "task-started", "...": "..."},
  {"hostname": "celery@prod-1", "event_type": "worker-heartbeat", "...": "..."},
  {"type": "pong", "timestamp": "2026-12-01T19:10:58.998418+00:00"}
]}
```

`messages` holds event messages and control messages in the order the server produced them
for this client. Apply them in order. A batch is never empty. The server sends at most one
batch per `batch_interval_ms` per client, except that a burst larger than about 1 MiB is split
into consecutive batches sent back to back.

Control messages that can appear in a batch: `pong`, `environment_set`, `resync`, `heartbeat`,
`error`.

### Client to server

#### `ping`

```json
{"type": "ping"}
```

Answered with a `pong` message inside a batch:

```json
{"type": "pong", "timestamp": "2026-12-01T19:10:58.998418+00:00"}
```

The heartbeat makes `ping` unnecessary for detecting a dead connection; it remains for
clients that want a round trip.

#### `set_environment`

```json
{"type": "set_environment", "environment": {"queue_patterns": ["staging-*"], "worker_patterns": ["celery@staging-*"]}}
```

`environment` is required; `null` turns filtering off. Answered, inside a batch, with:

```json
{"type": "environment_set", "environment": {"queue_patterns": ["staging-*"], "worker_patterns": ["celery@staging-*"]}}
```

Every message before `environment_set` in the stream was filtered with the previous
environment, every message after it with the new one. An invalid environment is answered with
an `error` message (`invalid_environment`) and the previous environment stays.

#### Anything else

`set_mode`, `subscribe`, `get_stored`, a second `hello` and unknown types are answered with an
`error` message inside a batch, and change nothing:

```json
{"type": "error", "error": "unsupported_message", "detail": "not a protocol 2 message", "message_type": "set_mode"}
```

```json
{"type": "error", "error": "already_negotiated", "detail": "hello may be sent once per connection"}
```

A late `auth` message is ignored without an answer, as in version 1.

Version 2 has no static mode: the stream is always on, and whether a table follows it is the
client's decision. Stored events come from the REST API, which supports environments,
filters and paging; `subscribe` and `get_stored` do not exist in version 2.

### Environment filtering

`environment` is `null` or an object with `queue_patterns` and `worker_patterns`, each a list
of strings (missing or `null` means empty; at most 200 patterns per list, each at most 1000
characters). Other members are ignored, so the environment object returned by
`GET /api/environments` can be sent as it is.

Task events, worker events and workflow runs are filtered. Progress, steps, task-action and
control messages are never filtered.

The rule is the one the browser used before (`useEnvironmentMatcher.ts`); server and browser
give the same answer for every event:

- No environment, or one with no patterns at all: everything matches.
- A pattern is trimmed of whitespace, then matched against the whole value, ignoring case.
  `*` matches any run of characters (including none), `?` matches exactly one character; every
  other character, including `.`, `_`, `%`, `[` and `\`, matches only itself.
- A value is trimmed too; a missing or blank value matches no pattern.
- The queue value of a task event is `routing_key`, or `queue` when `routing_key` is `null`.
  The worker value is `hostname`. A worker event has no queue value.
- A workflow run takes its values from the event that set it off (`trigger_event`): a run of a
  task trigger (`trigger_type` `task.*`) has that task event's queue and worker values, a run of
  a worker trigger (`worker.*`) only its worker value. The REST API's workflow history is not
  filtered by environment, so a page that shows it refetches everything on reconnect and
  `resync` anyway.
- With only queue patterns, an event matches if its queue value matches one of them. With only
  worker patterns, if its worker value matches one of them. With both, if either matches.

Consequence worth knowing: with an environment that has only queue patterns, no worker event
matches, so worker status must come from the REST API in that case (as before).

### Heartbeat

When the server has sent nothing to a version 2 client for `heartbeat_interval_ms`, it sends a
batch holding:

```json
{"type": "heartbeat", "timestamp": "2026-12-01T19:10:58.998413+00:00"}
```

A client that receives no frame for twice `heartbeat_interval_ms` should consider the
connection dead, close it and reconnect.

## Delivery and ordering guarantees

- **Per client order.** Messages reach a client in the order the server produced them for
  that client. Replies to the client's own messages are ordered with the event stream as the
  server handled them; a reply and an event produced at about the same time may come in either
  order.
- **Nothing is lost silently.** If a client falls behind, it is either coalesced (below),
  sent a `resync`, or closed with 4408. In none of these cases does the client keep a view
  that silently differs from the server's.
- **Coalescing.** Each client has a queue of `WS_CLIENT_QUEUE_SIZE` messages (default 2000).
  When it is full, the server removes older queued messages that a newer queued message makes
  redundant, keeping the newest one where it was queued, so the relative order of what is
  kept does not change. Until the queue is half empty again, a new message also replaces an
  older queued one about the same thing. "The same thing" is:
  - task events with the same `task_id`;
  - worker events with the same `hostname`;
  - progress messages with the same `task_id` (steps messages separately, also by `task_id`);
  - task-action messages with the same `id`;
  - workflow-run messages with the same `id`.

  So a client may not see every intermediate state of a task, worker, progress bar, action or
  workflow run, but always sees its latest one. Clients must not rely on seeing every event
  (for example on counting `task-retried` messages); counts come from the REST API.
- **Never coalesced or dropped:** control messages (`pong`, `environment_set`, `hello_ok`,
  `resync`, `error`, and the version 1 replies).
- **Overflow and resync.** If the queue is still full after coalescing, all queued event
  messages are dropped and one `resync` message is queued in their place, after any queued
  control messages. While that `resync` has not been sent yet, further overflows add no
  second one. The same happens to every client when the server as a whole falls behind
  (`reason: "server_backlog"`): its hand-off of events into the WebSocket layer holds 20,000
  events.
- **Slow clients.** A frame the client does not take within `WS_SEND_TIMEOUT_SECONDS`
  (default 10) closes the connection with code 4408. Other clients are never delayed by a slow
  one.
- **No delivery across reconnects.** Messages produced while a client is disconnected are not
  kept for it. After reconnecting, refetch.

## Close codes

| Code | Meaning | What the client should do |
|---|---|---|
| 1000, 1001 | Normal close, server shutting down | Reconnect with backoff. |
| 1006 | Connection lost (no close frame; also a refused handshake, e.g. a disallowed origin) | Reconnect with backoff. |
| 1011 | Server not initialised yet (sent before the handshake completes, so a browser sees 1006) | Reconnect with backoff. |
| 1013 | Too many connections (`MAX_WS_CLIENTS`) | Reconnect with a longer backoff. |
| 4401 | Authentication failed or missing, or the session ended while connected: signed out (immediately), or signed out elsewhere, refresh token expired, maximum session lifetime reached or user disabled (checked every minute and at the session's end) | Refresh the access token (or sign in), then reconnect. Do not retry with the same token. If the refresh fails, the session is over: sign in again. |
| 4408 | The client did not read fast enough | Reconnect with backoff and refetch; if it repeats, the client is doing too much work per message. |

## How a client should behave

1. **Connect** to `/ws`.
2. **Authenticate** when sign-in is on: send `{"type": "auth", "token": ...}` first and wait
   for `auth_ok`; on close 4401, refresh the token and start over.
3. **Say hello**: send `{"type": "hello", "protocol": 2, "environment": <active environment or
   null>}`. Ignore every frame until `hello_ok`. If you get `error` instead, the server does
   not speak version 2: fall back to version 1 or stop.
4. **Load, then follow.** After `hello_ok`, start buffering batches, fetch what you show from
   the REST API, then apply the buffered messages in order on top of the fetched data and keep
   applying new batches as they arrive. Re-applying a message the fetch already reflected is
   harmless: every event message carries the latest state of its task, worker or action.
5. **Apply a batch** in one go (one store update per frame, not per message), in order. Merge
   task events by `task_id`, worker events by `hostname`, task actions and workflow runs by
   `id`.
6. **Change environment** with `set_environment`. Start buffering when you send it; when
   `environment_set` arrives, drop what you show for the old environment, refetch for the new
   one, then apply the messages buffered since `environment_set`.
7. **On `resync`**, do the same as step 4: buffer from the `resync` message on, refetch, apply.
8. **Watch the heartbeat**: no frame for twice `heartbeat_interval_ms` means the connection is
   dead; close it and reconnect.
9. **On disconnect**, reconnect with capped, jittered exponential backoff and no attempt limit
   (for example 1 s doubling to 30 s), and go back to step 1. Every reconnect is followed by a
   refetch (step 4): nothing that happened while disconnected is replayed. Detach the handlers
   of the old socket before opening a new one so a late `close` of the old socket cannot affect
   the new one.

## Limits of this design

One Kanchi process serves every socket. Running several processes behind a load balancer would
need a shared bus (Redis pub/sub, or PostgreSQL `LISTEN`/`NOTIFY`) feeding each process's
fan-out, and the single-ingest caveats described elsewhere.
