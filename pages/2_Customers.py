import pandas as pd
import streamlit as st

from database import (
    HIGH_HOURS_THRESHOLD,
    WARRANTY_WARNING_DAYS,
    add_customer,
    customer_name_exists,
    delete_customer,
    get_all_customers,
    get_customer_360,
    init_db,
    is_valid_email,
    update_customer,
)

st.set_page_config(page_title="Customers | B2B Machinery CRM", page_icon="🏢", layout="wide")
# Make sure tables and demo data exist even if this page is opened first
init_db()

st.header("🏢 B2B Customers & Contacts")


# ---------------------------------------------------------------------------
# Helper functions. All database reads/writes go through the tool functions in
# database.py (add_customer, update_customer, delete_customer, get_customer_360, ...)
# so the same logic can later be called by an AI agent without Streamlit.
# ---------------------------------------------------------------------------
CUSTOMER_COLUMNS = ["id", "company_name", "contact_person", "email", "phone", "industry", "marketing_consent"]


def load_customers() -> pd.DataFrame:
    """Return all customers as a DataFrame (wraps database.get_all_customers())."""
    return pd.DataFrame(get_all_customers(), columns=CUSTOMER_COLUMNS)


def consent_label(value) -> str:
    """Human-readable GDPR marketing-consent status."""
    return "✅ Opted in" if value else "🚫 Opted out"


def clean(value) -> str:
    """Trim whitespace; return an empty string for None."""
    return (value or "").strip()


def money(value) -> str:
    """Format a number as a euro amount."""
    return f"€{value:,.0f}"


# Show a success message that was stored before st.rerun()
if "customer_flash" in st.session_state:
    st.success(st.session_state.pop("customer_flash"))

customers = load_customers()

tab_list, tab_add, tab_edit, tab_history = st.tabs(
    ["📋 Customer List", "➕ Add Customer", "✏️ Edit Customer", "🧭 360° Customer View"]
)

# ---------------------------------------------------------------------------
# Tab 1: search & filter
# ---------------------------------------------------------------------------
with tab_list:
    col_search, col_industry = st.columns([2, 1])
    search = col_search.text_input(
        "🔍 Search", placeholder="Company, contact person, email or phone"
    ).strip().lower()
    industries = sorted(i for i in customers["industry"].dropna().unique() if i)
    selected_industry = col_industry.selectbox("Industry", ["All industries"] + industries)

    filtered = customers.copy()
    if selected_industry != "All industries":
        filtered = filtered[filtered["industry"] == selected_industry]
    if search:
        searchable = (
            filtered[["company_name", "contact_person", "email", "phone"]]
            .fillna("")
            .astype(str)
            .agg(" ".join, axis=1)
            .str.lower()
        )
        filtered = filtered[searchable.str.contains(search, regex=False)]

    st.caption(f"Showing {len(filtered)} of {len(customers)} customers")
    display = filtered.copy()
    display["marketing_consent"] = display["marketing_consent"].apply(consent_label)
    st.dataframe(
        display.rename(
            columns={
                "id": "ID",
                "company_name": "Company",
                "contact_person": "Contact Person",
                "email": "Email",
                "phone": "Phone",
                "industry": "Industry",
                "marketing_consent": "Marketing Consent",
            }
        ),
        width="stretch",
        hide_index=True,
    )

# ---------------------------------------------------------------------------
# Tab 2: add customer
# ---------------------------------------------------------------------------
with tab_add:
    # The form keeps its input when validation fails; after a successful add the
    # counter changes the widget keys, which gives an empty form.
    n = st.session_state.setdefault("add_form_counter", 0)
    with st.form(f"add_customer_form_{n}"):
        company = st.text_input("Company name *", key=f"add_company_{n}")
        contact = st.text_input("Contact person", key=f"add_contact_{n}")
        email = st.text_input("Email", key=f"add_email_{n}")
        phone = st.text_input("Phone", key=f"add_phone_{n}")
        industry = st.text_input("Industry", placeholder="e.g. Forestry, Mining & Quarrying", key=f"add_industry_{n}")
        consent = st.checkbox(
            "Marketing Consent (Opt-in)", value=False, key=f"add_consent_{n}",
            help="GDPR Art. 21: tick only if the customer has actively agreed to receive marketing.",
        )
        allow_duplicate = st.checkbox(
            "Save even if a customer with this company name already exists", key=f"add_dup_{n}"
        )
        submitted = st.form_submit_button("Add customer")

    if submitted:
        if not clean(company):
            st.error("Company name is required.")
        elif not is_valid_email(email):
            st.error(f"'{clean(email)}' is not a valid email address (expected e.g. name@company.com).")
        elif customer_name_exists(clean(company)) and not allow_duplicate:
            st.warning(
                f"⚠️ A customer named '{clean(company)}' already exists. Check the Customer List to avoid "
                "duplicates, or tick the 'Save even if…' box to add it anyway."
            )
        else:
            add_customer(clean(company), clean(contact), clean(email), clean(phone), clean(industry), consent)
            st.session_state["add_form_counter"] = n + 1
            st.session_state["customer_flash"] = f"Customer '{clean(company)}' was added."
            st.rerun()

