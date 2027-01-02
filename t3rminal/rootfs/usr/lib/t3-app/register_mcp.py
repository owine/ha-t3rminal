"""Add or remove an MCP server of this app in T3's settings.json. Runs as t3, before T3 starts.

Usage: register_mcp.py NAME URL on|off [settings.json]
"""

import json
import os
import sys
import tempfile
from pathlib import Path

SETTINGS = "/data/t3/userdata/settings.json"


def points_at(entry, url):
    """Whether an entry is for this server, whatever its name is.

    T3 moves the URL into "transport" when it saves the file.
    """
    if not isinstance(entry, dict):
        return False
    transport = entry.get("transport")
    return url in (entry.get("url"), transport.get("url") if isinstance(transport, dict) else None)


def update(settings, name, url, enable):
    """Change settings in place. Returns a message for the log, or None."""
    servers = settings.setdefault("mcpServers", {})
    if not isinstance(servers, dict):
        raise ValueError("mcpServers is not an object")
    ours = [key for key, entry in servers.items() if points_at(entry, url)]
    if not enable:
        for key in ours:
            del servers[key]
        return "removed from T3 Code" if ours else None
    if ours:
        return None  # also when the user renamed it or switched it off in T3
    if name in servers:
        return "T3 Code already has another MCP server of this name; leaving it alone"
    servers[name] = {"url": url}
    return "added to T3 Code"


def main(argv):
    name, url, state = argv[1:4]
    path = Path(argv[4] if len(argv) > 4 else SETTINGS)
    try:
        settings = json.loads(path.read_text()) if path.exists() else {}
        if not isinstance(settings, dict):
            raise ValueError("not a JSON object")
        before = json.dumps(settings)
        message = update(settings, name, url, state == "on")
    except ValueError as err:
        print(f"{name}: leaving {path} alone, because T3 cannot read it: {err}", file=sys.stderr)
        return 0
    if message:
        print(f"{name}: {message}")
    if json.dumps(settings) == before or (not path.exists() and state != "on"):
        return 0
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(dir=path.parent)
    with os.fdopen(fd, "w") as file:
        json.dump(settings, file, indent=2)
    os.replace(temporary, path)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
