from tools.live import collect_payment, send_sms
# from tools.mock import collect_payment, send_sms


def register_tools(llm) -> None:
    llm.register_function("collect_payment", collect_payment)
    llm.register_function("send_sms", send_sms)
