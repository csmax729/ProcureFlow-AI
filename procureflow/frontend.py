"""Streamlit procurement workbench and measured evaluation reports."""

import json
import os
import re
from pathlib import Path
from uuid import uuid4

import httpx
import streamlit as st


API_URL = os.getenv("PROCUREFLOW_API_URL", "http://127.0.0.1:8000").rstrip("/")
REPORT_DIR = Path(os.getenv("PROCUREFLOW_REPORT_DIR", str(Path(__file__).resolve().parents[1] / "reports")))
APPROVER_ROLE = "procurement-approver"
REQUESTER_ROLE = "procurement-requester"


def call_api(token: str, method: str, path: str, payload: dict | None = None) -> dict | None:
    try:
        response = httpx.request(
            method, f"{API_URL}{path}", json=payload, headers={"Authorization": f"Bearer {token}"},
            timeout=httpx.Timeout(210, connect=4), trust_env=False,
        )
        if response.is_success:
            return response.json()
        detail = response.json().get("detail", "The API could not complete this request.")
        st.error(detail if isinstance(detail, str) else f"Check the request fields (HTTP {response.status_code}).")
    except (httpx.RequestError, ValueError):
        st.error("The procurement API did not return a usable response.")
    return None


def display_request(view: dict, token: str, identity: dict) -> None:
    request_id = view["request_id"]
    st.subheader(request_id)
    st.write(view["status"].replace("_", " ").title())
    st.write(view["reason"])
    record = view.get("request")
    if record:
        total, approver, order = st.columns(3)
        total.metric("Total", f"₹{record['total_inr']:,}")
        approver.metric("Assigned approver", record["approver"] or "—")
        order.metric("Simulated order", record["order_id"] or "—")
        st.write(f"{record['quantity']} × {record['item']} · {record['supplier']} · {record['department']}")
        if view["status"] == "pending_approval" and (
            APPROVER_ROLE in identity["roles"] and "requests:approve" in identity["scopes"]
            and record["approver"] == identity["username"]
        ):
            with st.form(f"decision-{request_id}"):
                choice = st.radio("Decision", ("Approve", "Reject"), index=None, horizontal=True)
                confirmed = st.form_submit_button("Record decision")
            if confirmed and choice is not None:
                result = call_api(token, "POST", f"/v1/requests/{request_id}/decision", {"approved": choice == "Approve"})
                if result is not None:
                    st.session_state.reported_request = result
                    st.rerun()
        with st.expander("Audit trail"):
            st.dataframe(record["audit_events"], hide_index=True)
    if view.get("evidence"):
        with st.expander("Cited evidence"):
            st.text(view["explanation"])
            st.dataframe(view["evidence"], hide_index=True)


def procurement() -> None:
    token = st.text_input("OAuth access token", type="password", placeholder="Use the token from the sign-in command")
    if token != st.session_state.get("active_token", ""):
        st.session_state.active_token = token
        st.session_state.identity = None
        st.session_state.reported_request = None
        st.session_state.draft_submission = None
    if not token:
        st.info("Sign in with the OAuth device command in the README, then paste the access token.")
        return
    if not st.session_state.get("identity") or st.button("Verify sign-in"):
        st.session_state.identity = call_api(token, "GET", "/v1/identity")
    identity = st.session_state.get("identity")
    if identity is None:
        return
    st.caption(f"Signed in as {identity['username']}")
    if REQUESTER_ROLE in identity["roles"] and "requests:submit" in identity["scopes"]:
        with st.form("new-request"):
            message = st.text_area("Purchase request", max_chars=4000,
                                   placeholder="Purchase 20 laptops from Dell for Engineering at INR 75000 each.")
            submitted = st.form_submit_button("Submit request", type="primary")
        if submitted and message.strip():
            draft = st.session_state.get("draft_submission")
            if draft is None or draft["message"] != message:
                draft = {"request_id": uuid4().hex, "message": message}
                st.session_state.draft_submission = draft
            with st.spinner("Extracting details and checking evidence"):
                result = call_api(token, "POST", "/v1/requests", draft)
            if result is not None:
                st.session_state.reported_request = result
                st.session_state.draft_submission = None
            else:
                st.caption(f"Request ID for lookup or retry · {draft['request_id']}")
    with st.form("lookup-request"):
        request_id = st.text_input("Request ID", max_chars=64)
        looked_up = st.form_submit_button("Look up request")
    if looked_up and request_id.strip():
        clean_id = request_id.strip()
        if re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,63}", clean_id):
            st.session_state.reported_request = call_api(token, "GET", f"/v1/requests/{clean_id}")
        else:
            st.error("Enter a lowercase request ID using letters, numbers, hyphens, or underscores.")
    if st.session_state.get("reported_request") is not None:
        display_request(st.session_state.reported_request, token, identity)


def evaluation() -> None:
    candidates = sorted(REPORT_DIR.glob("*.json"))
    if not candidates:
        st.info("Run the evaluation commands in the README to generate measured results.")
        return
    filename = st.selectbox("Evaluation report", candidates, format_func=lambda path: path.stem)
    try:
        report = json.loads(filename.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        st.error("This report could not be read.")
        return
    version = report.get("dataset_version")
    split = report.get("split")
    if version and split:
        st.caption(f"Dataset {version} · {split}")
    if "configurations" in report:
        cutoff = report["top_k"]
        st.write(f"{report['case_count']} labeled queries · Recall@{cutoff} and mean reciprocal rank")
        configurations = [
            {
                **row["configuration"],
                f"Recall@{cutoff}": row["mean_recall"],
                "MRR": row["mrr"],
                "Median latency (ms)": row["median_latency_ms"],
            }
            for row in report["configurations"]
        ]
        st.dataframe(configurations, hide_index=True)
    else:
        metrics = report.get("metrics", {})
        quality = report.get("model_quality")
        if quality:
            st.caption(f"{quality.title()} model run · {report.get('provider', '')} · {report.get('model', '')}")
        rates = ("routing_accuracy", "tool_selection_accuracy", "citation_groundedness_rate")
        for column, key in zip(st.columns(3), rates, strict=True):
            rate = metrics.get(key)
            if rate is not None:
                column.metric(key.replace("_", " ").title(), f"{rate:.1%}")
        counts = {
            name.replace("_", " "): value for name, value in metrics.items()
            if isinstance(value, (int, float)) and name not in rates
        }
        if counts:
            st.dataframe([{"measure": name, "value": value} for name, value in counts.items()], hide_index=True)
        failures = metrics.get("failures_by_category")
        if failures:
            st.bar_chart(
                [{"category": name, "count": value} for name, value in failures.items()],
                x="category", y="count", horizontal=True,
            )
        if "results" in report:
            with st.expander("Case results"):
                st.json(report["results"])
        with st.expander("Run metadata"):
            st.json({key: value for key, value in report.items() if key not in {"metrics", "results"}})


def main() -> None:
    st.set_page_config(page_title="ProcureFlow AI", layout="wide")
    st.title("ProcureFlow AI")
    workbench, metrics = st.tabs(("Purchase requests", "Evaluation"))
    with workbench:
        procurement()
    with metrics:
        evaluation()


if __name__ == "__main__":
    main()
