# SPDX-License-Identifier: MIT OR Apache-2.0
"""Validate native upgrade evidence against the exact candidate being released."""
import json
import re


def read_report(path, platform, candidate):
    report = json.loads(path.read_text())
    if not isinstance(report, dict): raise ValueError('Invalid upgrade evidence')
    records = report.get('records_before')
    attempts = report.get('attempts')
    downloads = report.get('download_sha256')
    if (report.get('outcome') != 'passed' or report.get('platform') != platform or report.get('candidate') != candidate
            or not isinstance(records, dict) or len(records) != 2
            or not all(isinstance(value, str) and re.fullmatch('[0-9a-f]{64}', value) for value in records.values())
            or report.get('records_after_install') != records or report.get('records_after_reattach') != records
            or report.get('attempts_before_resume') != 1 or not isinstance(attempts, list) or len(attempts) != 3
            or not all(isinstance(attempt, dict) and attempt.get('key') and isinstance(attempt.get('receipt'), dict)
                       and isinstance(attempt.get('digest'), str) and re.fullmatch('[0-9a-f]{64}', attempt['digest']) for attempt in attempts)
            or attempts[0] != attempts[1] or attempts[1]['key'] == attempts[2]['key']
            or not isinstance(downloads, dict) or len(downloads) != 2
            or not all(isinstance(value, str) and re.fullmatch('[0-9a-f]{64}', value) for value in downloads.values())
            or report.get('pending_records') != 0):
        raise ValueError('Missing or mismatched upgrade evidence')
    return report
