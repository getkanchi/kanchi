"""Prometheus metrics of the WebSocket fan-out.

metrics.MetricsCollector has no way to add metrics from outside, so these are defined here,
in the same (default) registry, and /metrics exposes them with the rest.
"""

from prometheus_client import Counter, Gauge

ws_clients = Gauge(
    "kanchi_ws_clients",
    "WebSocket clients connected, by protocol version.",
    ["protocol"],
)
ws_messages_sent_total = Counter(
    "kanchi_ws_messages_sent_total",
    "Messages sent to WebSocket clients, by protocol version. A version 2 frame holds many.",
    ["protocol"],
)
ws_frames_sent_total = Counter(
    "kanchi_ws_frames_sent_total",
    "WebSocket frames sent, by protocol version.",
    ["protocol"],
)
ws_messages_coalesced_total = Counter(
    "kanchi_ws_messages_coalesced_total",
    "Queued messages replaced by a newer message about the same task, worker or action "
    "because a client fell behind.",
)
ws_overflows_total = Counter(
    "kanchi_ws_overflows_total",
    "Times queued messages were dropped and a resync sent: scope=client when one client's "
    "queue was full, scope=server when the hand-off into the event loop was full.",
    ["scope"],
)
ws_slow_clients_closed_total = Counter(
    "kanchi_ws_slow_clients_closed_total",
    "WebSocket clients closed (code 4408) because a send took longer than the send timeout.",
)

for _protocol in ("1", "2"):
    ws_clients.labels(protocol=_protocol)
    ws_messages_sent_total.labels(protocol=_protocol)
    ws_frames_sent_total.labels(protocol=_protocol)
for _scope in ("client", "server"):
    ws_overflows_total.labels(scope=_scope)
