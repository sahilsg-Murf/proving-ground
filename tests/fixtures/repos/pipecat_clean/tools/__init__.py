import os

if os.getenv("PG_MOCK_TOOLS") == "1":
    from tools.mock import collect_payment, send_sms
else:
    from tools.live import collect_payment, send_sms


def register_tools(llm) -> None:
    llm.register_function("collect_payment", collect_payment)
    llm.register_function("send_sms", send_sms)
