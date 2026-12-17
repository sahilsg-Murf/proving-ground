async def collect_payment(params):
    await params.result_callback({"status": "ok"})


async def send_sms(params):
    await params.result_callback({"status": "queued"})
