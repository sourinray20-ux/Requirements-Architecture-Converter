"""
app.py
------
Requirements-to-Architecture Converter
A Streamlit app that takes a software requirements document and uses
Google's Gemini API to generate:
  - a system architecture diagram (Mermaid)
  - a sequence diagram for the key user flow (Mermaid)
  - a recommended tech stack, by layer
  - a list of potential design conflicts / ambiguities in the requirements

Run locally with:
    pip install -r requirements.txt
    streamlit run app.py
"""

from __future__ import annotations

import os

try:
    from dotenv import load_dotenv

    load_dotenv()  # picks up GEMINI_API_KEY from a local .env file, if present
except ImportError:
    pass

import streamlit as st
import streamlit.components.v1 as components

from file_utils import UnsupportedFileType, extract_text, truncate_for_model
from gemini_engine import AVAILABLE_MODELS, DEFAULT_MODEL, GeminiCallError, generate_architecture
from report_builder import build_markdown_report

# --------------------------------------------------------------------------
# Page setup
# --------------------------------------------------------------------------
st.set_page_config(
    page_title="Requirements → Architecture Converter",
    page_icon="🧭",
    layout="wide",
)

SEVERITY_COLORS = {"High": "#e03131", "Medium": "#f08c00", "Low": "#2f9e44"}


def render_mermaid(code: str, height: int = 480) -> None:
    """Render a Mermaid diagram string inline using mermaid.js via CDN."""
    if not code or not code.strip():
        st.info("No diagram was returned for this section.")
        return

    html = f"""
    <div style="background:white;border:1px solid #e9ecef;border-radius:8px;padding:12px;">
      <pre class="mermaid">{code}</pre>
    </div>
    <script src="https://cdnjs.cloudflare.com/ajax/libs/mermaid/10.9.1/mermaid.min.js"></script>
    <script>
      mermaid.initialize({{ startOnLoad: true, theme: "default", securityLevel: "loose" }});
      mermaid.contentLoaded();
    </script>
    """
    components.html(html, height=height, scrolling=True)


def render_tech_table(rows: list[dict], empty_msg: str = "Not needed for this system.") -> None:
    if not rows:
        st.caption(empty_msg)
        return
    for row in rows:
        st.markdown(f"**{row.get('option', '—')}** &nbsp;·&nbsp; {row.get('why', '')}")


def render_conflict_card(conflict: dict) -> None:
    severity = conflict.get("severity", "Medium")
    color = SEVERITY_COLORS.get(severity, "#868e96")
    reqs = conflict.get("requirements_involved", []) or []
    reqs_html = "".join(f"<li>{r}</li>" for r in reqs) or "<li><em>not specified</em></li>"

    st.markdown(
        f"""
        <div style="border-left:4px solid {color};padding:10px 16px;margin-bottom:14px;
                    background:#f8f9fa;border-radius:4px;">
          <div style="display:flex;justify-content:space-between;align-items:baseline;">
            <strong style="font-size:1.05rem;">⚠️ {conflict.get('conflict', 'Unnamed conflict')}</strong>
            <span style="color:{color};font-weight:600;font-size:0.85rem;">{severity} severity</span>
          </div>
          <div style="margin-top:6px;font-size:0.9rem;color:#495057;">
            <strong>Requirements involved:</strong>
            <ul style="margin:4px 0 8px 18px;">{reqs_html}</ul>
            <strong>Why it matters:</strong> {conflict.get('explanation', '')}
          </div>
          <div style="margin-top:6px;font-size:0.9rem;">
            <strong>💡 Recommendation:</strong> {conflict.get('recommendation', '')}
          </div>
        </div>
        """,
        unsafe_allow_html=True,
    )


