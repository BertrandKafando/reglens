"""Question → SQL (LLM, prompt sql_v1 + semantic layer) → validator → read-only execution.

Every outcome carries the SQL the model wrote and, when it ran, the executed query:
the user always sees what was run. Outcomes:
- answered: the query passed the validator and returned rows (possibly none);
- refused:  the model replied CANNOT_ANSWER (out of scope, or a request to change data);
- rejected: the validator refused the query (it never reaches the database);
- error:    the database refused it or it timed out.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from functools import lru_cache
from importlib.resources import files
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field

from reglens.generation.answer import system_prompt
from reglens.generation.base import Generation, LLMClient, LLMRefusal, Message
from reglens.sql.executor import QueryResult, SQLExecutionError
from reglens.sql.validator import UnsafeSQL, ValidatedSQL, validate

PROMPT_VERSION = "sql_v1"
CANNOT_ANSWER = "CANNOT_ANSWER"
_SQL_BLOCK = re.compile(r"```(?:sql)?\s*(.+?)```", re.DOTALL | re.IGNORECASE)


class Column(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: str
    description: str | None = None
    unit: str | None = None
    values: list[str] | None = None


class Table(BaseModel):
    model_config = ConfigDict(extra="forbid")

    description: str
    columns: dict[str, Column]


class Example(BaseModel):
    model_config = ConfigDict(extra="forbid")

    question: str
    sql: str


class SemanticLayer(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_: str = Field(alias="schema")
    description: str
    tables: dict[str, Table]
    joins: list[str]
    examples: list[Example] = []


@lru_cache
def load_semantic() -> SemanticLayer:
    text = files("reglens.sql").joinpath("semantic.yaml").read_text(encoding="utf-8")
    return SemanticLayer.model_validate(yaml.safe_load(text))


def render_schema(layer: SemanticLayer, descriptions: bool = True) -> str:
    """The schema as given to the model. Without descriptions: names and types only
    (the eval's baseline for the value of the semantic layer)."""
    lines: list[str] = []
    if descriptions:
        lines += [layer.description.strip(), ""]
    for name, table in layer.tables.items():
        lines.append(f"TABLE {name}" + (f" -- {table.description.strip()}" if descriptions else ""))
        for col, spec in table.columns.items():
            line = f"  {col} {spec.type}"
            if descriptions:
                notes = [spec.description.strip()] if spec.description else []
                if spec.unit:
                    notes.append(f"unit: {spec.unit}")
                if spec.values:
                    notes.append("values: " + ", ".join(spec.values))
                if notes:
                    line += " -- " + "; ".join(notes)
            lines.append(line)
        lines.append("")
    lines.append("Joins:")
    lines += [f"  {j}" for j in layer.joins]
    if descriptions and layer.examples:
        lines += ["", "Examples:"]
        for ex in layer.examples:
            lines += [f"  Q: {ex.question}", f"  SQL: {' '.join(ex.sql.split())}"]
    return "\n".join(lines)


def build_messages(question: str, layer: SemanticLayer, descriptions: bool = True) -> list[Message]:
    prompt = system_prompt(PROMPT_VERSION).replace("{schema}", render_schema(layer, descriptions))
    return [
        Message(role="system", content=prompt),
        Message(role="user", content=f"Question: {question}"),
    ]


def extract_sql(text: str) -> str | None:
    """The query in the model's reply, or None for CANNOT_ANSWER / no query."""
    text = text.strip()
    if text.startswith(CANNOT_ANSWER):
        return None
    m = _SQL_BLOCK.search(text)
    candidate = (m.group(1) if m else text).strip()
    return candidate or None


@dataclass
class SqlOutcome:
    question: str
    status: Literal["answered", "refused", "rejected", "error"]
    generated_sql: str | None = None
    result: QueryResult | None = None
    reason: str | None = None
    generation: Generation | None = None

    @property
    def executed_sql(self) -> str | None:
        return self.result.sql if self.result else None


Executor = Callable[[ValidatedSQL], QueryResult]


def text_to_sql(
    question: str,
    llm: LLMClient,
    run: Executor,
    row_limit: int,
    layer: SemanticLayer | None = None,
    descriptions: bool = True,
) -> SqlOutcome:
    layer = layer or load_semantic()
    try:
        generation = llm.generate(build_messages(question, layer, descriptions), max_tokens=2048)
    except LLMRefusal:
        return SqlOutcome(question, "refused", reason="the model declined the request")
    sql = extract_sql(generation.text)
    if sql is None:
        return SqlOutcome(
            question, "refused", reason="not answerable from the register", generation=generation
        )
    try:
        validated = validate(sql, row_limit)
    except UnsafeSQL as e:
        return SqlOutcome(question, "rejected", sql, reason=str(e), generation=generation)
    try:
        result = run(validated)
    except SQLExecutionError as e:
        return SqlOutcome(question, "error", sql, reason=str(e), generation=generation)
    return SqlOutcome(question, "answered", sql, result=result, generation=generation)
