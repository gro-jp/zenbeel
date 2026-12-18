#!/usr/bin/env python3
# SPDX-License-Identifier: MIT OR Apache-2.0
"""Prove native RUM -> HTTP -> OTLP correlation using the fixture's real exports."""
import base64
import json
import os
from pathlib import Path
import time
from opentelemetry.proto.collector.trace.v1.trace_service_pb2 import ExportTraceServiceRequest
from opentelemetry.proto.collector.logs.v1.logs_service_pb2 import ExportLogsServiceRequest
from opentelemetry.proto.collector.metrics.v1.metrics_service_pb2 import ExportMetricsServiceRequest
from trace_links import correlated_routes

path = Path(os.environ['ZENBEEL_MOBILE_STATE']) / 'otlp.jsonl'
platform = os.environ['ZENBEEL_MOBILE_PLATFORM']

def inspect():
    clients = {}
    servers = []
    events = set()
    actions = set()
    logs = False
    metrics = False
    for line in path.read_text().splitlines() if path.exists() else []:
        try: record = json.loads(line)
        except json.JSONDecodeError: continue
        body = base64.b64decode(record['body'])
        if 'json' in record['type'] and record['path'] == '/v1/traces':
            for resource in json.loads(body).get('resourceSpans', []):
                attrs = resource.get('resource', {}).get('attributes', [])
                if not any(a['key'] == 'service.name' and a['value'].get('stringValue') == 'zenbeel-' + platform for a in attrs): continue
                for scope in resource.get('scopeSpans', []):
                    for span in scope.get('spans', []):
                        events.add(span['name'])
                        actions.update((span['name'], attribute['value'].get('stringValue')) for attribute in span.get('attributes', []) if attribute['key'] == 'ui.action')
                        if span['name'] == 'mobile.request': clients[(span['traceId'], span['spanId'])] = span
        elif record['path'] == '/v1/traces':
            payload = ExportTraceServiceRequest.FromString(body)
            for resource in payload.resource_spans:
                for scope in resource.scope_spans:
                    servers.extend(span for span in scope.spans if span.name == 'http.request')
        elif record['path'] == '/v1/logs':
            for resource in ExportLogsServiceRequest.FromString(body).resource_logs:
                for scope in resource.scope_logs:
                    for record_log in scope.log_records:
                        logs |= any(a.key == 'client.platform' and a.value.string_value == platform for a in record_log.attributes)
        elif record['path'] == '/v1/metrics':
            for resource in ExportMetricsServiceRequest.FromString(body).resource_metrics:
                for scope in resource.scope_metrics:
                    for metric in scope.metrics:
                        if metric.name == 'client.events':
                            metrics |= any(any(a.key == 'client.platform' and a.value.string_value == platform for a in point.attributes) for point in metric.sum.data_points)
    linked = [span for span in servers if (span.trace_id.hex(), span.parent_span_id.hex()) in clients]
    sessions = all(any(a.key == 'rum.sessionId' and a.value.string_value for a in span.attributes) for span in linked)
    return len(linked), events, actions, sessions, logs, metrics, correlated_routes(servers, clients)

required_actions = {('mobile.screen', 'scanner')} | {('mobile.action', action) for action in (
    'scan_capture', 'scan_page_added', 'scan_review', 'scan_remove', 'scan_save', 'scan_cancel',
    'scan_rotate', 'scan_move_earlier', 'scan_move_later',
)} if platform == 'android' else set()
required_actions |= {('mobile.action', action) for action in (
    'upload_start', 'upload_retry', 'upload_failed', 'upload_saved', 'upload_discard', 'upload_dismiss',
    'upload_review_save', 'upload_review_cancel', 'upload_destination', 'clear_name',
    'upload_persisted', 'upload_persist_failed', 'upload_recovered', 'upload_recovery_failed',
    'upload_recovery_retry', 'upload_cleanup',
    'transfer_queued', 'transfer_resume', 'transfer_select',
    'import_batch', 'import_skip', 'import_cancel', 'import_pause', 'import_continue', 'import_read_failed',
    'preview_open', 'preview_close', 'preview_failed',
)}
required_actions.add(('mobile.screen', 'upload_review'))
required_actions.add(('mobile.screen', 'transfers'))
required_actions.add(('mobile.screen', 'text_preview'))

for _ in range(90):
    linked, events, actions, sessions, logs, metrics, routes = inspect()
    if linked >= 8 and {'mobile.request', 'mobile.action', 'mobile.screen'} <= events and required_actions <= actions and sessions and logs and metrics and '/files/{id}/preview' in routes:
        print(f'{platform}: {linked} native-to-server trace links; session propagation, screen/action spans, {len(required_actions)} required events, logs and metrics verified.')
        break
    time.sleep(1)
else: raise SystemExit(f'Incomplete native telemetry: linked={linked}, events={sorted(events)}, missing_actions={sorted(required_actions - actions)}, sessions={sessions}, logs={logs}, metrics={metrics}, correlated_routes={sorted(routes)}')
