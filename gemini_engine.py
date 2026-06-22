"""
gemini_engine.py
-----------------
This is the brain of the app. It:
  1. Builds a structured prompt asking Gemini to act as a software architect.
  2. Calls the Gemini API (Google's official `google-genai` SDK).
  3. Parses the JSON response into a Python dict the UI can render.

The model is asked to return ONE JSON object containing:
  - a high-level architecture diagram (Mermaid flowchart)
  - a sequence diagram for the most important user flow (Mermaid)
  - a recommended tech stack, by layer, with short rationale
  - a list of design conflicts / ambiguities found in the requirements
  - assumptions the model had to make + clarifying questions for stakeholders

NOTE: This project uses the *current* official SDK, `google-genai`
(`pip install google-genai`, `from google import genai`). The older
`google-generativeai` package is deprecated by Google - don't use it.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any

from google import genai
from google.genai import types

# Models available on the free/standard Gemini API tier as of mid-2026.
# Flash models are fast + cheap and are a great default for a class project.
AVAILABLE_MODELS = [
    "gemini-2.5-flash",
    "gemini-2.5-flash-lite",
    "gemini-2.5-pro",
    "gemini-3.5-flash",
    "gemini-3.1-pro",
]
DEFAULT_MODEL = "gemini-2.5-flash"


class GeminiCallError(Exception):
    """Wraps any failure talking to the Gemini API in a user-friendly message."""


@dataclass
class ArchitectureResult:
    raw_json: dict[str, Any]
    raw_text: str  # the unparsed model output, kept for debugging / "view raw"


SYSTEM_INSTRUCTION = """\
You are a senior software architect reviewing a requirements document
before a project kicks off. You are precise, you think about tradeoffs,
and you are not afraid to flag contradictions or gaps in the requirements
instead of silently guessing.

You always respond with a SINGLE valid JSON object and nothing else -
no markdown fences, no commentary before or after the JSON.

Mermaid syntax rules you must follow strictly, because the diagrams will
be rendered automatically and broken syntax breaks the demo:
- Use `graph TD` for the architecture diagram.
- Use `sequenceDiagram` for the sequence diagram.
- Node IDs must be short alphanumeric tokens (e.g. A, B, svc1, db1).
- ALWAYS wrap node labels in square brackets with double quotes inside,
  e.g. A["API Gateway"] -- never bare parentheses or special characters
  in a label without quotes.
- Do not use semicolons, HTML tags, or markdown formatting inside labels.
- Keep each diagram readable: prefer 8-16 nodes for the architecture
  diagram and 4-10 participants/messages for the sequence diagram.
"""


def _build_prompt(requirements_text: str) -> str:
    return f"""\
Analyze the following software/system requirements document and produce
a JSON object with EXACTLY this shape (no extra top-level keys):

{{
  "summary": "2-4 sentence plain-English summary of what the system does",
  "assumptions": ["assumption the architecture relies on", "..."],
  "clarifying_questions": ["question to ask the stakeholder before building this", "..."],
  "architecture": {{
    "style": "short name of the architectural style, e.g. 'Microservices', 'Modular monolith', 'Event-driven'",
    "style_rationale": "1-3 sentences on why this style fits these requirements",
    "mermaid": "a valid Mermaid 'graph TD' flowchart string showing components, services, data stores, and external systems, with arrows showing data/control flow",
    "components": [
      {{"name": "component or service name", "responsibility": "what it does in one sentence"}}
    ]
  }},
  "key_flow_sequence": {{
    "title": "name of the single most important user/system flow, e.g. 'User checkout flow'",
    "mermaid": "a valid Mermaid 'sequenceDiagram' string for that flow"
  }},
  "tech_stack": {{
    "frontend": [{{"option": "technology name", "why": "short reason"}}],
    "backend": [{{"option": "technology name", "why": "short reason"}}],
    "database": [{{"option": "technology name", "why": "short reason"}}],
    "caching": [{{"option": "technology name", "why": "short reason"}}],
    "authentication": [{{"option": "technology name", "why": "short reason"}}],
    "infra_devops": [{{"option": "technology name", "why": "short reason"}}],
    "third_party_services": [{{"option": "technology name", "why": "short reason"}}]
  }},
  "design_conflicts": [
    {{
      "conflict": "short title of the conflict or ambiguity",
      "requirements_involved": ["quote or paraphrase of requirement A", "quote or paraphrase of requirement B"],
      "explanation": "why these requirements are in tension or ambiguous",
      "recommendation": "a concrete way to resolve or de-risk this",
      "severity": "High" | "Medium" | "Low"
    }}
  ]
}}

