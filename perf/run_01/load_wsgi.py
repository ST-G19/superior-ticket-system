"""Request-level server measurements for the disposable lab only."""
import json
from pathlib import Path
from time import perf_counter, time

from django.db import connection, transaction


class Trace:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        key = request.headers.get('X-Request-ID')
        if not key:
            return self.get_response(request)
        start = perf_counter()
        metric = dict(request_id=key, entered=time(), sql_count=0, sql_ms=0, lock_ms=0, hold_ms=0)

        def measure(execute, sql, params, many, context):
            begin = perf_counter()
            result = execute(sql, params, many, context)
            end = perf_counter()
            ms = (end - begin) * 1000
            metric['sql_count'] += 1
            metric['sql_ms'] += ms
            if 'pg_advisory_xact_lock(' in sql:
                metric['lock_ms'] += ms
                def released():
                    metric['hold_ms'] += (perf_counter() - end) * 1000
                transaction.on_commit(released)
            return result

        with connection.execute_wrapper(measure):
            response = self.get_response(request)
        metric.update(status=response.status_code, app_ms=1000*(perf_counter()-start))
        with open('/app/artifacts/server.jsonl', 'a') as f:
            f.write(json.dumps(metric) + '\n')
        return response


def bootstrap():
    from django.conf import settings
    from superior.wsgi import application
    variant = Path('/app/artifacts/variant').read_text().strip()
    if variant not in {'batch', 'baseline'}:
        raise ValueError('Unknown seat lookup variant')
    import os
    if os.getenv('LAB_LEGACY') == '1' and variant == 'batch':
        from tickets import services
        from perf.run_01 import load_candidate
        services.show_details = load_candidate.show_details
    settings.BATCH_SEAT_LOOKUP = variant == 'batch'
    return application


application = bootstrap()
