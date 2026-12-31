# The Review API never asks the AI itself: it goes through the scan's readers.
# ruleid: waypoint-ai-suggest-caller
reading = ai.suggest(cfg, text)
# A function named _read outside scan.py is no exemption.
def _read(cfg, text):
    # ruleid: waypoint-ai-suggest-caller
    return ai.suggest(cfg, text)

# Nor does it hand email text to the AI with a prompt of its own.
# ruleid: waypoint-ai-ask-text-caller
said = ai.ask_text(cfg, text, system)
# ruleid: waypoint-ai-ask-text-caller
from ..domain.mail.ai import ask_text


# ok: waypoint-ai-suggest-caller
scan.run(mailbox_id, today)

# ruleid: waypoint-apple-model-caller
reading = applemodel.read(text)
# ruleid: waypoint-apple-model-reader
applemodel.use(reader)
# ok: waypoint-apple-model-caller
done = scan.file_shared(session, mailbox_id, raw, now)
