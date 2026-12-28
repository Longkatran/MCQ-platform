"""Split each chapter/domain into smaller, concrete topics with Claude, so weak spots show up precisely.

Two steps per chapter:
1. propose: Claude reads every question in the chapter and proposes 6–15 non-overlapping topics;
2. assign: each question gets exactly one topic, constrained by a JSON-schema enum to the proposed list.
"""
from __future__ import annotations

import json
from collections import defaultdict

DEFAULT_MODEL = "claude-opus-5-5"
BATCH = 40  # câu hỏi mỗi lần gán chủ đề

PROPOSE_SCHEMA = {
    "type": "object",
    "properties": {
        "topics": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"name": {"type": "string"}, "description": {"type": "string"}},
                "required": ["name", "description"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["topics"],
    "additionalProperties": False,
}


class TopicError(RuntimeError):
    pass


def _call(client, model: str, prompt: str, schema: dict, effort: str) -> dict:
    message = client.beta.messages.create(
        model=model,
        max_tokens=16000,
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",
        output_config={"effort": effort, "format": {"type": "json_schema", "schema": schema}},
        messages=[{"role": "user", "content": prompt}],
    )
    if message.stop_reason in ("refusal", "max_tokens"):
        raise TopicError(f"Claude stopped early ({message.stop_reason}).")
    return json.loads("".join(b.text for b in message.content if b.type == "text"))


def propose(client, chapter: str, questions: list[dict], model: str = DEFAULT_MODEL) -> list[dict]:
    stems = "\n".join(f"- {q['stem']}" for q in questions)
    prompt = f"""These are all the exam practice questions in one chapter of a study book.

<chapter>{chapter}</chapter>
<questions>
{stems}
</questions>

Propose the topics that split this chapter into smaller, concrete areas a learner can study and track separately.
- 6 to 15 topics, depending on how varied the questions are; every question must fit one topic well.
- Topics must not overlap. Each name is 2–5 words, specific (e.g. "Risk appetite & tolerance", "Control ownership"),
  never generic ("General", "Other", "Miscellaneous") and never just the chapter name.
- Use the book's language and terminology.
- description: one sentence saying what belongs in the topic."""
    topics = _call(client, model, prompt, PROPOSE_SCHEMA, "medium")["topics"]
    names, out = set(), []
    for t in topics:
        name = t["name"].strip()
        if name and name.lower() not in names:
            names.add(name.lower())
            out.append({"name": name, "description": t["description"].strip()})
    if len(out) < 2:
        raise TopicError(f"Claude proposed too few topics for {chapter}.")
    return out


def assign(client, chapter: str, taxonomy: list[dict], questions: list[dict], model: str = DEFAULT_MODEL) -> dict[int, str]:
    names = [t["name"] for t in taxonomy]
    schema = {
        "type": "object",
        "properties": {
            "assignments": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {"id": {"type": "integer"}, "topic": {"type": "string", "enum": names}},
                    "required": ["id", "topic"],
                    "additionalProperties": False,
                },
            }
        },
        "required": ["assignments"],
        "additionalProperties": False,
    }
    topic_list = "\n".join(f"- {t['name']}: {t['description']}" for t in taxonomy)
    qs = "\n\n".join(
        f"<q id=\"{q['id']}\">{q['stem']}\n" + "\n".join(f"{o['label']}. {o['text']}" for o in q["options"])
        + f"\nCorrect: {', '.join(q['answer'])}</q>"
        for q in questions
    )
    prompt = f"""Assign each question to exactly one topic of this chapter: the topic of the idea the question tests
(look at the correct answer, not just surface words).

<chapter>{chapter}</chapter>
<topics>
{topic_list}
</topics>

{qs}

Return one assignment for every question id above."""
    out = _call(client, model, prompt, schema, "low")
    ids = {q["id"] for q in questions}
    return {a["id"]: a["topic"] for a in out["assignments"] if a["id"] in ids and a["topic"] in names}


def organise(client, questions: list[dict], model: str = DEFAULT_MODEL, on_progress=None):
    """Propose topics per chapter and assign every question. Yields (chapter, {question_id: topic}) per chapter."""
    by_ch: dict[str, list[dict]] = defaultdict(list)
    for q in questions:
        by_ch[q["chapter"]].append(q)
    steps = sum(1 + -(-len(v) // BATCH) for v in by_ch.values())
    done = 0
    for chapter, qs in by_ch.items():
        taxonomy = propose(client, chapter, qs, model)
        done += 1
        if on_progress:
            on_progress(done, steps, f"{chapter}: {len(taxonomy)} topics")
        mapping: dict[int, str] = {}
        for i in range(0, len(qs), BATCH):
            batch = qs[i : i + BATCH]
            got = assign(client, chapter, taxonomy, batch, model)
            missing = [q for q in batch if q["id"] not in got]
            if missing:  # thử lại một lần cho câu bị sót
                got.update(assign(client, chapter, taxonomy, missing, model))
            mapping.update(got)
            done += 1
            if on_progress:
                on_progress(done, steps, f"{chapter}: assigning {min(i + BATCH, len(qs))}/{len(qs)}")
        yield chapter, mapping


def estimate_cost(n_questions: int) -> float:
    # khoảng 250 token vào + 30 token ra mỗi câu (cả 2 bước), giá Opus 5.5 $4 / $20 mỗi triệu token
    return round(n_questions * (250 * 4 + 30 * 20) / 1e6 + 0.05, 2)
