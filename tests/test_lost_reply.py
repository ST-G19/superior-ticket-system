"""A loopback proxy drops one real committed checkout response before the buyer sees it."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from http.client import HTTPConnection, RemoteDisconnected
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
from threading import Barrier, Thread
from urllib.parse import urlsplit
from uuid import uuid4

import pytest

from tickets.api import _issue_token
from tickets.models import Order, Ticket, Claim


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize('copies', [2, 10, 50])
def test_network_loss_then_simultaneous_retries(world, live_server, copies):
    server = urlsplit(live_server.url)
    key = str(uuid4())
    path = f'/api/v1/shows/{world.show.pk}/checkout'
    payload = json.dumps(dict(world.contact, seats=[world.seats[0].pk], holders=['Ada']))
    headers = {'Authorization': 'Bearer ' + _issue_token(world.customer),
               'Content-Type': 'application/json', 'Idempotency-Key': key}
    committed = []

    class Drop(BaseHTTPRequestHandler):
        def do_POST(self):
            raw = self.rfile.read(int(self.headers['Content-Length']))
            upstream = HTTPConnection(server.hostname, server.port, timeout=15)
            try:
                upstream.request('POST', path, raw, headers)
                reply = upstream.getresponse()
                committed.append((reply.status, json.loads(reply.read())['id']))
                # Closing without writing HTTP headers forces a real disconnect.
                self.close_connection = True
            finally:
                upstream.close()

    with HTTPServer(('127.0.0.1', 0), Drop) as proxy:
        proxy.timeout = 15
        thread = Thread(target=proxy.handle_request)
        thread.start()
        client = HTTPConnection(*proxy.server_address, timeout=20)
        try:
            client.request('POST', path, payload, headers)
            with pytest.raises(RemoteDisconnected):
                client.getresponse()
        finally:
            client.close()
            thread.join(20)
    assert len(committed) == 1 and committed[0][0] == 201
    gate = Barrier(copies)

    def retry(connection):
        gate.wait(timeout=10)
        connection.request('POST', path, payload, headers)
        response = connection.getresponse()
        return response.status, json.loads(response.read())['id']

    # Establish TCP first so the tiny development server's listen backlog
    # doesn't turn this application-level race into a connection burst.
    with ExitStack() as stack:
        sockets = []
        for _ in range(copies):
            conn = HTTPConnection(server.hostname, server.port, timeout=30)
            stack.callback(conn.close)
            conn.connect()
            sockets.append(conn)
        with ThreadPoolExecutor(max_workers=copies) as pool:
            assert list(pool.map(retry, sockets)) == [(200, committed[0][1])] * copies
    assert Order.objects.count() == Ticket.objects.count() == Claim.objects.count() == 1
    assert str(Order.objects.get(checkout_key=key).pk) == committed[0][1]
