"""Проектная политика точного поиска и объёма выдачи штатного MCP Graphify."""

import importlib.metadata
import re

from graphify import serve
from graphify_context import ContextPages
from graphify_search import rank


PAGES = ContextPages()


def bounded_text(text, token_budget):
    """Ограничить текст целыми строками; оценка Graphify — три символа на токен."""
    limit = max(0, int(token_budget)) * 3
    if len(text) <= limit:
        return text
    notice = "TRUNCATED: неполный контекст; сузьте запрос. Лимит — 3 символа/токен.\n"
    if limit < len(notice):
        return "TRUNCATED"[:limit]
    lines = [notice.rstrip()]
    size = len(notice)
    for line in text.splitlines():
        if size + len(line) + 1 > limit:
            break
        lines.append(line)
        size += len(line) + 1
    return "\n".join(lines)


def exact_candidates(graph, question):
    """None означает поисковую фразу, список — только точные совпадения."""
    if question in graph:
        return [question]
    file_name, separator, symbol = question.partition("::")
    if not separator and not re.fullmatch(r"\.?[A-Za-z_$][\w$]*(?:\(\))?", question):
        return None
    wanted = (symbol if separator else question).removesuffix("()").lstrip(".")
    return [
        node_id for node_id, data in graph.nodes(data=True)
        if (not separator or data.get("source_file") == file_name.replace("\\", "/"))
        and str(data.get("label", "")).removesuffix("()").lstrip(".") == wanted
    ]


def query_adapter(original):
    def query(graph, question, **kwargs):
        budget = kwargs.get("token_budget", 2000)
        if question.startswith("cursor:"):
            return bounded_text(PAGES.resume(graph, question[7:], kwargs.get("graph_path"), budget), budget)
        profile = re.match(r'^profile:(authored|test|bundled|all)\s+(.+)$', question, re.S)
        if profile:
            selected, question = profile.groups()
            if selected != 'all':
                graph = graph.subgraph([node_id for node_id, data in graph.nodes(data=True)
                                       if data.get('context_profile', 'authored') == selected]).copy()
                for key in ('_traversal_view', '_trigram_index', '_idf_cache'):
                    graph.graph.pop(key, None)
            graph.graph['context_profile'] = selected
        conceptual = question.startswith('search:')
        if conceptual:
            question = question[7:].strip()
        candidates = None if conceptual else exact_candidates(graph, question.strip())
        if candidates == []:
            text = "NO_MATCH: точный символ отсутствует в выбранном графе; похожие имена не подставлены."
        elif candidates is not None and len(candidates) > 1:
            text = "AMBIGUOUS: укажите точный node ID:\n" + "\n".join(
                f"{node_id} — {graph.nodes[node_id].get('source_file', '?')} {graph.nodes[node_id].get('source_location', '')} [{graph.nodes[node_id].get('label', '?')}]"
                for node_id in sorted(candidates, key=str))
        else:
            if candidates is not None:
                kwargs["seeds"] = candidates
            elif conceptual:
                selected = rank(graph, question)
                if not selected:
                    return bounded_text('NO_MATCH: поисковые термины не найдены; смысловая полнота не доказана.', budget)
                kwargs['seeds'] = selected
            text = original(graph, question, **kwargs)
        return bounded_text(text, budget)
    return query


def main():
    if importlib.metadata.version("graphifyy") != "0.9.102":
        raise RuntimeError("GRAPHIFY BLOCKED: адаптер проверен только с graphifyy 0.9.102")
    serve._query_graph_text = query_adapter(serve._query_graph_text)
    serve._render_query = PAGES.render_query
    serve._main()


if __name__ == "__main__":
    main()
