# SPDX-License-Identifier: MIT OR Apache-2.0
"""Prove browser -> HTTP -> SQL/storage trace continuity in the real collector."""
import subprocess
import time

def query(sql):
    return subprocess.check_output(['docker', 'exec', 'zenbeel-clickstack', 'clickhouse-client', '--query', sql], text=True).strip()

# Allow the bounded batch exporters to flush; no successful test is inferred from sleeps.
for attempt in range(30):
    joined = int(query("SELECT count() FROM otel_traces AS server INNER JOIN otel_traces AS browser ON server.TraceId=browser.TraceId AND server.ParentSpanId=browser.SpanId WHERE server.SpanName='http.request' AND browser.SpanName='browser.request' AND browser.Timestamp > now() - INTERVAL 5 MINUTE"))
    storage = int(query("SELECT count() FROM otel_traces AS child INNER JOIN otel_traces AS parent ON child.TraceId=parent.TraceId AND child.ParentSpanId=parent.SpanId WHERE child.SpanName='storage.decrypt' AND parent.SpanName='http.request' AND child.Timestamp > now() - INTERVAL 5 MINUTE"))
    sql = int(query("SELECT count() FROM otel_traces WHERE SpanName='db.transaction' AND Timestamp > now() - INTERVAL 5 MINUTE"))
    sessions = int(query("SELECT count() FROM otel_traces WHERE ServiceName='zenbeel-web' AND SpanAttributes['rum.sessionId'] != '' AND Timestamp > now() - INTERVAL 5 MINUTE"))
    metrics = int(query("SELECT count() FROM otel_metrics_sum WHERE MetricName='http.server.requests' AND TimeUnix > now() - INTERVAL 5 MINUTE"))
    logs = int(query("SELECT count() FROM otel_logs WHERE ServiceName='zenbeel-server' AND Timestamp > now() - INTERVAL 5 MINUTE"))
    if all([joined, storage, sql, sessions, metrics, logs]): break
    time.sleep(1)
else: raise AssertionError(f'Missing telemetry: browser/http={joined}, storage={storage}, sql={sql}, sessions={sessions}, metrics={metrics}, logs={logs}')
print('Verified browser/server trace parents, SQL/storage spans, session attributes, logs, and request metrics in ClickStack.')
