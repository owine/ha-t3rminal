"""Add or remove ha-mcp in T3's settings.json. Runs as t3, before T3 starts.

Usage: register_ha_mcp.py on|off [settings.json]
"""

import json
import os
import sys
import tempfile
from pathlib import Path

SETTINGS = "/data/t3/userdata/settings.json"
NAME = "ha-mcp"
URL = "http://127.0.0.1:7682/mcp"


def is_ours(entry):
    """Whether an entry points at this app's server, whatever its name is.

    T3 moves the URL into "transport" when it saves the file.
    """
    if not isinstance(entry, dict):
        return False
    transport = entry.get("transport")
    return URL in (entry.get("url"), transport.get("url") if isinstance(transport, dict) else None)


def update(settings, enable):
    """Change settings in place. Returns a message for the log, or None."""
    servers = settings.setdefault("mcpServers", {})
    if not isinstance(servers, dict):
        raise ValueError("mcpServers is not an object")
    ours = [name for name, entry in servers.items() if is_ours(entry)]
    if not enable:
        for name in ours:
            del servers[name]
        return "removed ha-mcp from T3 Code" if ours else None
    if ours:
        return None  # also when the user renamed it or switched it off in T3
    if NAME in servers:
        return f"T3 Code already has another MCP server named {NAME}; leaving it alone"
    servers[NAME] = {"url": URL}
    return "added ha-mcp to T3 Code"


def main(argv):
    path = Path(argv[2] if len(argv) > 2 else SETTINGS)
    try:
        settings = json.loads(path.read_text()) if path.exists() else {}
        if not isinstance(settings, dict):
            raise ValueError("not a JSON object")
        before = json.dumps(settings)
        message = update(settings, argv[1] == "on")
    except ValueError as err:
        print(f"ha-mcp: leaving {path} alone, because T3 cannot read it: {err}", file=sys.stderr)
        return 0
    if message:
        print(f"ha-mcp: {message}")
    if json.dumps(settings) == before or (not path.exists() and argv[1] != "on"):
        return 0
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(dir=path.parent)
    with os.fdopen(fd, "w") as file:
        json.dump(settings, file, indent=2)
    os.replace(temporary, path)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
