"""Numbered migrations run inside the repository write transaction."""

MIGRATIONS = {
    1: (
        """
        CREATE TABLE procurement_suppliers (
            id TEXT PRIMARY KEY NOT NULL,
            name TEXT NOT NULL CHECK (length(trim(name)) > 0),
            tax_id TEXT NOT NULL,
            address TEXT NOT NULL,
            contact TEXT NOT NULL,
            phone TEXT NOT NULL,
            created_at TEXT NOT NULL,
            created_by TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            updated_by TEXT NOT NULL,
            version INTEGER NOT NULL CHECK (version > 0)
        )
        """,
        "CREATE INDEX procurement_suppliers_name_idx ON procurement_suppliers(name COLLATE NOCASE, id)",
    ),
    2: (
        """CREATE TABLE procurement_sales_sources (
            order_no TEXT PRIMARY KEY NOT NULL,
            snapshot TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )""",
        """CREATE TABLE procurement_purchase_orders (
            id TEXT PRIMARY KEY NOT NULL,
            sales_no TEXT NOT NULL REFERENCES procurement_sales_sources(order_no),
            supplier_id TEXT NOT NULL REFERENCES procurement_suppliers(id),
            supplier TEXT NOT NULL, supplier_address TEXT NOT NULL,
            supplier_contact TEXT NOT NULL, supplier_phone TEXT NOT NULL,
            buyer_code TEXT NOT NULL, purchase_date TEXT NOT NULL,
            daily_sequence INTEGER NOT NULL CHECK (daily_sequence > 0),
            currency TEXT NOT NULL CHECK (currency IN ('CNY','USD')),
            created_by TEXT NOT NULL, created_at TEXT NOT NULL,
            UNIQUE (purchase_date, daily_sequence)
        )""",
        """CREATE TABLE procurement_purchase_lines (
            purchase_no TEXT NOT NULL REFERENCES procurement_purchase_orders(id),
            demand_line TEXT NOT NULL, position INTEGER NOT NULL,
            quantity INTEGER NOT NULL CHECK (quantity > 0),
            unit_price_minor INTEGER NOT NULL CHECK (unit_price_minor > 0),
            urgent INTEGER NOT NULL CHECK (urgent IN (0, 1)),
            included_tax INTEGER NOT NULL CHECK (included_tax IN (0, 1)),
            arrival_date TEXT NOT NULL, note TEXT NOT NULL,
            PRIMARY KEY (purchase_no, demand_line)
        )""",
        "CREATE INDEX procurement_purchase_lines_demand_idx ON procurement_purchase_lines(demand_line)",
        """CREATE TABLE procurement_payments (
            purchase_no TEXT PRIMARY KEY NOT NULL REFERENCES procurement_purchase_orders(id),
            amount_minor INTEGER NOT NULL CHECK (amount_minor > 0),
            paid_at TEXT NOT NULL, method TEXT NOT NULL, voucher TEXT NOT NULL,
            created_by TEXT NOT NULL, created_at TEXT NOT NULL
        )""",
        """CREATE TABLE procurement_receipts (
            id TEXT PRIMARY KEY NOT NULL, purchase_no TEXT NOT NULL, demand_line TEXT NOT NULL,
            received_at TEXT NOT NULL, warehouse TEXT NOT NULL, receiver TEXT NOT NULL,
            arrived INTEGER NOT NULL CHECK (arrived > 0),
            accepted INTEGER NOT NULL CHECK (accepted >= 0 AND accepted <= arrived),
            created_by TEXT NOT NULL, created_at TEXT NOT NULL,
            FOREIGN KEY (purchase_no, demand_line) REFERENCES procurement_purchase_lines(purchase_no, demand_line)
        )""",
        "CREATE INDEX procurement_receipts_line_idx ON procurement_receipts(purchase_no, demand_line)",
        """CREATE TABLE procurement_receipt_archives (
            id TEXT PRIMARY KEY NOT NULL, receipt_id TEXT NOT NULL REFERENCES procurement_receipts(id),
            quantity INTEGER NOT NULL CHECK (quantity > 0),
            created_by TEXT NOT NULL, created_at TEXT NOT NULL
        )""",
        "CREATE INDEX procurement_receipt_archives_receipt_idx ON procurement_receipt_archives(receipt_id)",
        """CREATE TABLE procurement_shipments (
            id TEXT PRIMARY KEY NOT NULL, sales_no TEXT NOT NULL REFERENCES procurement_sales_sources(order_no),
            demand_line TEXT NOT NULL, ship_date TEXT NOT NULL, reference TEXT NOT NULL,
            quantity INTEGER NOT NULL CHECK (quantity > 0),
            created_by TEXT NOT NULL, created_at TEXT NOT NULL
        )""",
        "CREATE INDEX procurement_shipments_line_idx ON procurement_shipments(sales_no, demand_line)",
        """CREATE TABLE procurement_workflow_requests (
            id TEXT PRIMARY KEY NOT NULL, fingerprint TEXT NOT NULL, result TEXT NOT NULL
        )""",
    ),
    3: (
        """ALTER TABLE procurement_purchase_lines
           ADD COLUMN tax_confirmed INTEGER NOT NULL DEFAULT 0 CHECK (tax_confirmed IN (0, 1))""",
        "UPDATE procurement_purchase_lines SET tax_confirmed = 1 WHERE included_tax = 1",
    ),
    4: (
        """CREATE TABLE procurement_purchase_line_sources (
            purchase_no TEXT NOT NULL, line_id TEXT NOT NULL,
            sales_no TEXT NOT NULL REFERENCES procurement_sales_sources(order_no),
            demand_line TEXT NOT NULL,
            allocated INTEGER NOT NULL CHECK (allocated > 0),
            PRIMARY KEY (purchase_no, line_id),
            FOREIGN KEY (purchase_no, line_id) REFERENCES procurement_purchase_lines(purchase_no, demand_line)
        )""",
        """INSERT INTO procurement_purchase_line_sources (purchase_no, line_id, sales_no, demand_line, allocated)
           SELECT l.purchase_no, l.demand_line, p.sales_no, l.demand_line, l.quantity
           FROM procurement_purchase_lines l JOIN procurement_purchase_orders p ON p.id = l.purchase_no""",
        """CREATE INDEX procurement_line_sources_demand_idx
           ON procurement_purchase_line_sources(sales_no, demand_line)""",
        """CREATE TABLE procurement_purchase_reductions (
            id TEXT PRIMARY KEY NOT NULL, purchase_no TEXT NOT NULL, line_id TEXT NOT NULL,
            quantity INTEGER NOT NULL CHECK (quantity > 0),
            reason TEXT NOT NULL, created_by TEXT NOT NULL, created_at TEXT NOT NULL,
            FOREIGN KEY (purchase_no, line_id) REFERENCES procurement_purchase_lines(purchase_no, demand_line)
        )""",
        """CREATE INDEX procurement_purchase_reductions_line_idx
           ON procurement_purchase_reductions(purchase_no, line_id)""",
        """CREATE TABLE procurement_supplier_quotes (
            supplier_id TEXT NOT NULL REFERENCES procurement_suppliers(id), product_code TEXT NOT NULL,
            available INTEGER CHECK (available >= 0), unit_price_minor INTEGER CHECK (unit_price_minor > 0),
            currency TEXT NOT NULL CHECK (currency IN ('CNY','USD')), arrival_date TEXT NOT NULL,
            updated_by TEXT NOT NULL, updated_at TEXT NOT NULL,
            PRIMARY KEY (product_code, supplier_id)
        )""",
    ),
    5: (
        """CREATE TABLE procurement_purchase_attachments (
            id TEXT PRIMARY KEY NOT NULL,
            purchase_no TEXT NOT NULL REFERENCES procurement_purchase_orders(id),
            name TEXT NOT NULL, content BLOB NOT NULL,
            created_by TEXT NOT NULL, created_at TEXT NOT NULL
        )""",
        """CREATE INDEX procurement_purchase_attachments_order_idx
           ON procurement_purchase_attachments(purchase_no)""",
    ),
    6: (
        """CREATE TABLE procurement_payment_requests (
            id TEXT PRIMARY KEY NOT NULL, purchase_no TEXT NOT NULL REFERENCES procurement_purchase_orders(id),
            amount_minor INTEGER NOT NULL CHECK (amount_minor > 0), currency TEXT NOT NULL,
            status TEXT NOT NULL CHECK (status IN ('pending','approved','rejected')),
            applicant TEXT NOT NULL, applied_at TEXT NOT NULL, note TEXT NOT NULL,
            reviewer TEXT NOT NULL DEFAULT '', reviewed_at TEXT NOT NULL DEFAULT '', decision_note TEXT NOT NULL DEFAULT ''
        )""",
        """CREATE UNIQUE INDEX procurement_payment_requests_active_idx
           ON procurement_payment_requests(purchase_no) WHERE status IN ('pending','approved')""",
        "CREATE INDEX procurement_payment_requests_order_idx ON procurement_payment_requests(purchase_no)",
    ),
    7: (
        "ALTER TABLE procurement_purchase_attachments ADD COLUMN active INTEGER NOT NULL DEFAULT 1",
        "ALTER TABLE procurement_payment_requests ADD COLUMN original_applicant TEXT NOT NULL DEFAULT ''",
        "UPDATE procurement_payment_requests SET original_applicant=applicant WHERE status='pending'",
        """ALTER TABLE procurement_purchase_lines ADD COLUMN active INTEGER NOT NULL DEFAULT 1""",
        """CREATE TABLE procurement_purchase_reviews (
            purchase_no TEXT NOT NULL REFERENCES procurement_purchase_orders(id),
            version INTEGER NOT NULL, status TEXT NOT NULL CHECK(status IN ('pending','approved','rejected')),
            applicant TEXT NOT NULL, submitted_at TEXT NOT NULL,
            reviewer TEXT NOT NULL DEFAULT '', reviewed_at TEXT NOT NULL DEFAULT '', note TEXT NOT NULL DEFAULT '',
            legacy INTEGER NOT NULL DEFAULT 0, PRIMARY KEY (purchase_no, version)
        )""",
        """INSERT INTO procurement_purchase_reviews (purchase_no, version, status, applicant, submitted_at, legacy)
           SELECT o.id, 1, 'pending', o.created_by, o.created_at, 1 FROM procurement_purchase_orders o
           WHERE NOT EXISTS (SELECT 1 FROM procurement_payments p WHERE p.purchase_no = o.id)
           AND EXISTS (SELECT 1 FROM procurement_purchase_lines l WHERE l.purchase_no = o.id AND l.quantity >
             COALESCE((SELECT SUM(r.quantity) FROM procurement_purchase_reductions r
                       WHERE r.purchase_no = l.purchase_no AND r.line_id = l.demand_line), 0))""",
    ),
    8: (
        "ALTER TABLE procurement_payment_requests ADD COLUMN supplier_bank_account TEXT NOT NULL DEFAULT ''",
        "ALTER TABLE procurement_payment_requests ADD COLUMN payer_bank_account TEXT NOT NULL DEFAULT ''",
        "ALTER TABLE procurement_payment_requests ADD COLUMN bank_memo TEXT NOT NULL DEFAULT ''",
    ),
    9: (
        """CREATE TABLE procurement_direct_shipments (
            id TEXT PRIMARY KEY NOT NULL, purchase_no TEXT NOT NULL, line_id TEXT NOT NULL,
            ship_date TEXT NOT NULL, tracking_no TEXT NOT NULL,
            quantity INTEGER NOT NULL CHECK (quantity > 0),
            created_by TEXT NOT NULL, created_at TEXT NOT NULL,
            FOREIGN KEY (purchase_no, line_id) REFERENCES procurement_purchase_line_sources(purchase_no, line_id)
        )""",
        "CREATE INDEX procurement_direct_shipments_line_idx ON procurement_direct_shipments(purchase_no, line_id)",
        """CREATE TABLE procurement_direct_signatures (
            id TEXT PRIMARY KEY NOT NULL, shipment_id TEXT NOT NULL REFERENCES procurement_direct_shipments(id),
            signed_date TEXT NOT NULL, signer TEXT NOT NULL,
            quantity INTEGER NOT NULL CHECK (quantity > 0), created_by TEXT NOT NULL, created_at TEXT NOT NULL
        )""",
        "CREATE INDEX procurement_direct_signatures_batch_idx ON procurement_direct_signatures(shipment_id)",
    ),
    10: (
        """CREATE TABLE procurement_delivery_photos (
            id TEXT PRIMARY KEY NOT NULL,
            batch_type TEXT NOT NULL CHECK (batch_type IN ('receipt', 'direct')),
            batch_id TEXT NOT NULL,
            name TEXT NOT NULL,
            content BLOB NOT NULL,
            created_by TEXT NOT NULL,
            created_at TEXT NOT NULL
        )""",
        "CREATE INDEX procurement_delivery_photos_batch_idx ON procurement_delivery_photos(batch_type, batch_id)",
    ),
    11: (
        """CREATE TABLE procurement_import_orders (
            order_no TEXT PRIMARY KEY COLLATE NOCASE, customer TEXT NOT NULL, salesperson TEXT NOT NULL,
            delivery_date TEXT NOT NULL, document TEXT NOT NULL
        )""",
        "CREATE TABLE procurement_import_baseline (order_no TEXT PRIMARY KEY COLLATE NOCASE)",
        "CREATE TABLE procurement_import_clock (id INTEGER PRIMARY KEY CHECK (id=1), slot TEXT NOT NULL)",
    ),
    12: (
        """CREATE TABLE procurement_arrival_notices (
            receipt_id TEXT PRIMARY KEY REFERENCES procurement_receipts(id),
            message_key TEXT NOT NULL UNIQUE, salesperson TEXT NOT NULL, text TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'pending', error TEXT NOT NULL DEFAULT '',
            attempt REAL NOT NULL DEFAULT 0, message_id TEXT NOT NULL DEFAULT '')""",
    ),
    13: (
        "ALTER TABLE procurement_payment_requests ADD COLUMN requested_method TEXT NOT NULL DEFAULT ''",
    ),
}
