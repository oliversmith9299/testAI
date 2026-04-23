import json
import os
import re
import sys
from pathlib import Path
from typing import Any, Dict, List

import streamlit as st
from dotenv import load_dotenv


BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
QUESTIONNAIRE_PATH = DATA_DIR / "questionnaireOutput.json"
PROFILE_OUTPUT_PATH = DATA_DIR / "profileAnalysis.json"
PROBLEMS_OUTPUT_PATH = DATA_DIR / "problems.json"
IDEA_OUTPUT_PATH = DATA_DIR / "idea_output.json"

if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from agents.PipelineRunner import (  # noqa: E402
    _build_context,
    chat_with_idea_agent,
    run_problem_discovery,
    run_profile_analysis,
)


load_dotenv(BASE_DIR / ".env")


def load_json_file(path: Path) -> Dict[str, Any]:
    if not path.exists():
        return {}
    with path.open("r", encoding="utf-8") as file:
        return json.load(file)


def save_json_file(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as file:
        json.dump(data, file, indent=2, ensure_ascii=False)


def save_idea_output(user_id: str) -> None:
    save_json_file(
        IDEA_OUTPUT_PATH,
        {
            "user_id": user_id,
            "current_idea": st.session_state.get("idea", ""),
            "context": st.session_state.get("context", ""),
            "chat_history": st.session_state.get("idea_chat_history", []),
        },
    )


def parse_skills(raw_skills: str) -> List[str]:
    return [skill.strip() for skill in raw_skills.split(",") if skill.strip()]


def validate_questionnaire(questionnaire: Dict[str, Any]) -> List[str]:
    errors = []
    if not isinstance(questionnaire, dict):
        return ["Questionnaire must be a JSON object."]
    if "user_profile" not in questionnaire:
        errors.append("Missing `user_profile`.")
    if "career_profile" not in questionnaire:
        errors.append("Missing `career_profile`.")
    return errors


IDEA_FIELDS = [
    "Problem it solves",
    "Target customer",
    "How it works",
    "Launch stack",
    "Business model",
    "Why you can do it",
    "First 7-day test",
    "Startup cost",
    "Risk level",
]


def normalize_idea_text(text: str) -> str:
    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    normalized = re.sub(r"[━─]{5,}", "\n", normalized)

    for field in ["IDEA", *IDEA_FIELDS]:
        normalized = re.sub(
            rf"\s*({re.escape(field)}\s*:)",
            rf"\n\1",
            normalized,
            flags=re.IGNORECASE,
        )

    return "\n".join(line.strip() for line in normalized.splitlines() if line.strip())


def parse_idea_response(text: str) -> tuple[str, Dict[str, str], str]:
    normalized = normalize_idea_text(text)
    lines = normalized.splitlines()
    title = ""
    field_values: Dict[str, str] = {}
    notes: List[str] = []
    current_field = ""

    field_pattern = re.compile(
        rf"^({'|'.join(re.escape(field) for field in IDEA_FIELDS)})\s*:\s*(.*)$",
        re.IGNORECASE,
    )

    for line in lines:
        idea_match = re.match(r"^(?:💡\s*)?IDEA\s*:\s*(.*)$", line, flags=re.IGNORECASE)
        if idea_match:
            title = idea_match.group(1).strip()
            current_field = ""
            continue

        field_match = field_pattern.match(line)
        if field_match:
            canonical_field = next(
                field for field in IDEA_FIELDS if field.lower() == field_match.group(1).lower()
            )
            field_values[canonical_field] = field_match.group(2).strip()
            current_field = canonical_field
            continue

        if current_field:
            field_values[current_field] = f"{field_values[current_field]} {line}".strip()
        else:
            notes.append(line)

    return title, field_values, "\n".join(notes).strip()


def render_assistant_response(text: str) -> None:
    if "IDEA" not in text.upper():
        st.markdown(text)
        return

    title, field_values, notes = parse_idea_response(text)
    if not title and not field_values:
        st.markdown(f"```text\n{normalize_idea_text(text)}\n```")
        return

    st.markdown(
        """
        <style>
        .idea-card {
            border: 1px solid rgba(255, 255, 255, 0.16);
            border-radius: 8px;
            padding: 18px 20px;
            background: rgba(255, 255, 255, 0.035);
            margin: 6px 0 12px;
        }
        .idea-title {
            font-size: 1.2rem;
            font-weight: 700;
            margin-bottom: 14px;
        }
        .idea-row {
            display: grid;
            grid-template-columns: minmax(150px, 210px) minmax(0, 1fr);
            gap: 14px;
            padding: 9px 0;
            border-top: 1px solid rgba(255, 255, 255, 0.09);
        }
        .idea-label {
            font-weight: 700;
            color: #ffb454;
        }
        .idea-value {
            line-height: 1.55;
        }
        @media (max-width: 700px) {
            .idea-row {
                grid-template-columns: 1fr;
                gap: 4px;
            }
        }
        </style>
        """,
        unsafe_allow_html=True,
    )

    safe_title = title or "Startup Idea"
    html_rows = []
    for field in IDEA_FIELDS:
        value = field_values.get(field)
        if value:
            html_rows.append(
                "<div class='idea-row'>"
                f"<div class='idea-label'>{field}</div>"
                f"<div class='idea-value'>{value}</div>"
                "</div>"
            )

    st.markdown(
        "<div class='idea-card'>"
        f"<div class='idea-title'>💡 IDEA: {safe_title}</div>"
        + "".join(html_rows)
        + "</div>",
        unsafe_allow_html=True,
    )

    if notes:
        st.info(notes)


def run_streamlit_pipeline(user_id: str, questionnaire: Dict[str, Any], skills: List[str], save_outputs: bool) -> None:
    progress = st.progress(0)
    status = st.empty()

    status.info("Step 1 of 3: running Profile Analysis...")
    profile = run_profile_analysis(questionnaire, skills)
    st.session_state["profile"] = profile
    if save_outputs:
        save_json_file(PROFILE_OUTPUT_PATH, profile)
    progress.progress(33)

    status.info("Step 2 of 3: running Problem Discovery...")
    problems = run_problem_discovery(profile, questionnaire)
    st.session_state["problems"] = problems
    if save_outputs:
        save_json_file(PROBLEMS_OUTPUT_PATH, problems)
    progress.progress(66)

    status.info("Step 3 of 3: preparing Idea Chat...")
    context = _build_context(profile, problems, questionnaire, skills)
    st.session_state["context"] = context
    st.session_state["idea_user_id"] = user_id
    st.session_state["save_outputs"] = save_outputs
    st.session_state["idea_chat_ready"] = True
    st.session_state["idea_chat_history"] = []

    opening_prompt = (
        "Generate the ONE best startup idea for this founder. "
        "Use the exact structured format and respect the founder constraints."
    )
    opening_reply = chat_with_idea_agent(user_id, opening_prompt, context)
    st.session_state["idea"] = opening_reply
    st.session_state["idea_chat_history"].append(
        {"role": "assistant", "content": opening_reply}
    )

    if save_outputs:
        save_idea_output(user_id)

    progress.progress(100)
    status.success("Pipeline complete. Idea Chat is ready.")


def render_outputs() -> None:
    profile = st.session_state.get("profile")
    problems = st.session_state.get("problems")
    idea = st.session_state.get("idea")
    context = st.session_state.get("context")

    if not any([profile, problems, idea]):
        return

    st.divider()
    st.header("Pipeline Outputs")

    tab_profile, tab_problems, tab_idea, tab_context = st.tabs(
        ["Profile Analysis", "Problem Discovery", "Idea Chat", "Agent Context"]
    )

    with tab_profile:
        if profile:
            st.json(profile)
        else:
            st.info("Profile Analysis has not run yet.")

    with tab_problems:
        if problems:
            st.json(problems)
        else:
            st.info("Problem Discovery has not run yet.")

    with tab_idea:
        render_idea_chat()

    with tab_context:
        if context:
            st.text(context)
        else:
            st.info("Context has not been built yet.")


def render_idea_chat() -> None:
    if not st.session_state.get("idea_chat_ready"):
        st.info("Run the first two agents to prepare the Idea Chat.")
        return

    user_id = st.session_state.get("idea_user_id", "streamlit-test-user")
    context = st.session_state.get("context", "")
    history = st.session_state.setdefault("idea_chat_history", [])

    for message in history:
        with st.chat_message(message["role"]):
            if message["role"] == "assistant":
                render_assistant_response(message["content"])
            else:
                st.markdown(message["content"])

    prompt = st.chat_input("Chat with the Idea Agent")
    if not prompt:
        return

    history.append({"role": "user", "content": prompt})
    with st.chat_message("user"):
        st.markdown(prompt)

    with st.chat_message("assistant"):
        with st.spinner("Idea Agent is thinking..."):
            reply = chat_with_idea_agent(user_id, prompt, context)
            render_assistant_response(reply)

    history.append({"role": "assistant", "content": reply})
    if "IDEA:" in reply:
        st.session_state["idea"] = reply

    if st.session_state.get("save_outputs", True):
        save_idea_output(user_id)


def main() -> None:
    st.set_page_config(page_title="Bizify AI Orchestrator", layout="wide")
    st.title("Bizify AI Orchestrator")
    st.caption("Run Profile Analysis, Problem Discovery, and Idea Generation from one Streamlit screen.")

    with st.sidebar:
        st.header("Input")
        user_id = st.text_input("User ID", value="streamlit-test-user")
        raw_skills = st.text_input("Skills", value="Python, APIs")
        save_outputs = st.checkbox("Save outputs to data folder", value=True)

        st.subheader("Environment")
        st.write("GROQ key:", "set" if os.getenv("GROQ_API_KEY") else "missing")
        st.write("SERPER key:", "set" if os.getenv("SERPER_API_KEY") else "missing")

    default_questionnaire = load_json_file(QUESTIONNAIRE_PATH)
    uploaded_file = st.file_uploader("Upload questionnaire JSON", type=["json"])

    if uploaded_file is not None:
        questionnaire_text = uploaded_file.read().decode("utf-8")
    else:
        questionnaire_text = json.dumps(default_questionnaire, indent=2, ensure_ascii=False)

    questionnaire_text = st.text_area(
        "Questionnaire JSON",
        value=questionnaire_text,
        height=360,
    )

    col_run, col_clear = st.columns([1, 4])
    with col_run:
        run_clicked = st.button("Run 3 Agents", type="primary")
    with col_clear:
        if st.button("Clear Results"):
            for key in (
                "profile",
                "problems",
                "idea",
                "context",
                "idea_user_id",
                "save_outputs",
                "idea_chat_ready",
                "idea_chat_history",
            ):
                st.session_state.pop(key, None)
            st.rerun()

    if run_clicked:
        try:
            questionnaire = json.loads(questionnaire_text)
        except json.JSONDecodeError as exc:
            st.error(f"Invalid questionnaire JSON: {exc}")
            return

        errors = validate_questionnaire(questionnaire)
        if errors:
            for error in errors:
                st.error(error)
            return

        skills = parse_skills(raw_skills)
        with st.spinner("Running the pipeline. This can take a minute or two..."):
            try:
                run_streamlit_pipeline(user_id, questionnaire, skills, save_outputs)
            except Exception as exc:
                st.exception(exc)

    render_outputs()


if __name__ == "__main__":
    main()
