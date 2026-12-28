#!/usr/bin/env python3
"""One-command setup and start (safe to run again).

  python start.py          open the app
  python start.py --mcp    show how to connect GitHub Copilot or Claude
"""
import json
import os
import shutil
import socket
import subprocess
import sys
import threading
import time
import venv
import webbrowser
from pathlib import Path

HERE = Path(__file__).resolve().parent
PORT = int(os.getenv("PORT", "8000"))

if sys.version_info < (3, 10):
    sys.exit("Python 3.10 or newer is needed.")

python = HERE / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
if not python.exists():
    print("Creating a private Python environment...")
    venv.create(HERE / ".venv", with_pip=True)
needed, marker = (HERE / "requirements.txt").read_text(), HERE / ".venv" / "installed.txt"
if not marker.exists() or marker.read_text() != needed:
    print("Installing packages (first run only)...")
    subprocess.run([python, "-m", "pip", "install", "-q", "-r", HERE / "requirements.txt"], check=True)
    marker.write_text(needed)
if not (HERE / ".env").exists():
    shutil.copy(HERE / ".env.example", HERE / ".env")

if "--mcp" in sys.argv:
    server = {"command": str(python), "args": [str(HERE / "mcp_server.py")]}
    print("\nGITHUB COPILOT in VS Code")
    print('Command Palette > "MCP: Open User Configuration", then add:\n')
    print(json.dumps({"servers": {"docs-rag": {"type": "stdio", **server}}}, indent=2))
    print("\nCLAUDE CODE\nRun:\n")
    print(f'claude mcp add --scope user docs-rag -- "{python}" "{HERE / "mcp_server.py"}"')
    print("\nCLAUDE DESKTOP\nSettings > Developer > Edit Config, add this, then restart Claude:\n")
    print(json.dumps({"mcpServers": {"docs-rag": server}}, indent=2))
    print("\nIf the file already has servers, add only the docs-rag entry next to them.")
    sys.exit()

with socket.socket() as probe:
    if probe.connect_ex(("127.0.0.1", PORT)) == 0:
        sys.exit(f"Port {PORT} is already in use. Set the PORT environment variable to another number.")


def open_browser():
    for _ in range(60):
        with socket.socket() as probe:
            if probe.connect_ex(("127.0.0.1", PORT)) == 0:
                return webbrowser.open(f"http://localhost:{PORT}")
        time.sleep(0.5)


threading.Thread(target=open_browser, daemon=True).start()
print(f"Starting at http://localhost:{PORT}  (Ctrl+C to stop)")
try:
    subprocess.run([python, "-m", "uvicorn", "app:app", "--host", "127.0.0.1",
                    "--port", str(PORT), "--log-level", "warning"], cwd=HERE)
except KeyboardInterrupt:
    pass
