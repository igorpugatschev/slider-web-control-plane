"""Ограниченные страницы выбранного подграфа; продолжение привязано к снимку."""

import hashlib
import json
import secrets
from collections import OrderedDict
from pathlib import Path

from graphify import serve


def encoded(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), default=str)


def fingerprint(graph, graph_path):
    if graph_path:
        return hashlib.sha256(Path(graph_path).read_bytes()).hexdigest()
    payload = [list(graph.nodes(data=True)), list(graph.edges(data=True))]
    return hashlib.sha256(encoded(payload).encode()).hexdigest()


class ContextPages:
    """До восьми запросов на процесс; cursor непрозрачен и не содержит путей."""

    def __init__(self):
        self.snapshots = OrderedDict()
        self.cursors = {}

    def render_query(self, graph, question, start_nodes, *, mode, depth,
                     token_budget, context_filters, graph_path, **_):
        filters, _ = serve._resolve_context_filters(question, context_filters)
        traversal = serve._filter_graph_by_context(serve._traversal_view(graph), filters)
        walk = serve._dfs if mode == "dfs" else serve._bfs
        selected, _ = walk(traversal, start_nodes, depth)
        # Обход недиректированный; выдаём исходные дуги, не сворачивая взаимные вызовы.
        directed = serve._filter_graph_by_context(graph, filters)
        nodes = [{"kind": "node",
                  **{key: graph.nodes[node_id].get(key) for key in
                      ("label", "source_file", "source_location", "file_type", "context_profile", "canonical_id")},
                  "id": node_id,
                  **({'text': graph.nodes[node_id]['attributes']['text']} if 'text' in graph.nodes[node_id].get('attributes', {}) else {})}
                 for node_id in sorted(selected, key=str)]
        edges = [{"kind": "edge", "source": source, "target": target,
                  **{key: data.get(key) for key in
                     ("relation", "context", "confidence", "confidence_score", "adapter",
                      "source_file", "source_location")}}
                 for source, target, data in directed.edges(data=True)
                 if source in selected and target in selected]
        edges.sort(key=lambda edge: (
            edge["source"] not in start_nodes and edge["target"] not in start_nodes,
            edge["relation"] != "calls", encoded(edge)))
        seeds = [node for seed in start_nodes for node in nodes if node["id"] == seed]
        others = [node for node in nodes if node["id"] not in start_nodes]
        records = seeds[:1] + edges[:1] + seeds[1:] + edges[1:] + others
        snapshot_id = secrets.token_hex(12)
        health = graph.graph.get("extraction_health", {})
        snapshot = {"id": snapshot_id, "fingerprint": fingerprint(graph, graph_path),
                    "graph_path": graph_path, "records": records,
                    "totals": {"nodes": len(nodes), "edges": len(edges)},
                    "seeds": list(start_nodes), "mode": mode, "depth": depth,
                    "filters": filters,
                    "source_sha": graph.graph.get("source_sha"),
                    "indexed_freshness_status": graph.graph.get("freshness_status", "NOT_CHECKED"),
                    "extraction_status": health.get("extraction_status", "NOT_CHECKED")}
        self.snapshots[snapshot_id] = snapshot
        while len(self.snapshots) > 8:
            expired, _ = self.snapshots.popitem(last=False)
            self.cursors = {key: value for key, value in self.cursors.items()
                            if value[0] != expired}
        return self.page(snapshot, 0, token_budget)

    def resume(self, graph, cursor, graph_path, token_budget):
        position = self.cursors.get(cursor)
        if position is None or position[0] not in self.snapshots:
            return "INVALID_CURSOR: продолжение неизвестно или истекло; повторите исходный запрос."
        snapshot = self.snapshots[position[0]]
        if snapshot["graph_path"] != graph_path or fingerprint(graph, graph_path) != snapshot["fingerprint"]:
            return "STALE_CURSOR: граф изменился; повторите исходный запрос."
        return self.page(snapshot, position[1], token_budget)

    def page(self, snapshot, offset, token_budget):
        limit = max(0, int(token_budget)) * 3
        records = snapshot["records"]
        def continuation(end):
            return hashlib.sha256(f"{snapshot['id']}:{end}".encode()).hexdigest()[:32]

        def packet(shown):
            end = offset + len(shown)
            return {"schema_version": 1, "records": shown, "snapshot_id": snapshot["id"],
                    "graph_fingerprint": snapshot["fingerprint"],
                    "scope": "selected_subgraph_not_complete_repository",
                    "indexed_source_sha": snapshot["source_sha"],
                    "indexed_freshness_status": snapshot["indexed_freshness_status"],
                    "extraction_status": snapshot["extraction_status"],
                    "traversal": {"mode": snapshot["mode"], "depth": snapshot["depth"],
                                  "filters": snapshot["filters"], "seeds": snapshot["seeds"]},
                    "total": snapshot["totals"], "offset": offset,
                    "shown": {"nodes": sum(item["kind"] == "node" for item in shown),
                              "edges": sum(item["kind"] == "edge" for item in shown)},
                    "remaining_records": len(records) - end,
                    "truncated": end < len(records),
                    "next_question": "cursor:" + continuation(end) if end < len(records) else None,
                    "budget_unit": "3_characters_per_estimated_token"}

        shown = []
        for record in records[offset:]:
            if len(encoded(packet(shown + [record]))) > limit:
                break
            shown.append(record)
        # Первая страница с рёбрами обязана сохранить хотя бы seed и одну дугу.
        minimum = min(len(records), 2 if snapshot["totals"]["edges"] and offset == 0 else 1)
        if len(shown) < minimum:
            return "BUDGET_TOO_SMALL: увеличьте token_budget; записи и метаданные не обрезаются."[:limit]
        end = offset + len(shown)
        if end < len(records):
            self.cursors[continuation(end)] = (snapshot["id"], end)
        return encoded(packet(shown))
