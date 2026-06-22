# Requirements → Architecture Converter

A Streamlit app for a college "build with generative AI" assignment. You paste
or upload a software/system requirements document, and **Google Gemini**
analyzes it to produce:

- A **system architecture diagram** (Mermaid flowchart) + the reasoning for that style
- A **sequence diagram** for the single most important user/system flow
- A **recommended tech stack**, broken down by layer (frontend, backend,
  database, caching, auth, infra/DevOps, third-party services) with a reason
  for each pick
- A list of **potential design conflicts** — contradictory requirements,
  unrealistic non-functional requirements, missing security/compliance
  needs, etc. — each with severity and a suggested fix
- The **assumptions** the model had to make, and **clarifying questions**
  you'd want to ask the stakeholder before building this for real

## How it works

```
requirements doc (.txt/.md/.pdf/.docx or pasted text)
        │
        ▼
file_utils.py  → extracts plain text
        │
        ▼
gemini_engine.py → builds a structured prompt, calls Gemini, parses JSON
        │
        ▼
app.py  → renders diagrams (mermaid.js), tech stack, conflict cards
        │
        ▼
report_builder.py → exports everything as one Markdown report
```

## Setup

1. **Get a free Gemini API key:** https://aistudio.google.com/apikey

2. **Install dependencies** (Python 3.10+):
   ```bash
   python -m venv venv
   source venv/bin/activate        # Windows: venv\Scripts\activate
   pip install -r requirements.txt
   ```

3. **Provide your API key** — either way works:
   - Paste it into the "Gemini API key" box in the app's sidebar each time, **or**
   - Copy `.env.example` to `.env` and fill in `GEMINI_API_KEY=...` so it's
     pre-filled automatically.

4. **Run the app:**
   ```bash
   streamlit run app.py
   ```
   It opens at `http://localhost:8501`.

## Using the app

1. Open the **"Your requirements"** tab and either upload a file
   (`.txt`, `.md`, `.pdf`, `.docx`) or paste the text directly. No file handy?
   Use the **"Try a sample"** tab — it loads a sample field-service-app spec
   that has a few intentional contradictions baked in, so you can see the
   conflict-detection feature in action right away.
2. Pick a model and temperature in the sidebar (`gemini-2.5-flash` is a
   fast, cheap default; switch to `gemini-2.5-pro` for deeper reasoning on
   gnarlier requirements docs).
3. Click **"Analyze & Generate Architecture"**.
4. Explore the tabs: Architecture, Key Flow, Tech Stack, Design Conflicts,
   Assumptions & Questions, and Raw JSON.
5. Click **"Download full report (Markdown)"** to get everything as one
   file you can attach to your submission, or **"Download raw JSON"** if
   you want the structured data for further processing.

## Project structure

```
app.py                 Streamlit UI — wiring everything together
gemini_engine.py        Prompt construction + Gemini API call + JSON parsing
file_utils.py            Extracting text from .txt/.md/.pdf/.docx uploads
report_builder.py        Markdown report generation for download
sample_data/
  sample_requirements.txt   Demo requirements doc with built-in conflicts
.streamlit/config.toml      Basic theme
requirements.txt            Python dependencies
.env.example                 Template for storing your API key locally
```

## Notes for your write-up

- Uses Google's current official SDK, **`google-genai`** (`from google import
  genai`) — not the older, now-deprecated `google-generativeai` package.
- The model is instructed to return **one JSON object** (via
  `response_mime_type="application/json"`) so the app can reliably parse
  diagrams/tech stack/conflicts into separate UI sections instead of just
  dumping raw text.
- Mermaid diagrams are rendered client-side with `mermaid.js` (loaded from a
  CDN) inside an embedded HTML component — no extra Python charting library
  needed.
- This is an LLM-assisted analysis tool, not a substitute for a human
  architecture review — the report explicitly says so, and you may want to
  mention that limitation in your submission too.

## Possible extensions (if you want to go further for extra credit)

- Cache results per-document so re-running doesn't re-call the API.
- Let the user pick "iterate on this architecture" to refine results in a
  follow-up turn instead of starting from scratch each time.
- Export the architecture diagram as a standalone `.svg`/`.png` in addition
  to Markdown.
- Add a second LLM pass that critiques the first pass's architecture
  ("LLM-as-reviewer") for an extra layer of conflict-checking.
