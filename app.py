"""
app.py
------
Interactive Streamlit dashboard for the IT General Controls & Data
Assurance Analytics project.

Two modes, chosen at the top right of the page:
  - Sample data (demo): reads the pre-computed results shipped in outputs/
    (fast, and matches the numbers in the README / resume bullets).
  - Upload your own data: runs the full pipeline live, in-memory, against
    CSVs you provide -- nothing is written back to disk, so it never
    touches the sample data.

Run locally:
    pip install -r requirements.txt
    streamlit run app.py
"""

import html
import json
import sys
from pathlib import Path

import pandas as pd
import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))
import dashboard_charts as viz  # noqa: E402
import data_quality        # noqa: E402
import sod_analysis        # noqa: E402
import anomaly_detection   # noqa: E402

ROOT = Path(__file__).resolve().parent
OUTPUTS_DIR = ROOT / "outputs"
PROCESSED_DIR = ROOT / "data" / "processed"
TEMPLATES_DIR = ROOT / "templates"

st.set_page_config(page_title="Operational Risk & Controls Monitoring Dashboard",
                    page_icon="🛡️", layout="wide",
                    initial_sidebar_state="collapsed")

APPROVAL_LIMIT = anomaly_detection.APPROVAL_THRESHOLD

REQUIRED_COLUMNS = {
    "users": ["user_id", "first_name", "last_name", "department", "email", "status", "termination_date"],
    "access": ["user_id", "role_id", "role_name", "system", "granted_date", "granted_by", "access_end_date"],
    "txns": ["transaction_id", "txn_date", "preparer_id", "approver_id", "account", "amount"],
}


# ---------------------------------------------------------------- sample data
def read_text_csv(path):
    return pd.read_csv(path, dtype=str).fillna("")


@st.cache_data
def load_sample():
    if not (OUTPUTS_DIR / "summary.json").exists():
        return None
    with open(OUTPUTS_DIR / "summary.json") as f:
        summary = json.load(f)
    users = read_text_csv(PROCESSED_DIR / "users_clean.csv")
    access = read_text_csv(PROCESSED_DIR / "user_access_clean.csv")
    txns = read_text_csv(PROCESSED_DIR / "gl_transactions_clean.csv")
    txns["amount"] = txns["amount"].astype(float)
    txns["txn_date"] = pd.to_datetime(txns["txn_date"])
    anomalous = pd.read_csv(OUTPUTS_DIR / "findings_anomalous_transactions.csv", parse_dates=["txn_date"])
    return dict(
        summary=summary, users=users, txns=txns, anomalous=anomalous,
        remaining=data_quality.run_quality_checks(users, access),
        matrix=read_text_csv(PROCESSED_DIR / "sod_conflict_matrix.csv"),
        sod=read_text_csv(OUTPUTS_DIR / "findings_sod_conflicts.csv"),
        orphaned=read_text_csv(OUTPUTS_DIR / "findings_terminated_user_access.csv"),
        benford=pd.read_csv(OUTPUTS_DIR / "benford_first_digit_distribution.csv"),
        missing_approval=read_text_csv(OUTPUTS_DIR / "findings_missing_approval.csv"),
        near_threshold=read_text_csv(OUTPUTS_DIR / "findings_threshold_avoidance.csv"),
        is_sample=True)


# ---------------------------------------------------------------- upload mode
def validate_columns(df, required, label):
    missing = [c for c in required if c not in df.columns]
    if missing:
        st.error(f"**{label}** is missing required column(s): {', '.join(missing)}. "
                 f"Download the template above to see the expected format.")
        return False
    return True


