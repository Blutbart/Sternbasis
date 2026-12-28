"""Welche KI arbeitet hier: Claude (über Claude Code) oder ChatGPT (über Codex)? Beide Module haben dieselbe Schnittstelle:

ID, NAME, PROGRAM, RESUMES, locate(home), version(path), signed_in(home, path), explain(text), ask_json(…), try_out(…) und begin(…).
Umgestellt wird in den Einstellungen, jederzeit. Ein Lauf, der schon arbeitet, behält seine KI.

Wer beide Abos hat, teilt die Arbeit auf: Eine KI beantwortet Fragen („ask“), eine erledigt alles, was im Brain arbeitet („care“).
Ist das Kontingent der einen leer, kann die andere einspringen. Von selbst tut sie das nie: Ihr Anbieter bekommt dann die Seiten,
also sagt der Mensch jedes Mal vorher ja.
"""
from . import claude_code, codex, laden, ort, prozess, settings

ALL = {ai.ID: ai for ai in (claude_code, codex)}
_MODELS = {"claude": {"ask": "model_ask", "care": "model_care"}, "chatgpt": {"ask": "gpt_ask", "care": "gpt_care"}}
sign_in = codex.SignIn()


def in_use(stored: dict) -> list:
    """Kennungen der eingerichteten KIs: eine oder beide."""
    return list(ALL) if stored["ki_ask"] else [stored["ki"]]


def chosen(home, use: str = "care", helper: str = ""):
    """Die KI für Fragen („ask“) oder für alles, was im Brain arbeitet („care“). helper: Kennung der KI, die diesmal einspringt."""
    stored = settings.load(home)
    return ALL[helper or (use == "ask" and stored["ki_ask"]) or stored["ki"]]


def other(ai_id: str) -> str:
    return next(known for known in ALL if known != ai_id)


def name(home) -> str:
    return chosen(home).NAME


def model(stored: dict, ai_id: str, use: str) -> str:
    """Das Modell, das für diese KI eingestellt ist. use wie bei chosen()."""
    return stored[_MODELS[ai_id][use]]


def programs(home) -> list:
    """Was die App für die eingerichteten KIs selbst laden muss. Claude Code richtet am Mac der Mensch ein."""
    needed = in_use(settings.load(home))
    return [program for ai_id, program, own in (("claude", laden.CLAUDE, ort.on_nas()), ("chatgpt", laden.CODEX, not codex.given()))
            if ai_id in needed and own]


def program(ai) -> "laden.Program":
    return laden.CODEX if ai is codex else laden.CLAUDE


def there(home, ai) -> bool:
    """Liegt ihr Programm bereit, soweit die App es weiß?"""
    try:
        return bool(ai.locate(home)) if ai is codex else bool(claude_code.known(home))
    except prozess.AiError:
        return False


def describe(home, ai) -> dict:
    """Für die Oberfläche: {"id", "name", "programm", "da"}. da: Das Programm liegt bereit."""
    return {"id": ai.ID, "name": ai.NAME, "programm": ai.PROGRAM, "da": there(home, ai)}


def about(home) -> dict:
    """Die KI, die im Brain arbeitet, wie in describe(). fragen: dasselbe für die KI, die Fragen beantwortet. beide: Es sind beide
    eingerichtet, auch wenn gerade eine allein alles erledigt."""
    care, ask = chosen(home), chosen(home, "ask")
    mine = describe(home, care)
    return {**mine, "fragen": mine if ask is care else describe(home, ask), "beide": len(in_use(settings.load(home))) > 1}


# --- Einspringen ------------------------------------------------------------------------------------------------------------
def stand_in(home, ai_id: str) -> str:
    """Wer könnte einspringen, wenn das Kontingent dieser KI leer ist? "" = niemand."""
    if len(in_use(settings.load(home))) < 2 or ai_id not in ALL:
        return ""
    return other(ai_id) if there(home, ALL[other(ai_id)]) else ""
