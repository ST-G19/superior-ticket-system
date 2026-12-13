"""Lab-only replacement for tickets.services.show_details. No change to lock scope."""
from tickets import services as s


@s.serialized(read_only=True)
def show_details(show_id, *, _now):
    show = s.get(s.Show, show_id)
    show.public_status = s._show_status(show, _now)
    if not show.public_status:
        raise s.RuleError(s._('This show is not yet publicly configured.'))
    states = dict(s.active_claims(_now).filter(
        seat__zone__show=show).values_list('seat_id', 'order__status'))
    show.seat_rows = []
    for zone in show.zones.order_by('id'):
        seats = list(zone.seats.order_by('number'))
        for seat in seats:
            seat.public_status = {'pending': 'reserved', 'paid': 'sold'}.get(
                states.get(seat.pk), 'available')
        show.seat_rows.append((zone, seats))
    return show