def run_on_uploaded(users_file, access_file, txns_file, roles_file, sod_file):
    users = pd.read_csv(users_file, dtype=str).fillna("")
    access = pd.read_csv(access_file, dtype=str).fillna("")
    txns = pd.read_csv(txns_file, dtype=str).fillna("")

    ok = True
    ok &= validate_columns(users, REQUIRED_COLUMNS["users"], "Users file")
    ok &= validate_columns(access, REQUIRED_COLUMNS["access"], "Access file")
    ok &= validate_columns(txns, REQUIRED_COLUMNS["txns"], "Transactions file")
    if not ok:
        return None

    txns["amount"] = pd.to_numeric(txns["amount"], errors="coerce")
    if txns["amount"].isna().any():
        st.warning(f"{txns['amount'].isna().sum()} transaction row(s) had a non-numeric amount "
                   f"and were dropped.")
        txns = txns.dropna(subset=["amount"])
    txns["txn_date"] = pd.to_datetime(txns["txn_date"], errors="coerce")
    txns = txns.dropna(subset=["txn_date"])

    roles = (pd.read_csv(roles_file, dtype=str).fillna("") if roles_file is not None
             else read_text_csv(PROCESSED_DIR / "roles.csv"))
    sod = (pd.read_csv(sod_file, dtype=str).fillna("") if sod_file is not None
           else read_text_csv(PROCESSED_DIR / "sod_conflict_matrix.csv"))

    with st.spinner("Running data quality checks, SoD testing, and anomaly detection..."):
        score_before = data_quality.quality_score(users, access)
        raw_checks = data_quality.run_quality_checks(users, access)
        users_clean, access_clean = data_quality.clean_data(users, access, roles)
        score_after = data_quality.quality_score(users_clean, access_clean)

        dq_summary = {
            "records_scanned": len(users) + len(access) + len(txns),
            "data_quality_score_before": score_before,
            "data_quality_score_after": score_after,
            "duplicate_access_rows_removed": len(access) - len(access_clean),
            **raw_checks,
        }

        sod_conflicts, orphaned, by_dept, acc_summary = sod_analysis.analyze(users_clean, access_clean, sod)

        # scale the anomaly-detection contamination to the size of the
        # uploaded dataset instead of the fixed 0.02 tuned for 6,000 rows
        contamination = min(0.05, max(0.01, 8 / max(len(txns), 1)))
        txn_result = anomaly_detection.analyze(txns, seeded_key_df=None, contamination=contamination)

    summary = {"data_quality": dq_summary, "access_review": acc_summary,
               "transaction_testing": txn_result["summary"]}

    return dict(
        summary=summary, users=users_clean, txns=txns, anomalous=txn_result["flagged"],
        remaining=data_quality.run_quality_checks(users_clean, access_clean),
        matrix=sod, sod=sod_conflicts, orphaned=orphaned, benford=txn_result["benford_df"],
        missing_approval=txn_result["missing_approval"], near_threshold=txn_result["near_threshold"],
        is_sample=False)


# ------------------------------------------------------------- page helpers
def section(title, text=""):
    st.markdown(f'<div class="sec"><h2>{title}</h2><p>{text}</p></div>', unsafe_allow_html=True)


def figure(title, text, fig, key):
    """White panel holding a takeaway title, one line of context and a chart."""
    with st.container(key=f"panel_{key}", height="stretch"):
        st.markdown(f'<div class="fig"><h3>{title}</h3><p>{text}</p></div>', unsafe_allow_html=True)
        st.plotly_chart(fig, theme=None, config=viz.CONFIG, key=f"chart_{key}")


def people(n, one, many):
    return f"{n:,} {one if n == 1 else many}"


ICON_BAD = ('<svg width="15" height="15" viewBox="0 0 16 16" aria-hidden="true"><path d="M3 3l10 10M13 3L3 13" '
            'stroke="currentColor" stroke-width="2.4" stroke-linecap="round"/></svg>')
ICON_LOOK = ('<svg width="15" height="15" viewBox="0 0 16 16" aria-hidden="true"><circle cx="6.8" cy="6.8" r="4.6" '
             'stroke="currentColor" stroke-width="2.2" fill="none"/><path d="M10.4 10.4L14 14" '
             'stroke="currentColor" stroke-width="2.4" stroke-linecap="round"/></svg>')
ICON_OK = ('<svg width="15" height="15" viewBox="0 0 16 16" aria-hidden="true"><path d="M2.5 8.5l3.6 3.6L13.5 4" '
           'stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round" fill="none"/></svg>')


def tests_table(rows):
    """rows: (name, detail, population, exceptions, is_rule). A broken rule is an exception;
    a pattern or model flag only tells you where to look."""
    out = []
    for name, detail, population, exceptions, is_rule in rows:
        pct = 100 * exceptions / population if population else 0
        width = max(pct, 1.5) if exceptions else 0
        if not exceptions:
            result = f'<span class="ok">{ICON_OK}No exceptions</span>'
        elif is_rule:
            result = f'<span class="bad">{ICON_BAD}Exceptions noted</span>'
        else:
            result = f'<span class="look">{ICON_LOOK}Needs review</span>'
        fill = "" if is_rule else " class=\"soft\""
        out.append(
            f'<tr><td class="name">{name}<small>{detail}</small></td>'
            f'<td class="num" data-l="Tested">{population:,}</td>'
            f'<td class="num" data-l="Found">{exceptions:,}</td>'
            f'<td class="num" data-l="Rate">{pct:.1f}%</td>'
            f'<td class="bar"><span class="track"><b{fill} style="width:{width:.1f}%"></b></span></td>'
            f'<td class="res">{result}</td></tr>')
    st.markdown(
        '<table class="tests"><thead><tr><th>Control test</th><th class="num">Tested</th>'
        '<th class="num">Found</th><th class="num">Rate</th><th>Share of population</th><th>Result</th>'
        '</tr></thead><tbody>' + "".join(out) + "</tbody></table>", unsafe_allow_html=True)


