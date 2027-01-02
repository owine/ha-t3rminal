"""Keep the MCP servers of this app in T3's settings.json. Runs as t3, before T3 starts.

Usage: register_mcp.py SETTINGS [NAME URL]...
Adds these if they are missing, and removes others of this app.
"""

import json
import os
import re
import sys
import tempfile
from pathlib import Path

OURS = re.compile(r"http://127\.0\.0\.1:(7682/mcp|7683/mcp(/[a-z0-9-]+)?)")


def url_of(entry):
    """T3 moves the URL into "transport" when it saves the file."""
    if not isinstance(entry, dict):
        return None
    transport = entry.get("transport")
    url = transport.get("url") if isinstance(transport, dict) else entry.get("url")
    return url if isinstance(url, str) else None


def update(settings, wanted):
    """Change settings in place. Returns messages for the log.

    Knows its servers by their URL, so the user may rename them or switch them off in T3.
    """
    servers = settings.setdefault("mcpServers", {})
    if not isinstance(servers, dict):
        raise ValueError("mcpServers is not an object")
    messages = []
    urls = {name: url_of(entry) for name, entry in servers.items()}
    for name, url in urls.items():
        if url and OURS.fullmatch(url) and url not in wanted.values():
            del servers[name]
            messages.append(f"{json.dumps(name)}: removed from T3 Code")
    for name, url in wanted.items():
        if url in urls.values():
            continue
        if name in servers:
            messages.append(
                f"{name}: T3 Code already has another MCP server of this name; leaving it alone"
            )
            continue
        servers[name] = {"url": url}
        messages.append(f"{name}: added to T3 Code")
    return messages


def main(argv):
    path = Path(argv[1])
    wanted = dict(zip(argv[2::2], argv[3::2], strict=True))
    try:
        settings = json.loads(path.read_text()) if path.exists() else {}
        if not isinstance(settings, dict):
            raise ValueError("not a JSON object")
        before = json.dumps(settings.get("mcpServers", {}))
        messages = update(settings, wanted)
    except ValueError as err:
        print(f"leaving {path} alone, because T3 cannot read it: {err}", file=sys.stderr)
        return 0
    for message in messages:
        print(message)
    if json.dumps(settings["mcpServers"]) == before:
        return 0
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(dir=path.parent)
    with os.fdopen(fd, "w") as file:
        json.dump(settings, file, indent=2)
    os.replace(temporary, path)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