# ---------------------------------------------------------------------------
# Tab 3: edit customer
# ---------------------------------------------------------------------------
with tab_edit:
    if customers.empty:
        st.info("No customers yet. Add one in the 'Add Customer' tab.")
    else:
        names = dict(zip(customers["id"], customers["company_name"]))
        edit_id = st.selectbox(
            "Select customer",
            options=list(names.keys()),
            format_func=lambda cid: names[cid],
            key="edit_customer_select",
        )
        row = customers[customers["id"] == edit_id].iloc[0]

        # The key includes the customer id so the fields reset when another customer is picked
        with st.form(f"edit_customer_form_{edit_id}"):
            e_company = st.text_input("Company name *", value=clean(row["company_name"]))
            e_contact = st.text_input("Contact person", value=clean(row["contact_person"]))
            e_email = st.text_input("Email", value=clean(row["email"]))
            e_phone = st.text_input("Phone", value=clean(row["phone"]))
            e_industry = st.text_input("Industry", value=clean(row["industry"]))
            e_consent = st.checkbox(
                "Marketing Consent (Opt-in)", value=bool(row["marketing_consent"]),
                help="GDPR Art. 21: untick as soon as the customer objects to marketing.",
            )
            saved = st.form_submit_button("Save changes")

        if saved:
            if not clean(e_company):
                st.error("Company name is required.")
            elif not is_valid_email(e_email):
                st.error(f"'{clean(e_email)}' is not a valid email address (expected e.g. name@company.com).")
            elif customer_name_exists(clean(e_company), exclude_id=int(edit_id)):
                st.warning(f"⚠️ Another customer is already named '{clean(e_company)}'. Choose a unique name.")
            else:
                update_customer(
                    int(edit_id), clean(e_company), clean(e_contact),
                    clean(e_email), clean(e_phone), clean(e_industry), e_consent,
                )
                st.session_state["customer_flash"] = f"Customer '{clean(e_company)}' was updated."
                st.rerun()

        # GDPR Art. 17: right to erasure, with explicit confirmation and linked-record protection
        with st.expander("🗑️ Delete Customer (GDPR Art. 17 – Right to Erasure)"):
            st.warning(
                f"This permanently deletes **{row['company_name']}** and cannot be undone. "
                "Customers with linked machines or deals cannot be deleted, because those records "
                "may need to be kept for accounting and warranty purposes."
            )
            confirm_name = st.text_input(
                "Type the company name to confirm", key=f"delete_confirm_{edit_id}"
            )
            if st.button("Delete customer permanently", type="primary", key=f"delete_btn_{edit_id}"):
                if clean(confirm_name) != clean(row["company_name"]):
                    st.error("The company name does not match. Nothing was deleted.")
                else:
                    result = delete_customer(int(edit_id))
                    if result["deleted"]:
                        # Forget the deleted customer in the dropdowns before reloading the page
                        st.session_state.pop("edit_customer_select", None)
                        st.session_state.pop("history_customer_select", None)
                        st.session_state["customer_flash"] = result["message"]
                        st.rerun()
                    else:
                        st.error(result["message"])

