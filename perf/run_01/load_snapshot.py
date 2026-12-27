"""Read the additional order history and pricing fields required by the lab."""
from collections import defaultdict
from datetime import datetime
from decimal import Decimal

from django.db import connection, transaction


def database_snapshot(manifest):
    """Keep the ledger and all supplementary fields on one read-only snapshot."""
    show_ids = [show["id"] for show in manifest["shows"]]

    def encode(value):
        if isinstance(value, datetime):
            return value.isoformat()
        if isinstance(value, Decimal):
            return str(value)
        return value

    with transaction.atomic(), connection.cursor() as cursor:
        cursor.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        cursor.execute("SELECT CURRENT_TIMESTAMP")
        captured_at = cursor.fetchone()[0].isoformat()

        def rows(sql):
            cursor.execute(sql, [show_ids])
            columns = [col.name for col in cursor.description]
            return [dict(zip(columns, map(encode, row))) for row in cursor.fetchall()]

        shows = rows("SELECT id, starts_at FROM tickets_show WHERE id = ANY(%s)")
        by_show = defaultdict(list)
        for seat in rows("""
            SELECT s.id, z.show_id FROM tickets_seat s
            JOIN tickets_zone z ON s.zone_id = z.id WHERE z.show_id = ANY(%s)
        """):
            by_show[seat.pop("show_id")].append(seat)
        for show in shows:
            show["seats"] = by_show[show["id"]]

        orders = rows("""
            SELECT id::text, customer_id, show_id, status, deadline, paid_at, refunded_at,
                   refund_amount, created_at, cancelled_at, total, subtotal, discount,
                   cancellation_reason
            FROM tickets_order WHERE show_id = ANY(%s)
        """)
        if manifest.get('keyed'):
            keys = rows("SELECT id::text, checkout_key::text FROM tickets_order WHERE show_id = ANY(%s)")
            lookup = {r['id']: r['checkout_key'] for r in keys}
            for order in orders:
                order['checkout_key'] = lookup[order['id']]
        tickets = rows("""
            SELECT t.id::text, t.order_id::text, t.seat_id, t.unit_price
            FROM tickets_ticket t JOIN tickets_order o ON t.order_id = o.id
            WHERE o.show_id = ANY(%s)
        """)
        claims = rows("""
            SELECT c.ticket_id::text, c.order_id::text, c.seat_id
            FROM tickets_claim c JOIN tickets_order o ON c.order_id = o.id
            WHERE o.show_id = ANY(%s)
        """)
    return {
        "run_id": manifest["run_id"], "captured_at": captured_at,
        "shows": shows, "orders": orders, "tickets": tickets, "claims": claims,
    }
