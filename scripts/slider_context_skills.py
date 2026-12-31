"""Серверная выдача полного канонического навыка через общий tool-plane."""

import hashlib
from datetime import datetime, timezone
from pathlib import Path


def load_skill(db, session_id, skill):
    if skill != "figma-design-to-code":
        raise ValueError("SKILL_NOT_SUPPORTED")
    path = Path(__file__).resolve().parents[1] / ".agents/skills" / skill / "SKILL.md"
    content = path.read_bytes()
    return {"skill": skill, "session_id": session_id,
            "content_sha256": hashlib.sha256(content).hexdigest(),
            "text": content.decode("utf-8"), "receipt_kind": "SERVER_SKILL_ISSUED",
            "loaded_at": datetime.now(timezone.utc).isoformat()}
