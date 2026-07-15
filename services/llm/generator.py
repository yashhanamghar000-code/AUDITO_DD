import re
import json
from typing import List

from langchain_core.messages import HumanMessage, SystemMessage

from config import llm
from prompts.system_prompts import decomposition_prompt, GENERATION_SYSTEM_PROMPT, FOLLOWUP_DELIMITER


def decompose_query(query: str, chat_history: List[str]) -> List[str]:
    prompt = decomposition_prompt(query, chat_history)
    try:
        resp = llm.invoke([HumanMessage(content=prompt)])
        raw = resp.content.strip()
        raw = re.sub(r"^```(json)?|```$", "", raw, flags=re.MULTILINE).strip()
        queries = json.loads(raw)
        if isinstance(queries, list) and len(queries) > 0:
            return queries[:3]
    except Exception as e:
        print(f" Query optimization failed ({e}), falling back to raw query.")
    return [query]


def _split_answer_and_followups(raw_content: str):
    """
    Splits one LLM response into (answer_text, follow_up_questions). The
    model emits the delimiter + a JSON list at the end of the SAME call
    that produced the answer, avoiding a second llm.invoke() round-trip
    just to get 3 follow-up suggestions.
    """
    if FOLLOWUP_DELIMITER not in raw_content:
        return raw_content.strip(), []

    answer_part, _, followup_part = raw_content.partition(FOLLOWUP_DELIMITER)
    answer_part = answer_part.strip()

    followup_part = followup_part.strip()
    followup_part = re.sub(r"^```(json)?|```$", "", followup_part, flags=re.MULTILINE).strip()

    try:
        questions = json.loads(followup_part)
        if isinstance(questions, list):
            return answer_part, [str(q).strip() for q in questions if str(q).strip()][:3]
    except Exception as e:
        print(f" Follow-up question parsing failed ({e}), returning answer without follow-ups.")

    return answer_part, []


def generate_answer(query: str, context_blocks: List[str]):
    """Returns (answer_text, follow_up_questions)."""
    context_str = "\n\n".join(context_blocks)
    user_prompt = f"Context:\n{context_str}\n\nQuestion: {query}"
    response = llm.invoke([SystemMessage(content=GENERATION_SYSTEM_PROMPT), HumanMessage(content=user_prompt)])
    return _split_answer_and_followups(response.content)
