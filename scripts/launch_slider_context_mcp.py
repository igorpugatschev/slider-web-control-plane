"""Общий bootstrap Slider Context MCP: project .venv, CA и неизменный stdio.

Запуск: .venv/bin/python scripts/launch_slider_context_mcp.py
На Windows используется .venv/Scripts/python.exe. Shell и OpenCode используют
этот же entrypoint; пользовательские CA-переменные имеют приоритет.
"""

import os
from pathlib import Path
import sys


def main():
    if not os.environ.get("SSL_CERT_FILE"):
        for bundle in (
            "/etc/ssl/cert.pem",
            "/opt/homebrew/etc/ca-certificates/cert.pem",
            "/etc/ssl/certs/ca-certificates.crt",
        ):
            if Path(bundle).is_file():
                os.environ["SSL_CERT_FILE"] = bundle
                break
    if os.environ.get("SSL_CERT_FILE") and not os.environ.get("REQUESTS_CA_BUNDLE"):
        os.environ["REQUESTS_CA_BUNDLE"] = os.environ["SSL_CERT_FILE"]
    server = Path(__file__).resolve().with_name("slider_context_mcp.py")
    # exec сохраняет PID/stdio/сигналы и код завершения сервера без посредника.
    os.execv(sys.executable, [sys.executable, str(server)])


if __name__ == "__main__":
    main()
