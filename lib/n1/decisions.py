"""Decision Questions for away-team investigations."""

from __future__ import annotations

import uuid

from .metrics import append_event
from .store import append_jsonl, read_jsonl
from .tasks import load_task, task_event
from .util import N1Error, actor, now_iso


def _path(config, task_id):
    return config.task_dir(task_id) / "decisions.jsonl"


def add_decision(config, task_id: str, question: str, depth: int = 0) -> dict:
    task = load_task(config, task_id)
    question = str(question).strip()
    if not question:
        raise N1Error("a Decision Question is required")
    if depth < 0:
        raise N1Error("investigation depth must be zero or greater")
    record = {
        "kind": "question",
        "id": uuid.uuid4().hex[:8],
        "task": task_id,
        "question": question,
        "depth": depth,
        "status": "open",
        "at": now_iso(),
        "actor": actor(),
    }
    append_jsonl(_path(config, task_id), record, dedupe_field=None)
    task_event(
        config, task_id, "decision", {"id": record["id"], "question": question, "depth": depth}
    )
    append_event(
        config,
        "decision",
        task_id=task_id,
        project=task["project"],
        data={"decision_id": record["id"], "question": question, "depth": depth},
    )
    return record


def list_decisions(config, task_id: str) -> list[dict]:
    load_task(config, task_id)
    questions: dict[str, dict] = {}
    for record in read_jsonl(_path(config, task_id)):
        if record.get("kind") == "question":
            questions[record["id"]] = {**record, "answers": []}
        elif record.get("kind") == "answer" and record.get("question_id") in questions:
            questions[record["question_id"]]["answers"].append(
                {"answer": record.get("answer"), "at": record.get("at")}
            )
            questions[record["question_id"]]["status"] = "answered"
    return list(questions.values())


def answer_decision(config, task_id: str, decision_id: str, answer: str) -> dict:
    task = load_task(config, task_id)
    answer = str(answer).strip()
    if not answer:
        raise N1Error("an answer is required")
    questions = {item["id"]: item for item in list_decisions(config, task_id)}
    if decision_id not in questions:
        raise N1Error(f"unknown Decision Question: {decision_id}")
    record = {
        "kind": "answer",
        "question_id": decision_id,
        "task": task_id,
        "answer": answer,
        "at": now_iso(),
        "actor": actor(),
    }
    append_jsonl(_path(config, task_id), record, dedupe_field=None)
    task_event(
        config, task_id, "decision_answer", {"id": decision_id, "answer": answer}
    )
    append_event(
        config,
        "decision_answer",
        task_id=task_id,
        project=task["project"],
        data={"decision_id": decision_id, "answer": answer},
    )
    return record
