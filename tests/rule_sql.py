import re

from text_to_sql.ontology import load_ontology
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
