import duckdb
from rule_sql import LOADED, SAMPLE_PARAMS

from text_to_sql.compiler import compile_ir
from text_to_sql.ir import IR
from text_to_sql.ontology import BaseMetric
from text_to_sql.values import Params


def metric_sql(item: BaseMetric, params: Params = SAMPLE_PARAMS) -> str:
    """차원과 조건 없이 지표 하나를 집계하는 SQL. 컴파일러가 만든다."""
    wanted = {name: params[name] for name in LOADED.metric_parameters(item.id)}
    return compile_ir(IR.model_validate({"metrics": [{"id": item.id, "params": wanted}]}), LOADED).sql()


def metric_value(con: duckdb.DuckDBPyConnection, metric_id: str, params: Params = SAMPLE_PARAMS) -> float:
    item = LOADED.metrics[metric_id]
    if isinstance(item, BaseMetric):
        ((value,),) = con.execute(metric_sql(item, params)).fetchall()
        return value
    return metric_value(con, item.numerator, params) / metric_value(con, item.denominator, params)