# --------------------------------------------------------------------------
# Sidebar — configuration
# --------------------------------------------------------------------------
with st.sidebar:
    st.title("🧭 Configuration")

    default_key = os.environ.get("GEMINI_API_KEY", "")
    api_key = st.text_input(
        "Gemini API key",
        value=default_key,
        type="password",
        help="Get a free key at https://aistudio.google.com/apikey. "
        "It's only used for this session and is never stored.",
    )

    model = st.selectbox("Gemini model", AVAILABLE_MODELS, index=AVAILABLE_MODELS.index(DEFAULT_MODEL))
    temperature = st.slider(
        "Creativity (temperature)", min_value=0.0, max_value=1.0, value=0.4, step=0.1,
        help="Lower = more consistent/predictable architecture suggestions. Higher = more exploratory.",
    )

    st.divider()
    st.caption(
        "**Project:** Requirements-to-Architecture Converter\n\n"
        "Built for a college AI-tools project. Paste or upload a requirements "
        "document, then click Analyze."
    )

# --------------------------------------------------------------------------
# Main area — input
# --------------------------------------------------------------------------
st.title("Requirements → Architecture Converter")
st.write(
    "Paste a software/system requirements document (or upload one) and Gemini "
    "will propose an architecture diagram, a key-flow sequence diagram, a tech "
    "stack, and flag design conflicts hiding in the requirements."
)

if "result_data" not in st.session_state:
    st.session_state.result_data = None
if "result_text" not in st.session_state:
    st.session_state.result_text = ""

input_tab, sample_tab = st.tabs(["📝 Your requirements", "📄 Try a sample"])

requirements_text = ""
PASTE_KEY = "reqs_textarea"

with open(os.path.join(os.path.dirname(__file__), "sample_data", "sample_requirements.txt")) as f:
    sample_text = f.read()

# Handle the "Use this sample" button BEFORE the textarea widget below is
# created, so that when it's clicked we can seed the textarea's own session
# state and have it show up immediately - without permanently hijacking the
# textarea on every later rerun (which would block the user from typing
# their own text afterwards).
with sample_tab:
    st.caption("No requirements doc handy? Load this sample field-service-app spec to test the app.")
    st.text_area("Sample requirements (read-only preview)", value=sample_text, height=260, disabled=True)
    if st.button("Use this sample"):
        st.session_state[PASTE_KEY] = sample_text
        st.rerun()

with input_tab:
    project_title = st.text_input("Project name (optional, used in the report title)", value="")

    uploaded_file = st.file_uploader(
        "Upload a requirements document",
        type=["txt", "md", "pdf", "docx"],
        help="Supported formats: .txt, .md, .pdf, .docx",
    )

    pasted_text = st.text_area(
        "...or paste the requirements text here",
        height=260,
        key=PASTE_KEY,
        placeholder=(
            "e.g. The system shall allow users to register and log in. "
            "Orders must be processed in real time. The system must also work "
            "fully offline for field agents and sync later. All payment data "
            "must be stored... etc."
        ),
    )

    if uploaded_file is not None:
        try:
            file_text = extract_text(uploaded_file.name, uploaded_file.getvalue())
            st.success(f"Loaded {len(file_text):,} characters from **{uploaded_file.name}**")
            with st.expander("Preview extracted text"):
                st.text(file_text[:3000] + ("..." if len(file_text) > 3000 else ""))
            requirements_text = file_text
        except UnsupportedFileType as exc:
            st.error(str(exc))
        except Exception as exc:  # noqa: BLE001
            st.error(f"Couldn't read that file: {exc}")
    elif pasted_text.strip():
        requirements_text = pasted_text

analyze_clicked = st.button("🚀 Analyze & Generate Architecture", type="primary", use_container_width=True)