# ---------------------------------------------------------------------------
# Tab 4: 360° customer view (machines, deals, service history, value, Next Best Offer)
# ---------------------------------------------------------------------------
with tab_history:
    if customers.empty:
        st.info("No customers yet. Add one in the 'Add Customer' tab.")
    else:
        names = dict(zip(customers["id"], customers["company_name"]))
        hist_id = st.selectbox(
            "Select customer",
            options=list(names.keys()),
            format_func=lambda cid: names[cid],
            key="history_customer_select",
        )
        info = customers[customers["id"] == hist_id].iloc[0]
        st.markdown(
            f"**{info['company_name']}** · {clean(info['contact_person']) or '—'} · "
            f"{clean(info['email']) or '—'} · {clean(info['phone']) or '—'} · "
            f"{clean(info['industry']) or '—'} · {consent_label(info['marketing_consent'])}"
        )

        view = get_customer_360(int(hist_id))
        machines_df = pd.DataFrame(
            view["machines"],
            columns=["id", "model_name", "serial_number", "operating_hours", "price", "status",
                     "warranty_expiry", "service_count"],
        ).rename(columns={
            "model_name": "Model", "serial_number": "Serial Number",
            "operating_hours": "Operating Hours", "price": "Price", "status": "Status",
            "warranty_expiry": "Warranty Expiry",
        })[["Model", "Serial Number", "Operating Hours", "Price", "Status", "Warranty Expiry"]]
        deals_df = pd.DataFrame(
            view["deals"], columns=["id", "title", "machine", "value", "stage"]
        ).rename(columns={
            "title": "Title", "machine": "Machine", "value": "Value", "stage": "Stage",
        })[["Title", "Machine", "Value", "Stage"]]
        service_df = pd.DataFrame(
            view["service_logs"],
            columns=["id", "machine", "serial_number", "service_date", "service_type", "description", "cost",
                     "status", "downtime_hours", "csat_score"],
        ).rename(columns={
            "machine": "Machine", "serial_number": "Serial Number", "service_date": "Date",
            "service_type": "Type", "description": "Description", "cost": "Cost", "status": "Status",
            "downtime_hours": "Downtime (h)", "csat_score": "CSAT (1-5)",
        })[["Date", "Machine", "Serial Number", "Type", "Description", "Cost", "Status",
            "Downtime (h)", "CSAT (1-5)"]]

        m1, m2, m3 = st.columns(3)
        m1.metric("Machines", len(machines_df))
        m2.metric("Deals", len(deals_df))
        m3.metric("Won deal value", money(view["won_deal_value"]))

        v1, v2, v3, v4 = st.columns(4)
        v1.metric(
            "Customer Total Value", money(view["total_customer_value"]),
            help="Won deal value + completed service value (closed-loop CLV proxy)",
        )
        v2.metric("Completed service value", money(view["completed_service_value"]))
        v3.metric("Service records", len(service_df))
        v4.metric(
            "Avg CSAT", f"{view['avg_csat']:.1f} / 5" if view["avg_csat"] is not None else "—",
            help="Average customer satisfaction (1–5) of completed, rated services",
        )

        # Next Best Offer: recommendation only, a salesperson decides (GDPR Art. 22 human oversight)
        if view["next_best_offers"]:
            offers = "\n".join(
                f"- **{o['machine']}** ({o['serial_number'] or 'no serial'}): {o['reason']}"
                for o in view["next_best_offers"]
            )
            st.info(f"💡 **Next Best Offer**\n\n{offers}")
            if not info["marketing_consent"]:
                st.caption("🚫 This customer has opted out of marketing: discuss offers only in existing "
                           "sales/service contacts, do not send marketing campaigns.")
        elif not machines_df.empty:
            st.success(f"✅ No cross-sell triggers: all machines are serviced, under "
                       f"{HIGH_HOURS_THRESHOLD:,} operating hours and have more than "
                       f"{WARRANTY_WARNING_DAYS} days of warranty left.")

        st.subheader("Machines")
        if machines_df.empty:
            st.info("No machines linked to this customer.")
        else:
            machines_df["Price"] = machines_df["Price"].apply(lambda v: money(v) if pd.notna(v) else "—")
            machines_df["Warranty Expiry"] = machines_df["Warranty Expiry"].fillna("—")
            st.dataframe(machines_df, width="stretch", hide_index=True)

        st.subheader("Deals")
        if deals_df.empty:
            st.info("No deals for this customer.")
        else:
            deals_df["Value"] = deals_df["Value"].apply(lambda v: money(v) if pd.notna(v) else "—")
            deals_df["Machine"] = deals_df["Machine"].fillna("—")
            st.dataframe(deals_df, width="stretch", hide_index=True)

        st.subheader("Service History")
        if service_df.empty:
            st.info("No service records for this customer's machines.")
        else:
            service_df["Cost"] = service_df["Cost"].apply(lambda v: money(v) if pd.notna(v) else "—")
            # Format numeric KPI columns as text so empty values (Scheduled services) show as "—"
            service_df["Downtime (h)"] = service_df["Downtime (h)"].apply(lambda v: f"{v:g}" if pd.notna(v) else "—")
            service_df["CSAT (1-5)"] = service_df["CSAT (1-5)"].apply(lambda v: f"{int(v)}" if pd.notna(v) else "—")
            service_df = service_df.fillna("—")
            st.dataframe(service_df, width="stretch", hide_index=True)

# TODO for Role 1 (Arttu): add customer notes and CSV export of the filtered list.
