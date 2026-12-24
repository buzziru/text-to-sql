import re

from text_to_sql.compiler import compile_ir
from text_to_sql.ir import IR
from text_to_sql.ontology import BaseMetric, load_ontology
from text_to_sql.values import Params

LOADED = load_ontology()
REFERENCE_DATES = {id_: item.value for id_, item in LOADED.reference_dates.items()}
SAMPLE_PARAMS: Params = {"days": 90}


def resolve(condition: str, params: Params = SAMPLE_PARAMS) -> str:
    def literal(match: re.Match[str]) -> str:
        if match.group(1) in params:
            return str(params[match.group(1)])
        return f"DATE '{REFERENCE_DATES[match.group(1)]}'"
    return re.sub(r"\{(\w+)\}", literal, condition)


def metric_sql(item: BaseMetric, params: Params = SAMPLE_PARAMS) -> str:
    """차원과 조건 없이 지표 하나를 집계하는 SQL. 컴파일러가 만든다."""
    wanted = {name: params[name] for name in LOADED.metric_parameters(item.id)}
    return compile_ir(IR.model_validate({"metrics": [{"id": item.id, "params": wanted}]}), LOADED).sql()
