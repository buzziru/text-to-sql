# 온톨로지 YAML 규약

- 원천은 `silver`와 `gold` 테이블이다(`source.table: silver.<table>`, `source.column`).
- 설명과 별칭은 한국어로 쓴다.
- 파일 이름은 PascalCase(`OrderCustomer.yaml`)이고 `id`는 snake_case(`order_customer`)다. 관계와 규칙은 이 `id`로 서로를 가리킨다.

| 폴더 | 내용 | 주요 키 |
| --- | --- | --- |
| `concepts/` | 개념(엔티티) | `id`, `aliases`, `identity.attribute`, `attributes[].source`, `data_type` |
| `relationships/` | 개념 사이 관계. 파일 하나에 관계 하나 | `source`, `target`, `type`(`one_to_many` 등), `mapping` |
| `metrics/` | 지표 | `aggregation`, `expression`, `grain`, `source`, `default_filters` |
| `dimensions/` | 차원(IR의 `dimensions`가 가리키는 값). 아직 비어 있음 | |
| `business_rules/` | 업무 규칙 | `condition`, `scope.concept`, `severity` |
| `constraints/` | 개념별 제약 | `constraints[]` |
| `domain_knowledges/` | 도메인 사실(브라질 CEP 등) | `facts[]` |

관계의 `mapping`은 두 형태다. 직접 조인은 `mapping.source`와 `mapping.target`에 테이블과 컬럼을 적는다. 다른 관계를 거치는 조인은 `mapping.via`에 관계 `id` 목록을 적는다.
