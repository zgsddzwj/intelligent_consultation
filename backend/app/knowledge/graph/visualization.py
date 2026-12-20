"""知识图谱可视化数据构建器（纯函数/无 I/O，便于单元测试与复用）"""
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple


_NODE_SPECS: Tuple[Tuple[str, str, str], ...] = (
    ("dept", "dept", "Department"),
    ("s", "symptom", "Symptom"),
    ("d", "disease", "Disease"),
    ("drug", "drug", "Drug"),
    ("exam", "exam", "Examination"),
)

_EDGE_SPECS: Tuple[Tuple[str, str, str, str], ...] = (
    ("s", "dept", "belongs_to", "所属科室"),
    ("d", "s", "has_symptom", "有症状"),
    ("d", "drug", "treated_by", "用药物治疗"),
    ("d", "exam", "requires_exam", "需要检查"),
)


class GraphAccumulator:
    """将 Neo4j 查询记录列表去重转换为前端力导向图所需的 {nodes, links}。"""

    def __init__(self) -> None:
        self.nodes: List[Dict[str, Any]] = []
        self.links: List[Dict[str, Any]] = []
        self._node_ids: Set[str] = set()
        self._link_ids: Set[str] = set()

    def add_node(self, prefix: str, node_type: str, entity: Optional[Dict[str, Any]]) -> Optional[str]:
        if not entity or not entity.get("name"):
            return None
        name = entity["name"]
        node_id = f"{prefix}_{name}"
        if node_id not in self._node_ids:
            self._node_ids.add(node_id)
            self.nodes.append({
                "id": node_id,
                "label": name,
                "type": node_type,
                "properties": dict(entity),
            })
        return node_id

    def add_link(self, source_id: Optional[str], target_id: Optional[str], rel_key: str, label: str) -> None:
        if not source_id or not target_id:
            return
        link_id = f"{source_id}_{rel_key}_{target_id}"
        if link_id not in self._link_ids:
            self._link_ids.add(link_id)
            self.links.append({
                "source": source_id,
                "target": target_id,
                "label": label,
            })

    def consume_records(self, records: Iterable[Dict[str, Any]]) -> Dict[str, List[Dict[str, Any]]]:
        for record in records:
            ids: Dict[str, Optional[str]] = {
                field: self.add_node(prefix, node_type, record.get(field))
                for field, prefix, node_type in _NODE_SPECS
            }
            for src_field, dst_field, rel_key, label in _EDGE_SPECS:
                self.add_link(ids.get(src_field), ids.get(dst_field), rel_key, label)
        return {"nodes": self.nodes, "links": self.links}


def build_graph_visualization(records: Iterable[Dict[str, Any]]) -> Dict[str, List[Dict[str, Any]]]:
    """便捷函数：将 Neo4j 记录列表转为前端力导向图数据。"""
    return GraphAccumulator().consume_records(records)
