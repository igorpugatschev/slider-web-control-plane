import importlib.util
import sys
from pathlib import Path


SCRIPTS = Path(__file__).parents[1]
sys.path.insert(0, str(SCRIPTS))
MODULE = SCRIPTS / "bitrix_rest_read.py"
SPEC = importlib.util.spec_from_file_location("bitrix_rest_read", MODULE)
module = importlib.util.module_from_spec(SPEC)
assert SPEC.loader
SPEC.loader.exec_module(module)


class Response:
    def __init__(self, body, headers=None):
        self._body = body
        self.headers = headers or {}

    def json(self):
        return self._body


class Request:
    def __init__(self, responses):
        self.responses = iter(responses)
        self.calls = []

    def post(self, url, **kwargs):
        self.calls.append((url, kwargs))
        return next(self.responses)


def test_json_action_refreshes_csrf_and_retries():
    request = Request([
        Response({"status": "error", "errors": [{"code": "invalid_csrf"}]}, {"x-bitrix-new-csrf": "fresh"}),
        Response({"status": "success", "data": {"id": 28746}}),
    ])
    session = module.BitrixRestSession(request, referer="https://example.test/task")
    assert session.json_action("tasks.v2.Task.get", {"task": {"id": 28746}}) == {"id": 28746}
    assert request.calls[1][1]["headers"]["X-Bitrix-Csrf-Token"] == "fresh"


def test_messages_reads_tail_without_duplicates():
    request = Request([
        Response({"status": "success", "data": {"messages": [{"id": 2}, {"id": 3}], "files": [], "hasPrevPage": True}}),
        Response({"status": "success", "data": {"messages": [{"id": 1}, {"id": 2}], "files": [], "hasNextPage": False}}),
    ])
    session = module.BitrixRestSession(request, referer="https://example.test/task")
    session.csrf = "csrf"
    messages, files = module._messages(session, 10)
    assert [item["id"] for item in messages] == [1, 2, 3]
    assert files == []
    assert "filter[lastId]" in request.calls[1][1]["form"]


def test_chat_file_message_ids_maps_params_file_ids():
    messages = [
        {"id": 101, "params": {"FILE_ID": ["77"]}},
        {"id": 102, "params": {"FILE_ID": "78"}},
        {"id": 103, "params": ["not", "a", "dict"]},
        {"id": 104, "params": {"OTHER": ["79"]}},
        {"id": "bad", "params": {"FILE_ID": ["80"]}},
        {"id": 106},
    ]
    assert module._chat_file_message_ids(messages) == {"77": "101", "78": "102"}


def test_read_rest_context_links_attachments_to_messages(monkeypatch):
    import contextlib

    class Response:
        headers = {}

        def __init__(self, value):
            self.value = value

        def json(self):
            return {"status": "success", "data": self.value}

    class Request:
        def post(self, url, **kwargs):
            if "tasks.v2.Task.get" in url:
                return Response({"id": 28746, "chatId": 10, "title": "Задача", "description": "Описание задачи", "fileIds": []})
            return Response({
                "messages": [{"id": 101, "text": "скрин", "params": {"FILE_ID": ["77"]}}],
                "files": [{"id": 77, "name": "image.png", "urlDownload": "https://example.test/file"}],
                "hasPrevPage": False,
            })

    @contextlib.contextmanager
    def session(*args, **kwargs):
        transport = module.BitrixRestSession(Request(), referer="https://example.test/")
        transport.csrf = "fixture-csrf"
        yield transport

    monkeypatch.setattr(module, "open_rest_session", session)
    context = module.read_rest_context(28746)
    attachment = context["attachments"][0]
    assert attachment["object_id"] == "77"
    assert attachment["message_id"] == "101"
    assert context["related_tasks_status"] == "unknown"


def test_related_task_completeness_requires_all_structured_fields():
    assert module.related_task_status({"parentId": 0, "subTaskIds": [], "dependsOn": []}) == "complete"
    assert module.related_task_status({"parentId": 0, "subTaskIds": []}) == "unknown"
    assert module.related_task_status({"parentId": 0, "subTaskIds": None, "dependsOn": None}) == "complete"
    assert module.related_task_status({"parentId": 0, "subTaskIds": "invalid", "dependsOn": []}) == "unknown"
