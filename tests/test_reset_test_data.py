from contextlib import contextmanager
import json
from uuid import uuid4

import psycopg
import pytest
from django.contrib.auth.hashers import check_password
from django.core.management import call_command, get_commands, CommandError
from django.db import connection, connections
from django.utils import timezone
from django.utils.translation import override
from psycopg import sql

from tickets import models, services
from tickets.management.commands.reset_test_data import DATABASE_MARKER


def test_reset_command_is_registered():
    assert get_commands().get("reset_test_data") == "tickets"


@contextmanager
def connect_experiment(database, blocker):
    # Change the current thread's wrapper only. pytest's live_server may keep a
    # connection to the normal pytest database until the end of the session.
    wrapper = connections["default"]
    with blocker.unblock():
        wrapper.close()
        original = wrapper.settings_dict
        wrapper.settings_dict = {**original, "NAME": database}
        try:
            yield
        finally:
            wrapper.close()
            wrapper.settings_dict = original


@pytest.fixture(scope="module")
def experiment_database(django_db_setup, django_db_blocker):
    config = connection.settings_dict
    database = "superior_reset_" + uuid4().hex[:16]
    with psycopg.connect(
        dbname="postgres", user=config["USER"], password=config["PASSWORD"],
        host=config["HOST"], port=config["PORT"], autocommit=True,
    ) as maintenance:
        maintenance.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(database)))
        try:
            with connect_experiment(database, django_db_blocker):
                call_command("migrate", verbosity=0)
            yield database
        finally:
            maintenance.execute(sql.SQL("DROP DATABASE {}").format(sql.Identifier(database)))


@pytest.fixture
def experiment(experiment_database, django_db_blocker, settings, tmp_path, monkeypatch):
    settings.TEST_ENVIRONMENT = True
    settings.TEST_DATABASE_NAME = experiment_database
    settings.TEST_DATABASE_ROLE = connection.settings_dict["USER"]
    settings.TEST_API_BASE_URL = "http://127.0.0.1:18080/api/v1"
    settings.BASE_DIR = tmp_path
    monkeypatch.setenv("SUPERIOR_TEST_GIT_COMMIT", "1" * 40)
    monkeypatch.setenv("SUPERIOR_TEST_GIT_DIRTY", "0")
    def reset(**kwargs):
        call_command("reset_test_data", load_stopped=True, **kwargs)
        directories = list((tmp_path / "artifacts" / "experiments").glob("*/manifest.json"))
        path = max(directories, key=lambda file: file.stat().st_mtime_ns)
        return json.loads(path.read_text(encoding="utf-8")), path.parent

    with connect_experiment(experiment_database, django_db_blocker):
        with connection.cursor() as cursor:
            cursor.execute(
                f"COMMENT ON DATABASE {connection.ops.quote_name(experiment_database)} IS %s",
                [DATABASE_MARKER],
            )
        yield reset


@pytest.mark.parametrize("scenario, count, states", [
    ("race", 1, ["available"]),
    ("cancel", 1, ["available"]),
    ("limit", 3, ["available"] * 3),
    ("limit-held", 3, ["sold", "sold", "available"]),
])
def test_scenario(experiment, scenario, count, states):
    manifest, directory = experiment(scenario=scenario)
    assert models.Account.objects.filter(role="customer").count() == 2
    assert models.Show.objects.count() == 1
    assert models.Seat.objects.count() == count
    show = manifest["shows"][0]
    assert show["id"] == models.Show.objects.get().pk
    assert [seat["name"] for seat in show["seats"]] == [f"A{i}" for i in range(1, count + 1)]
    assert [seat["status"] for seat in show["seats"]] == states
    password = json.loads((directory / "credentials.json").read_text())["password"]
    assert all(check_password(password, customer.password_hash) for customer in models.Account.objects.all())
    if scenario == "limit-held":
        order = models.Order.objects.get(status="paid")
        assert manifest["initial_orders"][0]["id"] == str(order.pk)
        assert order.claims.count() == 2
        buyer = order.customer
        with override("en"), pytest.raises(services.RuleError, match="at most two"):
            services.create_order(
                buyer, show["id"], [show["seats"][2]["id"]], [buyer.name],
                {"name": buyer.name, "email": buyer.email, "phone": buyer.phone},
            )
    else:
        assert manifest["initial_orders"] == []
        assert not models.Order.objects.exists()


