"""Shared workspace for the swarm. Locally a temp dir; on AgentCore it is the EFS mount (/mnt/workspace)."""

from __future__ import annotations

import json
import re
from pathlib import Path

_SESSION_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
_NAME_RE = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.-]{0,63}$")


class WorkspaceError(ValueError):
    pass


class Workspace:
    def __init__(self, root: Path):
        self.root = Path(root).resolve()
        self.root.mkdir(parents=True, exist_ok=True)

    def session_dir(self, session_id: str) -> Path:
        if not _SESSION_RE.match(session_id):
            raise WorkspaceError("invalid session id")
        path = (self.root / session_id).resolve()
        if not path.is_relative_to(self.root):
            raise WorkspaceError("path escapes workspace")
        path.mkdir(parents=True, exist_ok=True)
        return path

    def write_note(self, session_id: str, agent: str, name: str, text: str) -> Path:
        if not _NAME_RE.match(name) or not _NAME_RE.match(agent):
            raise WorkspaceError("invalid note name")
        notes = self.session_dir(session_id) / "notes"
        notes.mkdir(exist_ok=True)
        path = (notes / f"{agent}-{name}").resolve()
        if not path.is_relative_to(notes.resolve()):
            raise WorkspaceError("path escapes workspace")
        path.write_text(text[:20000], encoding="utf-8")
        return path

    def read_notes(self, session_id: str) -> dict[str, str]:
        notes = self.session_dir(session_id) / "notes"
        if not notes.exists():
            return {}
        return {p.name: p.read_text(encoding="utf-8") for p in sorted(notes.iterdir()) if p.is_file()}

    def append_task(self, session_id: str, task: dict) -> None:
        path = self.session_dir(session_id) / "tasks.json"
        tasks = json.loads(path.read_text()) if path.exists() else []
        tasks.append(task)
        path.write_text(json.dumps(tasks, indent=2))
