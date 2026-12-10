import json
import os
import re
import secrets
import subprocess
from uuid import uuid4

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import connection, transaction
from django.utils import timezone

from tickets.experiment_data import seed_experiment
from tickets.services import TRANSACTION_LOCK

DATABASE_MARKER = "superior-ticket:disposable-experiment:v1"
SCENARIOS = {
    "race": (2, 1, 1),
    "limit": (2, 1, 3),
    "limit-held": (2, 1, 3),
    "cancel": (2, 1, 1),
    "spike": (500, 1, 100),
}


def revision():
    commit = os.getenv("SUPERIOR_TEST_GIT_COMMIT")
    if commit:
        dirty = os.getenv("SUPERIOR_TEST_GIT_DIRTY")
    else:
        try:
            commit = subprocess.check_output(
                ["git", "rev-parse", "HEAD"], cwd=settings.BASE_DIR, text=True,
            ).strip()
            dirty = "1" if subprocess.check_output(
                ["git", "status", "--porcelain"], cwd=settings.BASE_DIR, text=True,
            ).strip() else "0"
        except (OSError, subprocess.CalledProcessError) as exc:
            raise CommandError("Git metadata unavailable. Launch Compose through scripts/test_env.py.") from exc
    if not re.fullmatch(r"[0-9a-f]{40}", commit) or dirty not in {"0", "1"}:
        raise CommandError("Expected a full Git commit hash and a 0/1 worktree flag.")
    return {"git_commit": commit, "git_worktree_dirty": dirty == "1"}


def assert_isolated():
    config = connection.settings_dict
    if (
        not getattr(settings, "TEST_ENVIRONMENT", False)
        or connection.vendor != "postgresql"
        or config["NAME"] != settings.TEST_DATABASE_NAME
        or config["USER"] != settings.TEST_DATABASE_ROLE
        or config["HOST"] not in {"db", "127.0.0.1", "localhost", ""}
    ):
        raise CommandError("Reset requires the dedicated experiment settings, database and role.")


def assert_database_marker():
    with connection.cursor() as cursor:
        cursor.execute("""
            SELECT datname, current_user, shobj_description(oid, 'pg_database')
            FROM pg_database WHERE datname = current_database()
        """)
        if cursor.fetchone() != (
            settings.TEST_DATABASE_NAME, settings.TEST_DATABASE_ROLE, DATABASE_MARKER,
        ):
            raise CommandError("The connected database does not have the experiment identity and marker.")


def assert_quiescent():
    assert_database_marker()
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_try_advisory_xact_lock(%s)", [TRANSACTION_LOCK])
        if not cursor.fetchone()[0]:
            raise CommandError("An application transaction or another reset still owns the advisory lock.")
        cursor.execute("""
            SELECT count(*) FROM pg_stat_activity
            WHERE datname = current_database() AND pid <> pg_backend_pid()
              AND backend_type = 'client backend'
        """)
        if cursor.fetchone()[0]:
            raise CommandError("Other database clients are connected. Stop the app/worker and disconnect clients.")
        cursor.execute("SELECT count(*) FROM pg_prepared_xacts WHERE database = current_database()")
        if cursor.fetchone()[0]:
            raise CommandError("A prepared transaction still exists in the experiment database.")
        cursor.execute("SET LOCAL lock_timeout = '5s'")


class Command(BaseCommand):
    help = "Atomically replace the disposable experiment database and save a per-round manifest."

    def add_arguments(self, parser):
        parser.add_argument("--scenario", choices=SCENARIOS)
        parser.add_argument("--users", type=int)
        parser.add_argument("--shows", type=int)
        parser.add_argument("--seats", type=int, help="Seats per show")
        parser.add_argument("--load-stopped", action="store_true", help="Confirm load has drained and writers are stopped")
        parser.add_argument("--check-only", action="store_true", help="Check the database before migrating")

    def handle(self, **options):
        assert_isolated()
        if not options["load_stopped"]:
            raise CommandError("Stop the previous load, wait for requests to finish, then pass --load-stopped.")
        if options["check_only"]:
            with transaction.atomic(durable=True):
                assert_quiescent()
            self.stdout.write("Dedicated experiment database is marked and quiescent.")
            return
        dimensions = tuple(options[key] for key in ("users", "shows", "seats"))
        custom = any(value is not None for value in dimensions)
        scenario = options["scenario"] or ("spike" if custom else "race")
        if custom and scenario != "spike":
            raise CommandError("Custom counts are supported by the spike scenario.")
        users, shows, seats = (
            default if value is None else value
            for default, value in zip(SCENARIOS[scenario], dimensions)
        )
        if min(users, shows, seats) < 1 or users >= 10**12:
            raise CommandError("Counts must be positive and the customer count must fit the generated phone numbers.")

        source = revision()
        run_id = uuid4().hex
        password = secrets.token_urlsafe(24)
        directory = settings.BASE_DIR / "artifacts" / "experiments" / run_id
        pending = directory / "manifest.pending"
        manifest = directory / "manifest.json"
        with transaction.atomic(durable=True):
            assert_quiescent()
            try:
                # Windows inherits the artifacts directory ACL.
                directory.mkdir(mode=0o777 if os.name == "nt" else 0o700, parents=True)
                data = seed_experiment(scenario, users, shows, seats, password)
                payload = {
                    "schema_version": 1,
                    "run_id": run_id,
                    **source,
                    "created_at": timezone.now().isoformat(),
                    "api_base_url": settings.TEST_API_BASE_URL,
                    "login": {
                        "method": "POST", "path": "/auth/login", "role": "customer",
                        "password_file": "credentials.json", "token_field": "access_token",
                    },
                    "parameters": {"scenario": scenario, "users": users, "shows": shows, "seats_per_show": seats},
                    **data,
                }
                with pending.open("x", encoding="utf-8") as output:
                    json.dump(payload, output, indent=2)
                fd = os.open(directory / "credentials.json", os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
                with os.fdopen(fd, "w", encoding="utf-8") as output:
                    json.dump({"password": password}, output)
            except OSError as exc:
                raise CommandError(f"Could not write experiment artifacts at {directory}: {exc}") from exc
        try:
            pending.rename(manifest)
        except OSError as exc:
            raise CommandError(f"Reset committed. Publish the saved {pending} as manifest.json: {exc}") from exc
        self.stdout.write(f"Reset {scenario}: {users} customers, {shows} shows, {seats} seats/show, "
                          f"{len(data['initial_orders'])} initial orders.")
        self.stdout.write(str(manifest.relative_to(settings.BASE_DIR)))
