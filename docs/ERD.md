# Physical data model

The names below correspond to Django models in `tickets/models.py` and tables named `tickets_<model>`. UUIDs identify orders and tickets; other primary keys are bigint. Django also creates its session and content-type infrastructure tables.

```mermaid
erDiagram
    Account ||--o{ Order : customer
    Organizer ||--o{ Account : scopes_organizer_accounts
    Organizer ||--o{ Promo : owns_codes
    Organizer ||--o{ Concert : organizes
    Concert ||--o{ Show : schedules
    Show ||--o{ Zone : prices
    Zone ||--o{ Seat : contains
    Show ||--o{ Order : booked_for
    Promo o|--o{ Order : applied_to
    Order ||--|{ Ticket : contains
    Seat ||--o{ Ticket : history
    Seat ||--o| Claim : current_occupancy
    Order ||--o{ Claim : owns
    Ticket ||--o| Claim : reserves
    Account {
        bigint id PK
        string role "customer or organizer"
        bigint organizer_id FK "required for organizer, null for customer"
        string name
        string email
        string email_key "unique with role"
        string phone "unique for customers"
        string password_hash
    }
    Organizer {
        bigint id PK
        string name
        string email
        string email_key UK "nullable"
        string phone UK "nullable"
    }
    Concert {
        bigint id PK
        bigint organizer_id FK
        string name
        text description
    }
    Show {
        bigint id PK
        bigint concert_id FK
        timestamptz starts_at "unique with concert"
        string location
    }
    Zone {
        bigint id PK
        bigint show_id FK
        string name "unique with show"
        decimal price
    }
    Seat {
        bigint id PK
        bigint zone_id FK
        string number "unique with zone"
    }
    Promo {
        bigint id PK
        bigint organizer_id FK
        string code
        string key "unique with organizer"
        boolean enabled
        date start_date "nullable"
        date end_date "nullable"
        string kind
        decimal value
        boolean removed
    }
    Order {
        uuid id PK
        bigint customer_id FK
        bigint show_id FK
        bigint promo_id FK "nullable"
        timestamptz created_at
        uuid checkout_key "optional; unique per customer"
        string checkout_fingerprint "original checkout payload digest"
        timestamptz deadline
        string name
        string email
        string phone
        string status
        decimal subtotal
        decimal discount
        decimal total
        string promo_code
        timestamptz paid_at "nullable, permanent lock"
        timestamptz cancelled_at "nullable"
        string cancellation_reason
        timestamptz refunded_at "nullable"
        decimal refund_amount "nullable; zero is valid"
    }
    Ticket {
        uuid id PK
        uuid order_id FK
        bigint seat_id FK "unique with order"
        string holder
        decimal unit_price
    }
    Claim {
        bigint id PK
        bigint seat_id FK,UK
        uuid order_id FK
        uuid ticket_id FK,UK
    }
```

A seat belongs to a show through its zone. Zone moves carry their seats together; service validation prevents moving a zone with ticket history. Every order contains 1–2 distinct seats from its show, enforced by transactional services and the order/seat uniqueness constraint. Claims and their tickets must reference the same seat and order; only the service creates them.

`PROTECT` retains transaction dependencies. Concert/show configuration can cascade only after service history checks. Promo removal is logical and never deletes original identity. Current occupancy and historical tickets are intentionally separate. These constraints complement service-level rules; direct SQL by a database owner is not a supported application operation.

Ownership is enforced in every backend service/query, including foreign-key selectors, order actions and reports. Concerts and promos have fixed organization ownership; child entities inherit it through their parents. Public signup atomically creates an account and organizer profile. The role/organization database check prevents a customer from having organization authority or an organizer account from lacking a profile. Organizer profiles are edited through the account's own profile route and cannot be created/deleted in the backend. Codes are unique within their organization even after logical removal.
