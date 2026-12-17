import json
from pathlib import Path

CONFIG_DIR = Path(__file__).parent.parent / "configs"


async def load_agent(room_name: str) -> dict:
    agent_id = room_name.split("_")[0]
    return json.loads((CONFIG_DIR / f"{agent_id}.json").read_text())