# ---------------------------------------------------------- header and source
st.markdown(f"<style>{(ROOT / 'static' / 'style.css').read_text()}</style>", unsafe_allow_html=True)

left, right = st.columns([3, 2], vertical_alignment="center")
left.markdown('<p class="brand">Operational Risk &amp; Controls Monitoring Dashboard</p>', unsafe_allow_html=True)
with right.container(horizontal=True, horizontal_alignment="right"):
    mode = st.segmented_control("Data source", ["Sample data", "Upload your own"], default="Sample data",
                                required=True, label_visibility="collapsed")

if mode == "Sample data":
    data = load_sample()
    if data is None:
        st.error("The sample results are missing. Run `python src/run_pipeline.py`, then reload this page.")
        st.stop()
else:
    data = None
    section("Run the tests on your own data",
            "Add three CSV files. They are processed in memory and never saved.")
    c1, c2, c3 = st.columns(3)
    users_file = c1.file_uploader("Users", type="csv", key="users")
    access_file = c2.file_uploader("Access grants", type="csv", key="access")
    txns_file = c3.file_uploader("GL transactions", type="csv", key="txns")

    c1, c2 = st.columns(2)
    with c1.expander("Use your own roles and conflict rules (optional)"):
        st.caption("Leave these empty to use the sample role list and conflict matrix.")
        roles_file = st.file_uploader("Roles", type="csv", key="roles")
        sod_file = st.file_uploader("Conflict matrix", type="csv", key="sod")
    with c2.expander("Download CSV templates"):
        for fname in ["users_template.csv", "user_access_template.csv", "gl_transactions_template.csv",
                      "roles_template.csv", "sod_conflict_matrix_template.csv"]:
            fpath = TEMPLATES_DIR / fname
            if fpath.exists():
                st.download_button(fname, data=fpath.read_bytes(), file_name=fname, key=f"dl_{fname}")

    if users_file and access_file and txns_file:
        data = run_on_uploaded(users_file, access_file, txns_file, roles_file, sod_file)
    if data is None:
        st.stop()

s = data["summary"]
dq, acc, txn = s["data_quality"], s["access_review"], s["transaction_testing"]
has_validation = "model_recall" in txn
n_sod, n_left = acc["users_with_sod_conflicts"], acc["terminated_users_with_active_access"]
txns, users = data["txns"], data["users"]
as_of = txns["txn_date"].max()

# ---------------------------------------------------------------------- hero
with st.container(key="hero"):
    left, right = st.columns([6, 8], gap="large", vertical_alignment="center")
    field, sampled = viz.population_field(users, set(data["sod"]["user_id"]), set(data["orphaned"]["user_id"]))
    dot = "Each dot is a person, sampled from the full list." if sampled else "Each dot is one person."
    left.markdown(
        f'<h1 class="hero-title">{people(n_sod, "active user holds", "active users hold")} conflicting roles. '
        f'{people(n_left, "leaver", "leavers")} can still get in.</h1>'
        f'<p class="hero-text">Access review of {len(users):,} people in the company\'s ERP system. {dot}</p>'
        f'<div class="hero-key"><i></i>Red marks an exception</div>', unsafe_allow_html=True)
    right.markdown(field, unsafe_allow_html=True)

# ------------------------------------------------------------- test summary
section("Every control test and its result",
        f"{dq['records_scanned']:,} records checked across users, access grants and general ledger transactions.")
over_limit = int((txns["amount"] >= APPROVAL_LIMIT).sum())
tests_table([
    ("Conflicting roles", "Active users holding two roles that should be split", acc["active_users_reviewed"], n_sod, True),
    ("Access removed on exit", "Leavers whose access was never closed", acc["terminated_users_reviewed"], n_left, True),
    ("Second approval", "Transactions of $5,000 or more with no approver", over_limit, txn["missing_required_approval"], True),
    ("Self-approval", "Same person prepared and approved", txn["transactions_reviewed"],
     txn["self_approved_transactions"], True),
    ("Just under the limit", "Amounts from $4,500 to $4,999.99", txn["transactions_reviewed"],
     txn["near_threshold_transactions"], False),
    ("Unusual transactions", "Flagged by the Isolation Forest model", txn["transactions_reviewed"],
     txn["transactions_flagged_anomalous"], False),
])

