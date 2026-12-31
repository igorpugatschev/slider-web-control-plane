"""Детерминированный RU/EN retrieval без генеративной модели и embeddings."""

import re


GLOSSARY = {
    'сохранение': ['save', 'persist', 'export'], 'сохранить': ['save', 'persist', 'export'],
    'презентация': ['presentation'], 'презентации': ['presentation'],
    'свежесть': ['snapshot', 'fingerprint'], 'актуальность': ['snapshot', 'fingerprint'],
    'индекса': ['graph', 'index'], 'проверка': ['check', 'validate', 'assert'],
    'авторизация': ['auth', 'jwt'], 'доступ': ['auth', 'access'],
    'изображения': ['image', 'media'], 'загрузка': ['upload'],
    'шаблон': ['template'], 'шаблона': ['template'],
    'связи': ['edge', 'call'], 'вызовы': ['call'], 'вложенные': ['nested'],
    'документы': ['document', 'markdown'], 'секции': ['section', 'chunk'],
}

# Только служебные слова вопроса; неизвестные предметные термины не удаляются.
STOPWORDS = frozenset('how where what is are the a an to of in for как где что это находится'.split())


def tokens(text):
    text = re.sub(r'([a-z0-9])([A-Z])', r'\1 \2', str(text))
    return re.findall(r'[\w]+', text.lower().replace('_', ' '))


def rank(graph, question, limit=5, expand=True):
    terms = set(tokens(question)) - STOPWORDS
    groups = [set([term] + (GLOSSARY.get(term, []) if expand else [])) for term in sorted(terms)]
    if not groups:
        return []
    ranked = []
    for node_id, data in graph.nodes(data=True):
        identity = set(tokens(str(node_id) + ' ' + data.get('label', '')))
        location = set(tokens(data.get('source_file', '')))
        body = set(tokens(data.get('attributes', {}).get('text', '')))
        matches = [4 if group & identity else 1 if group & body else 0 for group in groups]
        # Путь помогает ранжировать, но сам по себе не доказывает тему.
        # Полное покрытие значимых групп — отказ вместо частичного common-word hit.
        score = sum(matches) + sum(bool(group & location) for group in groups)
        if all(matches):
            ranked.append((score, str(node_id), node_id))
    return [item[2] for item in sorted(ranked, key=lambda item: (-item[0], item[1]))[:limit]]
