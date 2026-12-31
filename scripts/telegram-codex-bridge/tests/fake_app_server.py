import json
import os
import sys


pending_list = None
mismatch = "--mismatch" in sys.argv
initialized = False


def emit(payload: dict) -> None:
    print(json.dumps(payload), flush=True)


for line in sys.stdin:
    request = json.loads(line)
    method = request["method"]
    if method == "initialized":
        initialized = True
        continue
    request_id = request["id"]
    params = request.get("params", {})

    if method == "initialize":
        emit(
            {
                "id": request_id,
                "result": {
                    "userAgent": "fake-app-server",
                    "hasOpenaiKey": "OPENAI_API_KEY" in os.environ,
                },
            }
        )
    elif not initialized and method in {
        "thread/start",
        "thread/resume",
        "thread/settings/update",
        "turn/start",
    }:
        emit(
            {
                "id": request_id,
                "error": {"code": -32002, "message": "not initialized"},
            }
        )
    elif method == "thread/list":
        if params.get("exit"):
            sys.exit(0)
        pending_list = request_id
    elif method == "thread/read":
        emit({"id": request_id, "result": {"kind": "read"}})
        if pending_list is not None:
            emit({"id": pending_list, "result": {"kind": "list", "data": []}})
            pending_list = None
    elif method in {"thread/start", "thread/resume"}:
        cwd = "/outside" if mismatch else params["cwd"]
        thread_id = params.get("threadId", "supervisor")
        emit(
            {
                "id": request_id,
                "result": {
                    "thread": {"id": thread_id},
                    "cwd": cwd,
                    "approvalPolicy": params["approvalPolicy"],
                    "sandbox": {"type": "readOnly", "networkAccess": False},
                    "runtimeWorkspaceRoots": [params["cwd"]],
                },
            }
        )
    elif method == "thread/settings/update":
        policy = params["sandboxPolicy"]
        emit(
            {
                "id": request_id,
                "result": {
                    "cwd": params["cwd"],
                    "approvalPolicy": params["approvalPolicy"],
                    "sandbox": policy,
                    "runtimeWorkspaceRoots": policy.get("writableRoots", []),
                },
            }
        )
    elif method == "turn/start":
        emit({"id": request_id, "result": {"turn": {"id": "turn-1"}}})
    elif method == "turn/interrupt":
        emit({"id": request_id, "result": {}})
    else:
        emit(
            {
                "id": request_id,
                "error": {"code": -32601, "message": "method not found"},
            }
        )