st.markdown('<div style="height:1.6rem"></div>', unsafe_allow_html=True)
tab_txn, tab_access, tab_dq = st.tabs(["Transactions", "Access", "Data quality"])

# -------------------------------------------------------------------- access
with tab_access:
    sod, orphaned = data["sod"], data["orphaned"].copy()
    if n_sod:
        section("Who holds roles that should be kept apart",
                "One person with both roles can push through a payment or journal entry with no second pair of eyes.")
        departments = sorted(sod["department"].dropna().unique())
        picked = st.multiselect("Filter by department", departments, placeholder="All departments", width=420)
        shown = sod[sod["department"].isin(picked)] if picked else sod
        active = users[users["status"] == "Active"].groupby("department")["user_id"].nunique()
        dept = shown.groupby("department")["user_id"].nunique().rename("flagged").reset_index()
        dept["active"] = dept["department"].map(active).fillna(0)
        c1, c2 = st.columns([7, 5], gap="medium")
        with c1:
            pair = shown.groupby(["role_a", "role_b"])["user_id"].nunique().sort_values(ascending=False)
            (a, b), n = pair.index[0], int(pair.iloc[0])
            clear_winner = len(pair) == 1 or n > pair.iloc[1]
            figure(f"Most common conflict: {html.escape(a)} with {html.escape(b)}" if clear_winner
                   else "Which roles overlap",
                   (f"Held by {people(n, 'person', 'people')}. " if clear_winner else "") + "Blank cells are role pairs with no rule against them.",
                   viz.role_conflict_matrix(shown, data["matrix"]), "matrix")
        with c2:
            figure("Conflicts by department", "Hover for the share of active users.",
                   viz.conflicts_by_department(dept), "dept")
        with st.expander(f"See all {len(shown)} conflicts"):
            st.dataframe(shown, hide_index=True, width="stretch", column_config={
                "user_id": "User", "role_a": "First role", "role_b": "Conflicting role", "department": "Department"})
    else:
        st.success("No active user holds two conflicting roles.")

    if n_left:
        section("Who left but still has access",
                f"{n_left} of {acc['terminated_users_reviewed']} leavers "
                f"({acc['pct_terminated_users_with_orphaned_access']}%) have at least one role that was never closed.")
        for col in ["termination_date", "granted_date"]:
            orphaned[col] = pd.to_datetime(orphaned[col], errors="coerce")
        orphaned["name"] = orphaned["first_name"] + " " + orphaned["last_name"]
        orphaned["days"] = (as_of - orphaned["termination_date"]).dt.days
        timeline = (orphaned.dropna(subset=["days"]).sort_values("days", ascending=False)
                    .drop_duplicates("user_id").head(30))
        late = int((orphaned["granted_date"] > orphaned["termination_date"]).sum())
        if len(timeline):
            worst = int(timeline["days"].max())
            note = f"Counted to {as_of:%B} {as_of.day}, {as_of.year}, the last transaction on file."
            if late:
                note += (f" {people(late, 'role was', 'roles were')} granted after the person had already left.")
            figure(f"The longest gap is {worst:,} days", note, viz.days_open(timeline), "leavers")
        with st.expander(f"See all {len(orphaned)} open roles"):
            st.dataframe(
                orphaned[["user_id", "name", "department", "role_name", "termination_date", "granted_date", "days"]],
                hide_index=True, width="stretch", column_config={
                    "user_id": "User", "name": "Name", "department": "Department", "role_name": "Open role",
                    "termination_date": st.column_config.DateColumn("Left", format="MMM D, YYYY"),
                    "granted_date": st.column_config.DateColumn("Role granted", format="MMM D, YYYY"),
                    "days": st.column_config.NumberColumn("Days since leaving", format="localized")})
    else:
        st.success("Every leaver's access was closed.")

