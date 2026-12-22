"""온톨로지 YAML을 id로 찾는 사전으로 읽는다."""

from dataclasses import dataclass
from pathlib import Path

import yaml

from text_to_sql.config import ONTOLOGY_DIR


@dataclass(frozen=True)
class Ontology:
    concepts: dict[str, dict]
    relationships: dict[str, dict]
    metrics: dict[str, dict]
    dimensions: dict[str, dict]
    rules: dict[str, dict]


def _load(folder: Path) -> list[dict]:
    return [yaml.safe_load(path.read_text(encoding="utf-8")) for path in sorted(folder.glob("*.yaml"))]


def load_ontology(root: Path = ONTOLOGY_DIR) -> Ontology:
    return Ontology(
        concepts={doc["id"]: doc for doc in _load(root / "concepts")},
        relationships={doc["id"]: doc for doc in _load(root / "relationships")},
        metrics={metric["id"]: metric for doc in _load(root / "metrics") for metric in doc["metrics"]},
        dimensions={doc["id"]: doc for doc in _load(root / "dimensions")},
        rules={doc["id"]: doc for doc in _load(root / "business_rules")},
    )
