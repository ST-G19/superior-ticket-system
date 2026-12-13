"""Persist due cancellations without side effects in read requests."""
import logging
import signal
import threading
import time
from django.core.management.base import BaseCommand, CommandError
from django.db import DatabaseError, close_old_connections
from tickets import services

logger = logging.getLogger(__name__)


def _handle_sigterm(signum, frame):
    raise KeyboardInterrupt


class Command(BaseCommand):
    help = 'Cancel due unpaid orders once, or continuously with --loop.'

    def add_arguments(self, parser):
        parser.add_argument('--loop', action='store_true')
        parser.add_argument('--interval', type=float, default=5)

    def handle(self, *args, **options):
        interval = options['interval']
        if not 1 <= interval <= 3600:
            raise CommandError('--interval must be between 1 and 3600 seconds')
        loop = options['loop']
        previous_sigterm = None
        installed_sigterm = False
        if loop and threading.current_thread() is threading.main_thread():
            previous_sigterm = signal.getsignal(signal.SIGTERM)
            signal.signal(signal.SIGTERM, _handle_sigterm)
            installed_sigterm = True
        try:
            while True:
                try:
                    services.expire_orders()
                except DatabaseError:
                    if not loop:
                        raise
                    logger.warning('Database error while expiring orders; will retry.', exc_info=True)
                    close_old_connections()
                if not loop:
                    self.stdout.write('Expired reservations reconciled.')
                    return
                time.sleep(interval)
                close_old_connections()
        except KeyboardInterrupt:
            return
        finally:
            if installed_sigterm:
                signal.signal(signal.SIGTERM, previous_sigterm)