# -------------------------------------------------------------- transactions
with tab_txn:
    section("Where transactions look wrong",
            f"{txn['transactions_reviewed']:,} general ledger transactions, tested by rule, by pattern and by model.")
    figure(f"The model flagged {people(txn['transactions_flagged_anomalous'], 'transaction', 'transactions')}",
           "It looks at amount, weekend posting, missing approver and round numbers. Hover over a red dot to see what stood out.",
           viz.transaction_map(txns, data["anomalous"]), "map")
    c1, c2 = st.columns(2, gap="medium")
    with c1:
        figure(f"{people(txn['near_threshold_transactions'], 'transaction sits', 'transactions sit')} "
               "just under the approval limit",
               "A pile-up right below $5,000 can mean people are avoiding a second approval.",
               viz.threshold_cliff(txns), "cliff")
    with c2:
        figure("First digits compared with Benford's Law",
               f"{txn['benford_conformity']} (mean deviation {txn['benford_mad']}). "
               "This test sees the whole ledger, so it can pass while single transactions are still wrong.",
               viz.benford(data["benford"]), "benford")
    if has_validation:
        caught = txn["true_positives"]
        figure(f"The model caught {caught} of {txn['seeded_anomalies']} planted anomalies",
               f"Recall {txn['model_recall']}%, precision {txn['model_precision']}%. Anomalies were planted in the "
               "sample data so the model could be scored. It is a way to choose what to review, not proof of a problem.",
               viz.model_check(caught, txn["seeded_anomalies"] - caught, txn["flagged_by_model"] - caught), "model")
    else:
        st.info("Your data has no known answers to score the model against. Treat its flags as a list to review by hand.")

    money = st.column_config.NumberColumn("Amount", format="dollar")
    day = st.column_config.DateColumn("Date", format="MMM D, YYYY")
    names = {"transaction_id": "Transaction", "txn_date": day, "preparer_id": "Prepared by", "account": "Account",
             "amount": money, "is_weekend": st.column_config.CheckboxColumn("Weekend"),
             "has_approver": st.column_config.CheckboxColumn("Has approver"),
             "is_round_amount": st.column_config.CheckboxColumn("Round amount")}
    for label, df in [("model flags", data["anomalous"]), ("transactions with no second approval", data["missing_approval"]),
                      ("transactions just under the limit", data["near_threshold"])]:
        if len(df):
            with st.expander(f"See all {len(df)} {label}"):
                view = df[[c for c in names if c in df.columns]].copy()
                view["txn_date"] = pd.to_datetime(view["txn_date"])
                view["amount"] = view["amount"].astype(float)
                for c in ["is_weekend", "has_approver", "is_round_amount"]:
                    if c in view:
                        view[c] = view[c].astype(bool)
                st.dataframe(view, hide_index=True, width="stretch", column_config=names)

# -------------------------------------------------------------- data quality
with tab_dq:
    section("Can the data be trusted?", "Checked before any control test, because bad records make bad findings.")
    left_over = data["remaining"]
    blanks = int((users["department"] == "Unknown").sum())
    issues = pd.DataFrame([
        ("Blank department", dq["missing_department"], blanks),
        ("Invalid email", dq["invalid_email"], left_over["invalid_email"]),
        ("Duplicate access grant", dq["duplicate_access_groups"], left_over["duplicate_access_groups"]),
        ("No record of who granted access", dq["missing_granted_by"], left_over["missing_granted_by"]),
    ], columns=["issue", "found", "open"])
    issues["open"] = issues[["open", "found"]].min(axis=1)
    issues["fixed"] = issues["found"] - issues["open"]
    c1, c2 = st.columns([4, 7], gap="medium")
    with c1, st.container(key="panel_score", height="stretch"):
        st.markdown(
            '<div class="fig"><h3>Data quality score</h3><p>Average of four checks, out of 100.</p></div>'
            f'<div class="score"><div class="from">{dq["data_quality_score_before"]}<small>Raw export</small></div>'
            f'<div class="to">{dq["data_quality_score_after"]}<small>After cleaning</small></div></div>'
            '<div class="fig"><p>Cleaning removes duplicates and labels blank departments "Unknown". '
            'The score counts those labels as filled in, but someone still has to find the real department.</p></div>',
            unsafe_allow_html=True)
    with c2:
        figure(f"{int(issues['open'].sum())} of {int(issues['found'].sum())} issues still need a person to fix them",
               "Cleaning can drop a duplicate row. It cannot guess a missing name or email.",
               viz.quality_issues(issues), "issues")

note = ("All data here is synthetic and was generated for this project. No real company, person or transaction appears."
        if data["is_sample"] else "Results come from the files you uploaded. Nothing was saved.")
st.markdown(f'<p class="foot">{note}</p>', unsafe_allow_html=True)
