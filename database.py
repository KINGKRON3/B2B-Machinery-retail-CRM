import re
import sqlite3
from typing import Any, Optional

DB_NAME = "crm.db"

# Next Best Offer trigger: customer-owned machines above this many operating hours
# are flagged for a replacement / overhaul offer (see get_customer_360()).
HIGH_HOURS_THRESHOLD = 2500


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

# (model_name, serial_number, operating_hours, price, status, customer_id)
DEMO_MACHINES = [
    ("Caterpillar 320 Excavator", "CAT-320-8841", 1450, 165000.0, "In Stock", None),
    ("Komatsu PC210LC-11 Excavator", "KOM-210-4412", 3200, 128000.0, "Reserved", 1),
    ("Volvo L90H Wheel Loader", "VOL-L90-9920", 850, 189000.0, "In Stock", None),
    ("John Deere 1270G Harvester", "JD-1270-3310", 4100, 295000.0, "Sold", 2),
    ("Sandvik DX800 Surface Drill Rig", "SAN-800-1102", 2900, 340000.0, "In Stock", None),
    ("Liebherr LH 60 M Material Handler", "LIE-LH60-2207", 5200, 210000.0, "Sold", 5),
    ("Hitachi ZX350LC-7 Excavator", "HIT-350-6015", 2100, 175000.0, "Reserved", 6),
    ("Caterpillar D6 Dozer", "CAT-D6-3374", 1750, 232000.0, "In Stock", None),
]

# (title, customer_id, machine_id, value, stage)
DEMO_DEALS = [
    ("Komatsu PC210 + Bucket Attachment Package", 1, 2, 134000.0, "Negotiation"),
    ("Harvester Delivery & 2-Year Service Contract", 2, 4, 310000.0, "Won"),
    ("Quote: Volvo L90H for Winter Operations", 4, 3, 189000.0, "Quote"),
    ("New Surface Drill Rig Inquiry", 3, 5, 340000.0, "Lead"),
    ("Liebherr Material Handler - Port Fleet Upgrade", 5, 6, 218000.0, "Won"),
    ("Hitachi ZX350LC + Hydraulic Breaker", 6, 7, 182000.0, "Negotiation"),
    ("Cat D6 Dozer for Quarry Haul Road", 3, 8, 240000.0, "Lost"),
]

# (machine_id, service_date, service_type, description, cost, status)
DEMO_SERVICE_LOGS = [
    (4, "2026-09-15", "Warranty Inspection", "Annual harvester head inspection, no faults found", 850.0, "Completed"),
    (2, "2026-10-20", "Hydraulic Repair", "Replaced boom cylinder seals and hydraulic hoses", 3200.0, "Completed"),
    (6, "2026-11-05", "Scheduled Maintenance", "500h service: engine oil, filters and greasing", 1450.0, "Completed"),
    (1, "2026-12-02", "Pre-Delivery Inspection", "Pre-sale check of tracks and undercarriage", 600.0, "Scheduled"),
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
            "INSERT INTO machines (model_name, serial_number, operating_hours, price, status, customer_id) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            DEMO_MACHINES,
        )
        c.executemany(
            "INSERT INTO deals (title, customer_id, machine_id, value, stage) "
            "VALUES (?, ?, ?, ?, ?)",
            DEMO_DEALS,
        )
        c.executemany(
            "INSERT INTO service_logs (machine_id, service_date, service_type, description, cost, status) "
            "VALUES (?, ?, ?, ?, ?, ?)",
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
            operating_hours, price, status, service_count).
        deals: the customer's deals (id, title, machine, value, stage).
        service_logs: service logs on the customer's machines (id, machine, serial_number,
            service_date, service_type, description, cost, status).
        won_deal_value: sum of 'Won' deal values (EUR).
        completed_service_value: sum of 'Completed' service-log costs (EUR).
        total_customer_value: won_deal_value + completed_service_value (EUR).
        next_best_offers: list of {"machine", "serial_number", "reason"} suggestions:
            machines over HIGH_HOURS_THRESHOLD hours or without any service logs.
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
            "s.service_type, s.description, s.cost, s.status "
            "FROM service_logs s JOIN machines m ON m.id = s.machine_id "
            "WHERE m.customer_id = ? ORDER BY s.service_date DESC",
            (customer_id,),
        ).fetchall()]
    finally:
        conn.close()

    won_deal_value = sum(d["value"] or 0 for d in deals if d["stage"] == "Won")
    completed_service_value = sum(s["cost"] or 0 for s in service_logs if s["status"] == "Completed")

    next_best_offers = []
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

    return {
        "customer": dict(customer),
        "machines": machines,
        "deals": deals,
        "service_logs": service_logs,
        "won_deal_value": float(won_deal_value),
        "completed_service_value": float(completed_service_value),
        "total_customer_value": float(won_deal_value + completed_service_value),
        "next_best_offers": next_best_offers,
    }


if __name__ == "__main__":
    init_db()
    print("Database initialized successfully!")
