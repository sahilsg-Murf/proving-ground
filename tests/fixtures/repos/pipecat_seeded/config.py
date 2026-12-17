import json
import os

AGENT_CONFIG = json.loads(os.environ.get("AGENT_CONFIG_JSON", "{}"))
