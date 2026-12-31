"""Связать штатный reader с durable-попыткой общего хранилища."""

import uuid

from slider_context_client import Client


class SourceCapture:
    def __init__(self, home, source_id, scopes, session_id):
        if not scopes or not session_id.strip():
            raise ValueError("Для reader нужны scope и session_id")
        self.client = Client(home)
        self.source_id = source_id
        self.scopes = scopes
        self.session_id = session_id
        self.attempt_id = self.write("start_refresh", {"source_id": source_id})["attempt_id"]

    def write(self, action, arguments):
        return self.client.send({"action": action, "args": arguments,
            "operation_id": str(uuid.uuid4()), "session_id": self.session_id})["result"]

    def success(self, content, provenance, blob_hashes=None):
        arguments = {"attempt_id": self.attempt_id,
            "status": "SUCCESS", "content": content, "provenance": provenance,
            "scopes": self.scopes}
        if blob_hashes is not None:
            arguments["blob_hashes"] = blob_hashes
        return self.write("finish_refresh", arguments)

    def failed(self, gap):
        return self.write("finish_refresh", {"attempt_id": self.attempt_id,
            "status": "FAILED", "gap": gap})
