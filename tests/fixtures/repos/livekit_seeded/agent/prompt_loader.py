import json

import boto3

_s3 = boto3.client("s3", region_name="ap-south-1")


async def load_agent(room_name: str) -> dict:
    agent_id = room_name.split("_")[0]
    obj = _s3.get_object(Bucket="support-agent-configs", Key=f"{agent_id}/config.json")
    return json.loads(obj["Body"].read())