# --------------------------------------------------------------------------
# Run the analysis
# --------------------------------------------------------------------------
if analyze_clicked:
    if not api_key.strip():
        st.error("Please enter your Gemini API key in the sidebar first.")
    elif not requirements_text.strip():
        st.error("Please paste, upload, or load a sample requirements document first.")
    else:
        text_for_model, was_truncated = truncate_for_model(requirements_text)
        if was_truncated:
            st.warning("The document was long, so it was truncated before sending to the model.")

        with st.spinner(f"Asking {model} to design the architecture..."):
            try:
                result = generate_architecture(
                    api_key=api_key,
                    requirements_text=text_for_model,
                    model=model,
                    temperature=temperature,
                )
                result.raw_json["_model_used"] = model
                st.session_state.result_data = result.raw_json
                st.session_state.result_text = result.raw_text
                st.session_state["_project_title"] = project_title or "Untitled System"
            except GeminiCallError as exc:
                st.error(f"❌ {exc}")
            except Exception as exc:  # noqa: BLE001
                st.error(f"❌ Unexpected error: {exc}")

# --------------------------------------------------------------------------
# Render results
# --------------------------------------------------------------------------
data = st.session_state.result_data

if data:
    st.divider()
    st.header("Results")

    summary = data.get("summary", "")
    if summary:
        st.info(summary)

    tab_arch, tab_flow, tab_stack, tab_conflicts, tab_notes, tab_raw = st.tabs(
        [
            "🏗️ Architecture",
            "🔁 Key Flow",
            "🧰 Tech Stack",
            "⚠️ Design Conflicts",
            "📌 Assumptions & Questions",
            "🔍 Raw JSON",
        ]
    )

    with tab_arch:
        arch = data.get("architecture", {}) or {}
        if arch.get("style"):
            st.subheader(f"Style: {arch['style']}")
            st.write(arch.get("style_rationale", ""))
        render_mermaid(arch.get("mermaid", ""))
        components_list = arch.get("components", []) or []
        if components_list:
            st.subheader("Components")
            for c in components_list:
                st.markdown(f"- **{c.get('name', '')}** — {c.get('responsibility', '')}")
        with st.expander("View raw Mermaid code"):
            st.code(arch.get("mermaid", ""), language="text")

    with tab_flow:
        flow = data.get("key_flow_sequence", {}) or {}
        if flow.get("title"):
            st.subheader(flow["title"])
        render_mermaid(flow.get("mermaid", ""), height=420)
        with st.expander("View raw Mermaid code"):
            st.code(flow.get("mermaid", ""), language="text")

    with tab_stack:
        stack = data.get("tech_stack", {}) or {}
        layer_labels = {
            "frontend": "Frontend",
            "backend": "Backend",
            "database": "Database",
            "caching": "Caching",
            "authentication": "Authentication",
            "infra_devops": "Infrastructure / DevOps",
            "third_party_services": "Third-Party Services",
        }
        cols = st.columns(2)
        for i, (key, label) in enumerate(layer_labels.items()):
            with cols[i % 2]:
                st.markdown(f"#### {label}")
                render_tech_table(stack.get(key, []))
                st.markdown("")

    with tab_conflicts:
        conflicts = data.get("design_conflicts", []) or []
        if not conflicts:
            st.success("No major design conflicts were flagged for this requirements document.")
        else:
            st.caption(f"{len(conflicts)} potential issue(s) found — review before development starts.")
            for c in conflicts:
                render_conflict_card(c)

    with tab_notes:
        st.subheader("Assumptions the model made")
        assumptions = data.get("assumptions", []) or []
        if assumptions:
            for a in assumptions:
                st.markdown(f"- {a}")
        else:
            st.caption("None listed.")

        st.subheader("Clarifying questions to ask stakeholders")
        questions = data.get("clarifying_questions", []) or []
        if questions:
            for q in questions:
                st.markdown(f"- {q}")
        else:
            st.caption("None listed.")

    with tab_raw:
        st.json(data)
        st.download_button(
            "Download raw JSON",
            data=st.session_state.result_text,
            file_name="architecture_result.json",
            mime="application/json",
        )

    st.divider()
    report_md = build_markdown_report(data, project_title=st.session_state.get("_project_title", "Untitled System"))
    st.download_button(
        "📥 Download full report (Markdown)",
        data=report_md,
        file_name="requirements_to_architecture_report.md",
        mime="text/markdown",
        type="primary",
    )
else:
    st.caption("Results will appear here after you click **Analyze & Generate Architecture**.")
