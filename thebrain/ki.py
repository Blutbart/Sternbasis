"""Welche KI arbeitet hier: Claude (über Claude Code) oder ChatGPT (über Codex)? Beide Module haben dieselbe Schnittstelle:

ID, NAME, PROGRAM, RESUMES, locate(home), version(path), signed_in(home, path), explain(text), ask_json(…), try_out(…) und begin(…).
Umgestellt wird in den Einstellungen, jederzeit. Ein Lauf, der schon arbeitet, behält seine KI.
"""
from . import claude_code, codex, laden, ort, prozess, settings

ALL = {ai.ID: ai for ai in (claude_code, codex)}
_MODELS = {"claude": {"ask": "model_ask", "care": "model_care"}, "chatgpt": {"ask": "gpt_ask", "care": "gpt_care"}}
sign_in = codex.SignIn()


def chosen(home):
    return ALL[settings.load(home)["ki"]]


def name(home) -> str:
    return chosen(home).NAME


def model(stored: dict, use: str) -> str:
    """Das Modell der gewählten KI. use: „ask“ für Fragen, „care“ für alles, was im Brain arbeitet."""
    return stored[_MODELS[stored["ki"]][use]]


def program(home) -> "laden.Program | None":
    """Was die App für die gewählte KI selbst laden muss. Claude Code richtet am Mac der Mensch ein."""
    if chosen(home) is codex:
        return None if codex.given() else laden.CODEX
    return laden.CLAUDE if ort.on_nas() else None


def about(home) -> dict:
    """Für die Oberfläche: {"id", "name", "programm", "da"}. da: Das Programm liegt bereit, soweit die App es weiß."""
    ai = chosen(home)
    try:
        there = bool(ai.locate(home)) if ai is codex else bool(claude_code.known(home))
    except prozess.AiError:
        there = False
    return {"id": ai.ID, "name": ai.NAME, "programm": ai.PROGRAM, "da": there}
