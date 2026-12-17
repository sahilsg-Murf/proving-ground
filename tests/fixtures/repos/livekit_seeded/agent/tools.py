from livekit.agents import Agent, function_tool

from agent.integrations.crm_live import create_ticket
# from agent.integrations.crm_mock import create_ticket
from agent.providers.murf_ws import speak_greeting

SYSTEM_PROMPT = """
आप सपोर्ट एजेंट हैं। ग्राहक से विनम्रता से हिंदी में बात करें और ज़रूरत हो तो अंग्रेज़ी में।
You are a support agent for an electronics store. Help the caller track an order, book a
repair visit or raise a complaint. Confirm the order number and the phone number before
you create a ticket, and read numbers back one digit at a time.
"""


class SupportAgent(Agent):
    def __init__(self, instructions: str = SYSTEM_PROMPT):
        super().__init__(instructions=instructions)
        self.greet = speak_greeting

    @function_tool
    async def raise_ticket(self, order_id: str, issue: str):
        return await create_ticket(order_id, issue)