def test_bulk_customers_and_future_shows(experiment):
    manifest, _ = experiment(users=501, shows=2, seats=101)
    assert manifest["parameters"] == {
        "scenario": "spike", "users": 501, "shows": 2, "seats_per_show": 101,
    }
    assert len({row["email"] for row in manifest["customers"]}) == 501
    assert len({row["phone"] for row in manifest["customers"]}) == 501
    assert models.Account.objects.filter(role="customer").count() == 501
    assert models.Show.objects.filter(starts_at__gt=timezone.now()).count() == 2
    assert [show["status"] for show in manifest["shows"]] == ["available"] * 2
    assert [len(show["seats"]) for show in manifest["shows"]] == [101] * 2
    assert models.Seat.objects.count() == 202


def test_reset_removes_real_orders_and_preserves_results(experiment):
    original, directory = experiment(scenario="cancel")
    (directory / "result.json").write_text('{"saved": true}')
    buyer = models.Account.objects.get(pk=original["customers"][0]["id"])
    show = original["shows"][0]
    order = services.create_order(
        buyer, show["id"], [show["seats"][0]["id"]], [buyer.name],
        {"name": buyer.name, "email": buyer.email, "phone": buyer.phone},
    )
    services.pay(buyer, order.pk)
    assert models.Claim.objects.count() == 1
    second, _ = experiment(scenario="cancel")
    third, _ = experiment(scenario="cancel")
    assert len({original["run_id"], second["run_id"], third["run_id"]}) == 3
    assert second["parameters"] == third["parameters"]
    assert second["initial_orders"] == third["initial_orders"] == []
    assert not models.Claim.objects.exists()
    assert not models.Order.objects.exists()
    assert not models.Ticket.objects.exists()
    assert models.Seat.objects.count() == 1
    assert models.Account.objects.count() == 2
    assert (directory / "result.json").read_text() == '{"saved": true}'


def test_reset_rolls_back_after_clear_and_partial_seed(experiment, monkeypatch):
    original, _ = experiment(scenario="limit-held")
    order_id = original["initial_orders"][0]["id"]

    def fail(*args):
        raise RuntimeError("injected failure after booking")

    monkeypatch.setattr(services, "pay", fail)
    with pytest.raises(RuntimeError, match="injected failure"):
        experiment(scenario="limit-held")
    assert models.Order.objects.get().pk.hex == order_id.replace("-", "")
    assert models.Claim.objects.count() == 2
    assert models.Seat.objects.get(number="A3").pk == original["shows"][0]["seats"][2]["id"]


def test_default_settings_refuse_before_connecting(settings):
    settings.TEST_ENVIRONMENT = False
    with pytest.raises(CommandError, match="dedicated experiment"):
        call_command("reset_test_data", load_stopped=True)


def test_missing_marker_refuses_without_writes(experiment, settings):
    original, _ = experiment()
    with connection.cursor() as cursor:
        cursor.execute(f"COMMENT ON DATABASE {connection.ops.quote_name(settings.TEST_DATABASE_NAME)} IS NULL")
    with pytest.raises(CommandError, match="marker"):
        experiment()
    assert models.Seat.objects.get().pk == original["shows"][0]["seats"][0]["id"]


def test_reset_requires_load_confirmation_and_no_other_clients(experiment):
    original, _ = experiment()
    with pytest.raises(CommandError, match="Stop the previous load"):
        call_command("reset_test_data")
    other = connection.copy(alias="other_experiment_client")
    try:
        with other.cursor() as cursor:
            cursor.execute("SELECT 1")
        with pytest.raises(CommandError, match="Other database clients"):
            experiment()
    finally:
        other.close()
    assert models.Seat.objects.get().pk == original["shows"][0]["seats"][0]["id"]
