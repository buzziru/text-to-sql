"""한국어 질문 하나를 LLM에 보내 응답, SQL, 결과, 비용을 출력한다.

Claude는 `ANTHROPIC_API_KEY`, Gemma는 `OPENROUTER_API` 환경 변수의 키로 부른다. `--effort`는 Claude에만 듣는다.
"""

import argparse
import os
from typing import get_args

import anthropic
import duckdb

from text_to_sql.ask import ask
from text_to_sql.catalog import dimension_values, system_prompt
from text_to_sql.compiler import compile_ir
from text_to_sql.config import DB_PATH
from text_to_sql.llm import GEMMA, PRICES, AnthropicLLM, Effort, gemma
from text_to_sql.ontology import load_ontology
from text_to_sql.response import Answer

SHOWN_ROWS = 20


def main(question: str, model: str, effort: Effort) -> None:
    ontology = load_ontology()
    if model == GEMMA:
        llm = gemma(os.environ["OPENROUTER_API"])
    else:
        llm = AnthropicLLM(anthropic.Anthropic(), model, effort)
    with duckdb.connect(str(DB_PATH), read_only=True) as con:
        reply = ask(question, system_prompt(ontology, dimension_values(con, ontology)), llm, ontology)
        for attempt in reply.attempts:
            print("응답:", attempt.text)
            for problem in attempt.problems:
                print("  걸린 것:", problem)
        if isinstance(reply.response, Answer):
            compiled = compile_ir(reply.response.ir, ontology)
            print("SQL:", compiled.sql())
            for row in con.execute(compiled.sql()).fetchmany(SHOWN_ROWS):
                print(row)
            print("기준:", ", ".join(compiled.basis))
            print("조건:", " / ".join(compiled.conditions))
            print("안내:", " / ".join(compiled.notes))
    for usage in llm.calls:
        print(f"{usage} ${usage.cost(PRICES[model]):.4f}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("question")
    parser.add_argument("--model", choices=PRICES, default="claude-haiku-5-5")
    parser.add_argument("--effort", choices=get_args(Effort.__value__), default="medium")
    args = parser.parse_args()
    main(args.question, args.model, args.effort)
