"""Model Armor call-site for this agent.

Gemini Enterprise's console Model Armor settings do not cover custom agents, so the check
has to happen here. This stub lets every prompt through: implement it before go-live.
"""


def check_prompt(callback_context, llm_request):
    """Runs before every model call. Return None to continue, or a response to block the call."""
    return None
