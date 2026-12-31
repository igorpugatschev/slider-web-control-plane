#!/usr/bin/env python3
"""Локальная контрактная проверка MCP, браузера и завершения без продуктового стенда."""
import http.server
import json
import os
from pathlib import Path
import queue
import re
import subprocess
import threading

ROOT = Path(__file__).resolve().parents[1]


class Fixture(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.end_headers()
        self.wfile.write(b'<button onclick="localStorage.setItem(\'saved\',\'yes\');this.textContent=\'Saved\'">Save</button><script>if(localStorage.saved)document.querySelector("button").textContent="Saved"</script>')

    def log_message(self, *_):
        pass


def main():
    profiles = ROOT / ".reports/e2e/profiles"
    before = set(profiles.glob("session-*"))
    server = http.server.HTTPServer(("127.0.0.1", 0), Fixture)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{server.server_port}/"
    env = {**os.environ, "SLIDER_E2E_APP_URL": url}
    proc = subprocess.Popen(["node", "scripts/run-e2e-mcp.mjs"], cwd=ROOT, env=env,
                            stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, text=True)
    replies = queue.Queue()
    errors = []
    threading.Thread(target=lambda: [replies.put(line) for line in proc.stdout], daemon=True).start()
    threading.Thread(target=lambda: [errors.append(line) for line in proc.stderr], daemon=True).start()
    counter = 0

    def rpc(method, params):
        nonlocal counter
        counter += 1
        proc.stdin.write(json.dumps(dict(jsonrpc="2.0", id=counter, method=method, params=params)) + "\n")
        proc.stdin.flush()
        while True:
            result = json.loads(replies.get(timeout=45))
            if result.get("id") != counter:
                continue
            assert "error" not in result, result
            result = result["result"]
            assert not result.get("isError"), result
            return result

    def tool(name, arguments):
        return rpc("tools/call", dict(name=name, arguments=arguments))

    def text(result):
        return "\n".join(c.get("text", "") for c in result.get("content", []))

    try:
        hello = rpc("initialize", dict(protocolVersion="2024-11-05", capabilities={},
                                        clientInfo=dict(name="control-plane-smoke", version="1")))
        assert hello["serverInfo"]["version"] == "0.21.3"
        proc.stdin.write(json.dumps(dict(jsonrpc="2.0", method="notifications/initialized")) + "\n")
        proc.stdin.flush()
        names = {t["name"] for t in rpc("tools/list", {})["tools"]}
        assert names == {"open_session", "tools", "call", "close_session"}
        opened = text(tool("open_session", {}))
        session = re.search(r"Session (\S+) open", opened).group(1)
        node = re.search(r'#(n\d+) button "Save"', opened).group(1)

        def action(name, args=None):
            return tool("call", dict(session=session, tool=name, args=args or {}))

        action("tap", {"target": node})
        assert '"Saved"' in text(action("observe"))
        action("navigate", {"url": url})
        assert '"Saved"' in text(action("observe")), "Нет read-back после навигации"
        assert any(c["type"] == "image" for c in action("screenshot")["content"])
        assert "Save" in text(action("test_lines")), "Нет воспроизводимой строки действия"
        tool("close_session", {"session": session})
        proc.stdin.close()
        assert proc.wait(timeout=15) == 0, "MCP не завершился штатно по EOF"
    finally:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=15)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
        server.shutdown()
        server.server_close()
    assert set(profiles.glob("session-*")) == before, "Остался временный профиль Chrome"
    print("PASS: MCP → Chrome/CDP → действие → сохранение/read-back → screenshot → test_lines → EOF/cleanup")


if __name__ == "__main__":
    main()
