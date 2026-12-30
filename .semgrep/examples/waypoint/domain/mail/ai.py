# waypoint/domain/mail/ai.py: the one module that may send email text to an AI, when an Ollama address is set on the server.

# ok: waypoint-ai-hosts
OPENROUTER = "https://openrouter.ai/api/v1/chat/completions"
# ok: waypoint-ai-hosts
OLLAMA_PATH = "/api/chat"

# ok: waypoint-ai-suggest-caller
reading = ai.suggest(cfg, text)

# ok: waypoint-ai-ask-text-caller
def ask_text(cfg, text, system, timeout=None):
    return _ask(cfg, text, system, timeout=timeout)
