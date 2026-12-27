"""Open-arrival JSON API workloads for the isolated Compose experiment."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from http.client import HTTPConnection, HTTPException
import json
import math
import random
import time
import uuid


def tokens(manifest):
    """Pre-authenticate synthetic buyers outside the timed HTTP path."""
    from tickets.api import _issue_token
    from tickets.models import Account

    ids = [customer["id"] for customer in manifest["customers"]]
    accounts = Account.objects.filter(role="customer").in_bulk(ids)
    return {pk: _issue_token(accounts[pk]) for pk in ids}


def _redact(value):
    if isinstance(value, list):
        return [_redact(item) for item in value]
    if isinstance(value, dict):
        return {k: _redact(v) for k, v in value.items()
                if k not in {"name", "email", "phone", "holder", "holders", "organizer", "access_token"}}
    return value


def request(manifest, emit, t0, operation, customer, token, show, seats,
            order_id=None, journey="", scheduled=None, *, retry_key=None):
    """Make a single attempt, recording even missing or malformed responses."""
    show_path = f"/shows/{show['id']}"
    path = {
        "catalog": "/concerts", "detail": f"/concerts/{manifest['concert_id']}",
        "show": show_path, "preview": show_path + "/checkout/preview",
        "checkout": show_path + "/checkout", "pay": f"/orders/{order_id}/pay",
        "query": f"/orders/{order_id}", "cancel": f"/orders/{order_id}/cancel",
    }[operation]
    method = "POST" if operation in {"preview", "checkout", "pay", "cancel"} else "GET"
    payload = None
    if operation == "checkout":
        payload = {**{key: customer[key] for key in ("name", "email", "phone")},
                   "seats": seats, "holders": [customer["name"]] * len(seats)}
    elif operation == "preview":
        payload = {"seats": seats}
    elif operation == "pay":
        payload = {"result": "success"}
    data = json.dumps(payload).encode() if payload is not None else None
    rid = uuid.uuid4().hex
    headers = {"Host": "localhost", "Cookie": "django_language=en",
               "Content-Type": "application/json", "X-Request-ID": rid}
    checkout_key = None
    if operation == 'checkout' and manifest.get('keyed'):
        checkout_key = retry_key or str(uuid.uuid4())
        headers['Idempotency-Key'] = checkout_key
    if token and operation not in {"catalog", "detail", "show"}:
        headers["Authorization"] = f"Bearer {token}"
    connection = HTTPConnection("app", 8000, timeout=5)
    retry_after = None
    started = datetime.now(timezone.utc).isoformat()
    start = time.monotonic()
    try:
        connection.request(method, "/api/v1" + path, data, headers)
        response = connection.getresponse()
        raw = response.read()
        status = response.status
        if status == 503:
            retry_after = response.getheader('Retry-After')
    except (HTTPException, OSError) as exc:
        status = None
        body = {"detail": type(exc).__name__}
    finally:
        end = time.monotonic()
        finished = datetime.now(timezone.utc).isoformat()
        connection.close()
    if status is not None:
        try:
            body = json.loads(raw)
        except ValueError:
            body = {"invalid_response": True}
        if operation == "catalog" and isinstance(body, list):
            body = {"count": len(body), "ids": [row.get("id") for row in body if isinstance(row, dict)]}
        if not isinstance(body, dict):
            body = {"invalid_response": True}
    evidence = body
    if operation in {"show", "detail"}:
        evidence = {k: v for k, v in body.items() if k in {"id", "status", "detail", "invalid_response"}}
    emit({
        "run_id": manifest["run_id"], "request_id": rid, "operation": operation,
        "customer_id": customer["id"] if customer else None, "show_id": show["id"],
        "seat_ids": seats, "started_at": started, "finished_at": finished,
        "http_status": status, "order_id": body.get("id") if operation == "checkout" else order_id,
        "body": _redact(evidence), "elapsed_ms": (end - start) * 1000,
        "at": start - t0, "lag_ms": None if scheduled is None else (start - t0 - scheduled) * 1000,
        "retry_after": retry_after,
        "journey": journey, "checkout_key": checkout_key,
    })
    expected = 201 if operation == "checkout" else 200
    return body if status == expected and not body.get("invalid_response") else {}


def run(manifest, scenario, rate, seconds, seed, emit, t0):
    """Schedule starts independently of completions and drain all journeys."""
    rng = random.Random(seed)
    shows = manifest["shows"]
    customers = list(manifest["customers"])
    rng.shuffle(customers)
    auth = {} if scenario == "show" else tokens(manifest)
    jobs = []

    def journey(at, name, customer, show, seats, actions, pauses=()):
        token = auth.get(customer["id"]) if customer else None
        order_id = None
        for step, operation in enumerate(actions):
            if step:
                time.sleep(pauses[step - 1])
            result = request(manifest, emit, t0, operation, customer, token, show, seats,
                             order_id, name, at if step == 0 else None)
            if not result:
                break
            if operation == "checkout":
                order_id = result.get("id")
                if not order_id:
                    break

    if scenario == "normal":
        count = round(rate * seconds)
        buyers = round(count * 0.20)
        browse = ("catalog", "detail", "show")
        buy = browse + ("preview", "checkout", "pay", "query")
        cancel = buy + ("cancel", "query")
        def segment(n):
            purchases, refunds = round(n * 0.2), round(n * 0.05)
            items = [browse] * (n - purchases) + [buy] * (purchases - refunds) + [cancel] * refunds
            rng.shuffle(items)
            return items

        # Preserve the workload mix in each portion of the extended normal schedule.
        split = round(rate * 60) if seconds == 240 and rate in (1, 4) else 0
        mix = segment(split) + segment(count - split)
        inventory = [[seat["id"] for seat in show["seats"]] for show in shows]
        for seats in inventory:
            rng.shuffle(seats)
        if buyers > len(customers) or buyers > len(shows) * min(map(len, inventory)):
            raise ValueError("Not enough distinct buyers or seats for this run")
        buyer = 0
        for i, actions in enumerate(mix):
            customer, seats = None, []
            index = i % len(shows)
            if actions != browse:
                index = buyer % len(shows)
                customer, seats = customers[buyer], [inventory[index].pop()]
                buyer += 1
            pauses = [rng.uniform(0.1, 0.3) for _ in actions[1:]]
            jobs.append(((i + rng.random()) / rate, f"normal-{i}", customer, shows[index], seats, actions, pauses))
    elif scenario in {"flash", "hot"}:
        seats = [s["id"] for s in shows[0]["seats"]]
        groups = manifest.get("contest_seats", 100)
        if not 1 <= groups <= len(seats) or len(customers) < groups * 5:
            raise ValueError("Sale requires five customers per target seat")
        seats = seats[:groups]
        rng.shuffle(seats)
        # Use the same logical target subset across paired trials.
        hot = next(s["id"] for s in shows[0]["seats"] if s["name"] == "A1")
        for i in range(groups * 5):
            group = i // 5
            seat = hot if scenario == "hot" else seats[group]
            jobs.append((2 + group * seconds / groups, f"{scenario}-{i}", customers[i], shows[0], [seat], ("checkout",)))
        for i in range(math.ceil(seconds + 6)):
            jobs.append((i, f"probe-{i}", None, shows[1], [], ("show",)))
    elif scenario == "show":
        for i in range(round(rate * seconds)):
            jobs.append((i / rate, f"show-{i}", None, shows[0], [], ("show",)))
    else:
        raise ValueError(f"Unknown scenario {scenario!r}")

    with ThreadPoolExecutor(max_workers=512) as pool:
        futures = []
        for job in sorted(jobs, key=lambda row: row[0]):
            delay = t0 + job[0] - time.monotonic()
            if delay > 0:
                time.sleep(delay)
            futures.append(pool.submit(journey, *job))
        for future in futures:
            future.result()
