"""Persist due cancellations without side effects in read requests."""
import time
from django.core.management.base import BaseCommand, CommandError
from tickets import services


class Command(BaseCommand):
    help = 'Cancel due unpaid orders once, or continuously with --loop.'

    def add_arguments(self, parser):
        parser.add_argument('--loop', action='store_true')
        parser.add_argument('--interval', type=float, default=5)

    def handle(self, *args, **options):
        interval = options['interval']
        if not 1 <= interval <= 3600:
            raise CommandError('--interval must be between 1 and 3600 seconds')
        try:
            while True:
                services.expire_orders()
                if not options['loop']:
                    self.stdout.write('Expired reservations reconciled.')
                    return
                time.sleep(interval)
        except KeyboardInterrupt:
            return
