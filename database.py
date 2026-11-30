import re
import sqlite3
from datetime import date, timedelta
from typing import Any, Optional

DB_NAME = "crm.db"

# Next Best Offer trigger: customer-owned machines above this many operating hours
# are flagged for a replacement / overhaul offer (see get_customer_360()).
HIGH_HOURS_THRESHOLD = 2500

# Next Best Offer trigger: warranties that are expired or expire within this many days
WARRANTY_WARNING_DAYS = 90


def _add_column_if_missing(cursor: sqlite3.Cursor, table: str, column: str, declaration: str) -> None:
    """Safe migration helper: add `column` to `table` only if it does not exist yet (keeps all data)."""
    existing_cols = [row[1] for row in cursor.execute(f"PRAGMA table_info({table})")]
    if column not in existing_cols:
        # Table/column names are fixed strings from init_db(), never user input
        cursor.execute(f"ALTER TABLE {table} ADD COLUMN {column} {declaration}")


def get_connection():
    conn = sqlite3.connect(DB_NAME, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    """Create all tables (3 core + service_logs) and load demo data if the database is empty."""
    conn = get_connection()
    c = conn.cursor()

    # 1. Customers (B2B contracting companies & contacts)
    c.execute('''CREATE TABLE IF NOT EXISTS customers (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        company_name TEXT NOT NULL,
        contact_person TEXT,
        email TEXT,
        phone TEXT,
        industry TEXT,
        marketing_consent INTEGER DEFAULT 1 -- GDPR Art. 21: 1 = opted in, 0 = opted out
    )''')

    # 2. Machines (Heavy equipment & inventory)
    c.execute('''CREATE TABLE IF NOT EXISTS machines (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        model_name TEXT NOT NULL,
        serial_number TEXT UNIQUE,
        operating_hours INTEGER,
        price REAL,
        status TEXT DEFAULT 'In Stock', -- In Stock, Reserved, Sold
        customer_id INTEGER,
        warranty_expiry TEXT, -- ISO date, e.g. '2027-06-30'
        FOREIGN KEY (customer_id) REFERENCES customers (id)
    )''')

    # 3. Deals (Sales pipeline & quotes)
    c.execute('''CREATE TABLE IF NOT EXISTS deals (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        title TEXT NOT NULL,
        customer_id INTEGER,
        machine_id INTEGER,
        value REAL,
        stage TEXT DEFAULT 'Lead', -- Lead, Quote, Negotiation, Won, Lost
        created_at TEXT, -- ISO date the deal was opened, e.g. '2026-10-01'
        closed_at TEXT,  -- ISO date the deal reached Won/Lost; NULL while open
        FOREIGN KEY (customer_id) REFERENCES customers (id),
        FOREIGN KEY (machine_id) REFERENCES machines (id)
    )''')

    # 4. Service logs (maintenance, repairs & warranty work per machine)
    c.execute('''CREATE TABLE IF NOT EXISTS service_logs (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        machine_id INTEGER NOT NULL,
        service_date TEXT,
        service_type TEXT,
        description TEXT,
        cost REAL,
        status TEXT DEFAULT 'Scheduled', -- Scheduled, Completed
        downtime_hours REAL, -- hours the machine was out of operation
        csat_score INTEGER,  -- customer satisfaction 1-5; NULL while Scheduled
        FOREIGN KEY (machine_id) REFERENCES machines (id)
    )''')

    # Older databases may have a service_logs table without service_type: add it
    existing = [row[1] for row in c.execute("PRAGMA table_info(service_logs)")]
    if "service_type" not in existing:
        c.execute("ALTER TABLE service_logs ADD COLUMN service_type TEXT")

    # Older databases may have a customers table without marketing_consent: add it
    # (existing rows keep all their data and get the column default)
    customer_cols = [row[1] for row in c.execute("PRAGMA table_info(customers)")]
    if "marketing_consent" not in customer_cols:
        c.execute("ALTER TABLE customers ADD COLUMN marketing_consent INTEGER DEFAULT 1")

    # Sprint 2 heavy-machinery KPI columns (sales cycle, warranty, downtime, CSAT)
    _add_column_if_missing(c, "deals", "created_at", "TEXT")
    _add_column_if_missing(c, "deals", "closed_at", "TEXT")
    _add_column_if_missing(c, "machines", "warranty_expiry", "TEXT")
    _add_column_if_missing(c, "service_logs", "downtime_hours", "REAL")
    _add_column_if_missing(c, "service_logs", "csat_score", "INTEGER")

    conn.commit()
    conn.close()

    # Fill an empty database with realistic demo data
    load_demo_data()


# ---------------------------------------------------------------------------
# Demo data (ids are assigned 1..N in insertion order, so the foreign keys
# below refer to the position of the row in the list above them)
# ---------------------------------------------------------------------------
# (company_name, contact_person, email, phone, industry, marketing_consent)
DEMO_CUSTOMERS = [
    ("Nordic Earthworks Oy", "Pekka Virtanen", "pekka@nordicearthworks.fi", "+358 40 123 4567", "Earthmoving & Excavation", 1),
    ("Alpine Forestry & Timber GmbH", "Lukas Weber", "l.weber@alpineforestry.de", "+49 170 987 6543", "Forestry", 1),
    ("Granite Quarry & Mining AB", "Johan Lindqvist", "johan@granitemining.se", "+46 70 555 6677", "Mining & Quarrying", 0),
    ("Metro Infrastructure Contractors", "Laura Korhonen", "laura@metroinfra.fi", "+358 40 888 9900", "Civil Engineering", 1),
    ("Baltic Port & Logistics Ltd", "Mari Tamm", "mari.tamm@balticport.ee", "+372 5555 1212", "Port & Logistics", 0),
    ("Highland Aggregates Ltd", "Callum Reid", "callum.reid@highlandagg.co.uk", "+44 7700 900123", "Aggregates & Recycling", 1),
]

# The Liebherr's warranty is computed relative to today, so the "warranty expiring
# soon" Next Best Offer always shows in the demo, whenever the app is presented.
_WARRANTY_SOON = (date.today() + timedelta(days=45)).isoformat()

# (model_name, serial_number, operating_hours, price, status, customer_id, warranty_expiry)
DEMO_MACHINES = [
    ("Caterpillar 320 Excavator", "CAT-320-8841", 1450, 165000.0, "In Stock", None, "2028-03-31"),
    ("Komatsu PC210LC-11 Excavator", "KOM-210-4412", 3200, 128000.0, "Reserved", 1, "2027-09-30"),
    ("Volvo L90H Wheel Loader", "VOL-L90-9920", 850, 189000.0, "In Stock", None, "2028-01-31"),
    ("John Deere 1270G Harvester", "JD-1270-3310", 4100, 295000.0, "Sold", 2, "2026-08-31"),  # expired
    ("Sandvik DX800 Surface Drill Rig", "SAN-800-1102", 2900, 340000.0, "In Stock", None, "2027-12-31"),
    ("Liebherr LH 60 M Material Handler", "LIE-LH60-2207", 5200, 210000.0, "Sold", 5, _WARRANTY_SOON),
    ("Hitachi ZX350LC-7 Excavator", "HIT-350-6015", 2100, 175000.0, "Reserved", 6, "2027-11-30"),
    ("Caterpillar D6 Dozer", "CAT-D6-3374", 1750, 232000.0, "In Stock", None, "2028-06-30"),
]

# (title, customer_id, machine_id, value, stage, created_at, closed_at)
# closed_at is only set for Won/Lost deals (sales-cycle length = closed_at - created_at)
DEMO_DEALS = [
    ("Komatsu PC210 + Bucket Attachment Package", 1, 2, 134000.0, "Negotiation", "2026-09-10", None),
    ("Harvester Delivery & 2-Year Service Contract", 2, 4, 310000.0, "Won", "2026-06-02", "2026-08-14"),
    ("Quote: Volvo L90H for Winter Operations", 4, 3, 189000.0, "Quote", "2026-10-15", None),
    ("New Surface Drill Rig Inquiry", 3, 5, 340000.0, "Lead", "2026-11-12", None),
    ("Liebherr Material Handler - Port Fleet Upgrade", 5, 6, 218000.0, "Won", "2026-05-20", "2026-07-28"),
    ("Hitachi ZX350LC + Hydraulic Breaker", 6, 7, 182000.0, "Negotiation", "2026-09-25", None),
    ("Cat D6 Dozer for Quarry Haul Road", 3, 8, 240000.0, "Lost", "2026-07-01", "2026-09-05"),
]

# (machine_id, service_date, service_type, description, cost, status, downtime_hours, csat_score)
# csat_score (1-5) is NULL while a service is still Scheduled
DEMO_SERVICE_LOGS = [
    (4, "2026-09-15", "Warranty Inspection", "Annual harvester head inspection, no faults found", 850.0, "Completed", 2.0, 5),
    (2, "2026-10-20", "Hydraulic Repair", "Replaced boom cylinder seals and hydraulic hoses", 3200.0, "Completed", 16.5, 3),
    (6, "2026-11-05", "Scheduled Maintenance", "500h service: engine oil, filters and greasing", 1450.0, "Completed", 4.0, 4),
    (1, "2026-12-02", "Pre-Delivery Inspection", "Pre-sale check of tracks and undercarriage", 600.0, "Scheduled", None, None),
]


def load_demo_data(force=False):
    """Insert demo customers, machines, deals and service logs.

    force=False: only runs when the customers table is empty.
    force=True:  wipes customers, machines, deals and service logs first (used by the
                 'Reset Demo Data' button). Returns True if data was loaded.
    """
    conn = get_connection()
    try:
        c = conn.cursor()
        if not force and c.execute("SELECT COUNT(*) FROM customers").fetchone()[0] > 0:
            return False

        # Start from a clean slate so the ids below line up with the foreign keys
        c.execute("DELETE FROM service_logs")
        c.execute("DELETE FROM deals")
        c.execute("DELETE FROM machines")
        c.execute("DELETE FROM customers")
        c.execute(
            "DELETE FROM sqlite_sequence "
            "WHERE name IN ('customers', 'machines', 'deals', 'service_logs')"
        )

        c.executemany(
            "INSERT INTO customers (company_name, contact_person, email, phone, industry, marketing_consent) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            DEMO_CUSTOMERS,
        )
        c.executemany(
            "INSERT INTO machines (model_name, serial_number, operating_hours, price, status, customer_id, "
            "warranty_expiry) VALUES (?, ?, ?, ?, ?, ?, ?)",
            DEMO_MACHINES,
        )
        c.executemany(
            "INSERT INTO deals (title, customer_id, machine_id, value, stage, created_at, closed_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            DEMO_DEALS,
        )
        c.executemany(
            "INSERT INTO service_logs (machine_id, service_date, service_type, description, cost, status, "
            "downtime_hours, csat_score) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            DEMO_SERVICE_LOGS,
        )
        conn.commit()
        return True
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Customer tool functions (Role 1)
#
# Agentic-AI-ready: plain Python in, plain Python out, no Streamlit calls.
# Pages call these directly; a future autonomous agent can expose them as tools
# (docstring = tool description, type hints = argument schema).
# ---------------------------------------------------------------------------
_EMAIL_PATTERN = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def is_valid_email(email: Optional[str]) -> bool:
    """Return True if `email` is empty (email is optional) or looks like a valid address.

    Args:
        email: The email address to check, e.g. "pekka@nordicearthworks.fi".
    """
    email = (email or "").strip()
    return not email or bool(_EMAIL_PATTERN.match(email))


def customer_name_exists(company_name: str, exclude_id: Optional[int] = None) -> bool:
    """Return True if another customer already uses this company name (case-insensitive, trimmed).

    Args:
        company_name: The company name to look up.
        exclude_id: Customer id to ignore (use when editing that customer).
    """
    conn = get_connection()
    try:
        row = conn.execute(
            "SELECT 1 FROM customers WHERE LOWER(TRIM(company_name)) = LOWER(TRIM(?)) "
            "AND id IS NOT ? LIMIT 1",
            (company_name or "", exclude_id),
        ).fetchone()
        return row is not None
    finally:
        conn.close()


def get_all_customers() -> list[dict[str, Any]]:
    """Return all customers, sorted by company name.

    Each item has the keys: id, company_name, contact_person, email, phone,
    industry, marketing_consent (1 = opted in, 0 = opted out).
    """
    conn = get_connection()
    try:
        rows = conn.execute(
            "SELECT id, company_name, contact_person, email, phone, industry, "
            "COALESCE(marketing_consent, 1) AS marketing_consent "
            "FROM customers ORDER BY company_name"
        ).fetchall()
        return [dict(row) for row in rows]
    finally:
        conn.close()


def add_customer(
    company_name: str,
    contact_person: str = "",
    email: str = "",
    phone: str = "",
    industry: str = "",
    marketing_consent: bool = False,
) -> int:
    """Create a new B2B customer and return its new id.

    Args:
        company_name: Required company name (must not be empty).
        contact_person: Main contact at the company.
        email: Contact email (validate with is_valid_email() first).
        phone: Contact phone number.
        industry: Customer industry, e.g. "Forestry".
        marketing_consent: GDPR Art. 21 opt-in for marketing. Defaults to False
            because consent must be actively given.

    Raises:
        ValueError: If company_name is empty.
    """
    company_name = (company_name or "").strip()
    if not company_name:
        raise ValueError("company_name is required")
    conn = get_connection()
    try:
        cur = conn.execute(
            "INSERT INTO customers (company_name, contact_person, email, phone, industry, marketing_consent) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (company_name, contact_person, email, phone, industry, int(bool(marketing_consent))),
        )
        conn.commit()
        return int(cur.lastrowid)
    finally:
        conn.close()


def update_customer(
    customer_id: int,
    company_name: str,
    contact_person: str = "",
    email: str = "",
    phone: str = "",
    industry: str = "",
    marketing_consent: bool = False,
) -> bool:
    """Update an existing customer. Returns True if a row was updated, False if the id does not exist.

    Args:
        customer_id: Id of the customer to update.
        company_name: Required company name (must not be empty).
        contact_person, email, phone, industry: New contact details.
        marketing_consent: GDPR Art. 21 opt-in (True) or opt-out (False) for marketing.

    Raises:
        ValueError: If company_name is empty.
    """
    company_name = (company_name or "").strip()
    if not company_name:
        raise ValueError("company_name is required")
    conn = get_connection()
    try:
        cur = conn.execute(
            "UPDATE customers SET company_name = ?, contact_person = ?, email = ?, "
            "phone = ?, industry = ?, marketing_consent = ? WHERE id = ?",
            (company_name, contact_person, email, phone, industry,
             int(bool(marketing_consent)), customer_id),
        )
        conn.commit()
        return cur.rowcount > 0
    finally:
        conn.close()


def delete_customer(customer_id: int) -> dict[str, Any]:
    """Delete a customer (GDPR Art. 17) only if no machines or deals are linked to them.

    Linked machines/deals (and the service logs on those machines) may have to be
    kept for accounting or warranty reasons, so they are never deleted automatically.

    Args:
        customer_id: Id of the customer to delete.

    Returns:
        {"deleted": bool, "message": str, "linked_machines": int, "linked_deals": int}
    """
    conn = get_connection()
    try:
        row = conn.execute("SELECT company_name FROM customers WHERE id = ?", (customer_id,)).fetchone()
        if row is None:
            return {"deleted": False, "message": f"Customer #{customer_id} does not exist.",
                    "linked_machines": 0, "linked_deals": 0}

        machines = conn.execute(
            "SELECT COUNT(*) FROM machines WHERE customer_id = ?", (customer_id,)
        ).fetchone()[0]
        deals = conn.execute(
            "SELECT COUNT(*) FROM deals WHERE customer_id = ?", (customer_id,)
        ).fetchone()[0]
        if machines or deals:
            return {
                "deleted": False,
                "message": (
                    f"'{row['company_name']}' cannot be deleted: {machines} linked machine(s) and "
                    f"{deals} linked deal(s). Reassign or remove these records first."
                ),
                "linked_machines": machines,
                "linked_deals": deals,
            }

        conn.execute("DELETE FROM customers WHERE id = ?", (customer_id,))
        conn.commit()
        return {"deleted": True, "message": f"Customer '{row['company_name']}' was permanently deleted.",
                "linked_machines": 0, "linked_deals": 0}
    finally:
        conn.close()


def get_customer_360(customer_id: int) -> Optional[dict[str, Any]]:
    """Return a 360° view of one customer, or None if the customer does not exist.

    Returns a dict with:
        customer: the customer row (same keys as get_all_customers()).
        machines: machines linked to the customer (id, model_name, serial_number,
            operating_hours, price, status, warranty_expiry, service_count).
        deals: the customer's deals (id, title, machine, value, stage).
        service_logs: service logs on the customer's machines (id, machine, serial_number,
            service_date, service_type, description, cost, status, downtime_hours, csat_score).
        won_deal_value: sum of 'Won' deal values (EUR).
        completed_service_value: sum of 'Completed' service-log costs (EUR).
        total_customer_value: won_deal_value + completed_service_value (EUR).
        avg_csat: average csat_score (1-5) of Completed, rated services, or None if there are none.
        total_downtime_hours: sum of downtime_hours over all the customer's service logs.
        next_best_offers: list of {"machine", "serial_number", "reason"} suggestions:
            machines over HIGH_HOURS_THRESHOLD hours, without any service logs, or with a
            warranty that is expired or expires within WARRANTY_WARNING_DAYS days.
    """
    conn = get_connection()
    try:
        customer = conn.execute(
            "SELECT id, company_name, contact_person, email, phone, industry, "
            "COALESCE(marketing_consent, 1) AS marketing_consent FROM customers WHERE id = ?",
            (customer_id,),
        ).fetchone()
        if customer is None:
            return None

        machines = [dict(r) for r in conn.execute(
            "SELECT m.id, m.model_name, m.serial_number, m.operating_hours, m.price, m.status, "
            "m.warranty_expiry, "
            "(SELECT COUNT(*) FROM service_logs s WHERE s.machine_id = m.id) AS service_count "
            "FROM machines m WHERE m.customer_id = ? ORDER BY m.model_name",
            (customer_id,),
        ).fetchall()]

        deals = [dict(r) for r in conn.execute(
            "SELECT d.id, d.title, m.model_name AS machine, d.value, d.stage "
            "FROM deals d LEFT JOIN machines m ON m.id = d.machine_id "
            "WHERE d.customer_id = ? ORDER BY d.id DESC",
            (customer_id,),
        ).fetchall()]

        service_logs = [dict(r) for r in conn.execute(
            "SELECT s.id, m.model_name AS machine, m.serial_number, s.service_date, "
            "s.service_type, s.description, s.cost, s.status, s.downtime_hours, s.csat_score "
            "FROM service_logs s JOIN machines m ON m.id = s.machine_id "
            "WHERE m.customer_id = ? ORDER BY s.service_date DESC",
            (customer_id,),
        ).fetchall()]
    finally:
        conn.close()

    won_deal_value = sum(d["value"] or 0 for d in deals if d["stage"] == "Won")
    completed_service_value = sum(s["cost"] or 0 for s in service_logs if s["status"] == "Completed")
    csat_scores = [s["csat_score"] for s in service_logs
                   if s["status"] == "Completed" and s["csat_score"] is not None]
    avg_csat = round(sum(csat_scores) / len(csat_scores), 2) if csat_scores else None
    total_downtime_hours = float(sum(s["downtime_hours"] or 0 for s in service_logs))

    next_best_offers = []
    warning_date = date.today() + timedelta(days=WARRANTY_WARNING_DAYS)
    for m in machines:
        hours = m["operating_hours"] or 0
        if hours > HIGH_HOURS_THRESHOLD:
            next_best_offers.append({
                "machine": m["model_name"], "serial_number": m["serial_number"],
                "reason": f"{hours:,} operating hours (> {HIGH_HOURS_THRESHOLD:,}): "
                          "offer a replacement machine or major overhaul.",
            })
        if m["service_count"] == 0:
            next_best_offers.append({
                "machine": m["model_name"], "serial_number": m["serial_number"],
                "reason": "No service history: offer a service / maintenance contract.",
            })
        try:
            expiry = date.fromisoformat(m["warranty_expiry"]) if m["warranty_expiry"] else None
        except ValueError:
            expiry = None  # ignore malformed dates instead of crashing the 360° view
        if expiry is not None and expiry <= warning_date:
            status = "expired" if expiry < date.today() else "expires"
            next_best_offers.append({
                "machine": m["model_name"], "serial_number": m["serial_number"],
                "reason": f"Warranty expiring soon ({status} {expiry.isoformat()}): "
                          "offer extended warranty or maintenance contract.",
            })

    return {
        "customer": dict(customer),
        "machines": machines,
        "deals": deals,
        "service_logs": service_logs,
        "won_deal_value": float(won_deal_value),
        "completed_service_value": float(completed_service_value),
        "total_customer_value": float(won_deal_value + completed_service_value),
        "avg_csat": avg_csat,
        "total_downtime_hours": total_downtime_hours,
        "next_best_offers": next_best_offers,
    }


if __name__ == "__main__":
    init_db()
    print("Database initialized successfully!")
