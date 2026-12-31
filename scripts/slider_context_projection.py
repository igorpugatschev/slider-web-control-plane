"""Проекции читателей: пользовательский текст без полей транспорта и сессии."""


def bitrix_content(context):
    return {
        "task_id": context["task_id"], "url": context["url"], "title": context["title"],
        "related_tasks_status": context.get("related_tasks_status", "unknown"),
        "related_tasks": context.get("related_tasks", []),
        "description": context["description"], "chat_id": context.get("chat_id"),
        "links": [{"kind": link.get("kind"), "url": link.get("url")}
                  for link in context.get("links", []) if isinstance(link, dict)],
        "messages": [{key: message.get(key) for key in ("id", "authorId", "date", "text")}
                     for message in context.get("messages", [])],
        "attachments": [{key: item.get(key) for key in ("object_id", "name", "media_type", "source")}
                        for item in context.get("attachments", [])],
        "task_file_ids": list((context.get("task_fields") or {}).get("fileIds") or []),
        "task_fields": {key: (context.get("task_fields") or {}).get(key) for key in
                        ("stageId", "stage", "tags", "status", "responsibleId", "deadline",
                         "parentId", "subTaskIds", "dependsOn")},
        "coverage": {"card": "READ", "chat": "READ" if context.get("chat_status") == "complete"
                     else "NOT_READ", "attachment_content": "NOT_READ"},
    }
