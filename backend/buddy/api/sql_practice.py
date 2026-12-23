"""Local addition — SQL practice: question bank, answer checking and playground.

    GET  /api/practice/sql/catalog                    topics with cheatsheets, datasets, questions (no solutions)
    GET  /api/practice/sql/questions/{id}/solution    the reference query, when the user asks for it
    POST /api/practice/sql/questions/{id}/run         run a draft on the question's sample data
    POST /api/practice/sql/questions/{id}/check       compare an answer on the sample and hidden data
    POST /api/practice/sql/playground/run             run any script in the user's playground database
    POST /api/practice/sql/playground/tables          its tables
    POST /api/practice/sql/playground/reset           back to the original dataset

The SQL only ever runs on in-memory practice databases (buddy/practice/sql_runner.py).
"""
from __future__ import annotations

from functools import lru_cache
from typing import Any

from fastapi import APIRouter, Body, Depends
from pydantic import BaseModel, Field

from buddy.api.auth import get_current_user
from buddy.api.common import respond_raw
from buddy.errors import BadRequestError, NotFoundError
from buddy.practice import sql_runner as runner
from buddy.practice.sql_cheatsheets import EXAMPLES, SHEETS
from buddy.practice.sql_datasets import DATASETS, HIDDEN_SEEDS, setup_script, tables
from buddy.practice.sql_questions import BY_ID, QUESTIONS, TOPICS, Question

router = APIRouter(prefix="/api/practice/sql", tags=["SqlPractice"])

SAMPLE_ROWS = 5
EMPTY_DATASET = "empty"


class SqlBody(BaseModel):
    sql: str = Field(max_length=runner.MAX_SQL_CHARS)


class WorkspaceBody(BaseModel):
    dataset: str
    workspaceId: str = Field(min_length=1, max_length=64)


class PlaygroundBody(WorkspaceBody):
    sql: str = Field(max_length=runner.MAX_SQL_CHARS)


@lru_cache(maxsize=None)
def _expected(question_id: str, seed: int) -> tuple[list[str], list[tuple[Any, ...]]]:
    q = BY_ID[question_id]
    return runner.query_rows(setup_script(q.dataset, seed), q.solution)


def _question(question_id: str) -> Question:
    if question_id not in BY_ID:
        raise NotFoundError("Question not found")
    return BY_ID[question_id]


@lru_cache(maxsize=1)
def _catalog() -> dict[str, Any]:
    datasets = []
    for d in DATASETS.values():
        con = runner.open_database(setup_script(d.id))
        try:
            described = runner.describe_tables(con)
        finally:
            con.close()
        for t in described:
            t["sample"] = tables(d.id)[t["name"]][:SAMPLE_ROWS]
        datasets.append({"id": d.id, "label": d.label, "blurb": d.blurb, "tables": described})
    questions = []
    for q in QUESTIONS:
        columns, rows = _expected(q.id, 0)
        questions.append({
            "id": q.id, "topicId": q.topic, "title": q.title, "difficulty": q.difficulty, "tags": q.tags,
            "companies": q.companies, "dataset": q.dataset, "statement": q.statement, "hint": q.hint, "ordered": q.ordered,
            "expected": {"columns": columns, "rows": rows[:SAMPLE_ROWS], "rowCount": len(rows)},
        })
    topics = [{"id": i, "label": label, "blurb": SHEETS[i].blurb, "color": SHEETS[i].color, "cheatsheet": SHEETS[i].payload()}
              for i, label in TOPICS]
    examples = [{"label": e.label, "dataset": e.dataset, "sql": e.sql} for e in EXAMPLES]
    return {"topics": topics, "datasets": datasets, "questions": questions, "examples": examples}


@router.get("/catalog")
def catalog(user: dict = Depends(get_current_user)):
    return respond_raw(_catalog())


@router.get("/questions/{questionId}/solution")
def solution(questionId: str, user: dict = Depends(get_current_user)):
    return respond_raw({"sql": _question(questionId).solution})


@router.post("/questions/{questionId}/run")
def run_draft(questionId: str, body: SqlBody = Body(...), user: dict = Depends(get_current_user)):
    q = _question(questionId)
    con = runner.open_database(setup_script(q.dataset))
    try:
        return respond_raw(runner.run_script(con, body.sql))
    finally:
        con.close()


@router.post("/questions/{questionId}/check")
def check(questionId: str, body: SqlBody = Body(...), user: dict = Depends(get_current_user)):
    q = _question(questionId)
    for seed in (0, *HIDDEN_SEEDS):
        want_columns, want = _expected(q.id, seed)
        where = "sample" if seed == 0 else "hidden"
        try:
            got_columns, got = runner.query_rows(setup_script(q.dataset, seed), body.sql)
        except runner.SqlRunError as err:
            return respond_raw({"correct": False, "where": where, "message": str(err), "columns": [], "extra": [],
                                "missing": [], "error": True})
        diff = runner.compare(got, want, got_columns, want_columns, q.ordered)
        if diff:
            return respond_raw({"correct": False, "where": where, "columns": want_columns, "error": False, **diff})
    return respond_raw({"correct": True, "where": None, "message": "Correct on the sample data and the hidden data.",
                        "columns": [], "extra": [], "missing": [], "error": False})


# ── playground ───────────────────────────────────────────────────────────────
def _workspace(body: WorkspaceBody, user: dict) -> tuple[tuple[Any, ...], str]:
    if body.dataset != EMPTY_DATASET and body.dataset not in DATASETS:
        raise BadRequestError("Unknown dataset")
    setup = "" if body.dataset == EMPTY_DATASET else setup_script(body.dataset)
    return (user.get("userId"), body.workspaceId, body.dataset), setup


@router.post("/playground/run")
def playground_run(body: PlaygroundBody = Body(...), user: dict = Depends(get_current_user)):
    key, setup = _workspace(body, user)
    return respond_raw(runner.run_in_workspace(key, setup, body.sql))


@router.post("/playground/tables")
def playground_tables(body: WorkspaceBody = Body(...), user: dict = Depends(get_current_user)):
    key, setup = _workspace(body, user)
    return respond_raw(runner.run_in_workspace(key, setup, None))


@router.post("/playground/reset")
def playground_reset(body: WorkspaceBody = Body(...), user: dict = Depends(get_current_user)):
    key, setup = _workspace(body, user)
    runner.workspaces.drop(key)
    return respond_raw(runner.run_in_workspace(key, setup, None))
