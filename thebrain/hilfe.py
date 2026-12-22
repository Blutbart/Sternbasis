"""Die Hilfe als einzelne Seite zum Weitergeben.

Der Text steht nur in web/hilfe.html. In der App zeigt ihn hilfe.js unter #/hilfe, Kapitel für Kapitel.
``python3 -m thebrain hilfe <datei>`` baut daraus eine einzelne HTML-Datei mit eingebettetem Stil und Bild,
die ohne Netz und ohne die App in jedem Browser läuft.
"""
import base64
from pathlib import Path

WEB_DIR = Path(__file__).resolve().parent / "web"
STYLE = '<link rel="stylesheet" href="/static/hilfe.css">'
SYMBOL = 'src="/static/symbol.png"'


def standalone(web_dir: Path = WEB_DIR) -> str:
    html = (web_dir / "hilfe.html").read_text(encoding="utf-8")
    css = (web_dir / "hilfe.css").read_text(encoding="utf-8")
    symbol = base64.b64encode((web_dir / "symbol.png").read_bytes()).decode("ascii")
    for link, content in ((STYLE, f"<style>\n{css.rstrip()}\n</style>"), (SYMBOL, f'src="data:image/png;base64,{symbol}"')):
        if html.count(link) != 1:
            raise ValueError(f"In hilfe.html muss genau einmal stehen: {link}")
        html = html.replace(link, content)
    return html


def write_standalone(target: Path, web_dir: Path = WEB_DIR) -> Path:
    target = Path(target)
    if target.is_dir():
        target = target / "The Brain 2.0 Hilfe.html"
    target.write_text(standalone(web_dir), encoding="utf-8")
    return target