Rules:
- If a category in tech_stack has no clear need from the requirements
  (e.g. no caching is implied), return an empty list for it - don't invent
  a need that isn't there.
- design_conflicts should surface REAL tensions: contradictory requirements,
  unrealistic non-functional requirements (e.g. "real-time" + "offline-first"
  with no sync strategy), missing security/compliance requirements implied by
  the domain (e.g. handling payment or health data with no mention of
  encryption/compliance), or vague acceptance criteria. If you genuinely find
  none, return an empty list rather than inventing filler.
- Keep "why" fields in tech_stack to one short sentence each.
- Output ONLY the JSON object.

REQUIREMENTS DOCUMENT:
\"\"\"
{requirements_text}
\"\"\"
"""


def _strip_code_fences(text: str) -> str:
    """Models sometimes wrap JSON in ```json ... ``` even when told not to."""
    fenced = re.search(r"```(?:json)?\s*(.*?)\s*```", text, re.DOTALL)
    return fenced.group(1) if fenced else text


def _extract_json_object(text: str) -> dict[str, Any]:
    """
    Best-effort JSON extraction: try a direct parse first, then fall back
    to grabbing the outermost {...} span in case the model added stray
    text around the object.
    """
    cleaned = _strip_code_fences(text).strip()

    try:
        return json.loads(cleaned)
    except json.JSONDecodeError:
        pass

    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start != -1 and end != -1 and end > start:
        candidate = cleaned[start : end + 1]
        try:
            return json.loads(candidate)
        except json.JSONDecodeError as exc:
            raise GeminiCallError(
                "Gemini's response wasn't valid JSON, even after cleanup. "
                "Try again, or switch to a stronger model (e.g. gemini-2.5-pro)."
            ) from exc

    raise GeminiCallError("Gemini's response didn't contain a JSON object at all.")


def generate_architecture(
    api_key: str,
    requirements_text: str,
    model: str = DEFAULT_MODEL,
    temperature: float = 0.4,
) -> ArchitectureResult:
    """
    Call the Gemini API once with the requirements doc and return the
    parsed architecture/tech-stack/conflicts result.
    """
    if not api_key or not api_key.strip():
        raise GeminiCallError("Missing Gemini API key.")
    if not requirements_text or not requirements_text.strip():
        raise GeminiCallError("Requirements text is empty - nothing to analyze.")

    client = genai.Client(api_key=api_key)
    prompt = _build_prompt(requirements_text)

    config = types.GenerateContentConfig(
        system_instruction=SYSTEM_INSTRUCTION,
        temperature=temperature,
        response_mime_type="application/json",
    )

    try:
        response = client.models.generate_content(
            model=model,
            contents=prompt,
            config=config,
        )
    except Exception as exc:  # noqa: BLE001 - surface any SDK/network error clearly
        raise GeminiCallError(f"Gemini API call failed: {exc}") from exc

    raw_text = getattr(response, "text", None) or ""
    if not raw_text.strip():
        raise GeminiCallError(
            "Gemini returned an empty response. This can happen if the "
            "request was blocked by safety filters or hit a quota limit."
        )

    parsed = _extract_json_object(raw_text)
    return ArchitectureResult(raw_json=parsed, raw_text=raw_text)
