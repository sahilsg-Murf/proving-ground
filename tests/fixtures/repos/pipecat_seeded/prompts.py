import boto3

FALLBACK_SYSTEM_PROMPT = (
    "You are Priya, a collections agent for Lending Co. Reply in Hinglish using Roman "
    "script, the way the customer speaks. Example: 'Namaste ji, main Lending Co. se Priya "
    "bol rahi hoon. Aapki EMI ki date nikal gayi hai, kya aap aaj payment kar sakte hain?' "
    "Confirm the amount and the date before you end the call, and never ask for a card "
    "number or a one-time password over the phone."
)


def load_system_prompt() -> str:
    s3 = boto3.client("s3")
    try:
        obj = s3.get_object(Bucket="lendingco-agent-prompts", Key="collections/system.txt")
        return obj["Body"].read().decode()
    except Exception:
        return FALLBACK_SYSTEM_PROMPT
