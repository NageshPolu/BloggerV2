"""Bounded, read-only recovery recommendations; never dispatch or publish blindly."""
def recommendations(telemetry):
    latest = telemetry.get('latest', {})
    actions = []
    publisher = latest.get('Content Agent V3 Publisher')
    watchdog = latest.get('Content Agent V3 Watchdog')
    if publisher and publisher.get('conclusion') == 'failure':
        actions.append({'owner': 'Reliability Engineer', 'severity': 'high',
                        'action': 'Inspect publisher logs; retry only with existing idempotency guards',
                        'run_url': publisher['url'], 'auto_executed': False})
    if watchdog and watchdog.get('conclusion') == 'failure':
        actions.append({'owner': 'QA Engineer', 'severity': 'high',
                        'action': 'Verify both due Blogger slots; do not claim recovery from CI alone',
                        'run_url': watchdog['url'], 'auto_executed': False})
    return actions
