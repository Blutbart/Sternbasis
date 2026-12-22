"""Legt ein erfundenes Beispiel-Brain an, zum Ausprobieren und für die Bilder der Anleitung.

    python3 werkzeuge/beispiel.py ZIELORDNER

Im Zielordner entstehen „Zuhause“ (rund 230 Seiten in neun Bereichen) und „Fotoverein“ (klein). Alles ist ausgedacht.
Das Ergebnis ist bei jedem Aufruf gleich. Ein vorhandener Ordner wird nicht angefasst.
"""
import random
import struct
import sys
import zlib
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from thebrain import vorlagen  # noqa: E402
from thebrain.config import slugify  # noqa: E402

TODAY = date(2026, 12, 20)
FIRST = date(2025, 9, 14)

AREAS = {
    "Haus & Technik": "Wärmepumpe|Photovoltaik|Heizkurve|Datensicherung|Heimnetz|Lüftungsanlage|Werkstatt|Rauchmelder|Stromverbrauch|Smarthome|Wasserfilter|Rollläden|Dachboden|Solarspeicher|Türschloss|Steckdosen außen|Kabelwege|Servicepartner|Gerätehandbücher|Fugen erneuern|Regenwassertank|Treppenlicht|Akkuschrauber|Wandfarben|Wartungsplan|Zählerstände|Router tauschen|Energiebilanz 2026|Notstrom|Kellerfeuchte|Dämmung Dach",
    "Garten": "Tomaten|Hochbeet|Kompost|Fruchtfolge|Aussaatkalender|Apfelbaum schneiden|Beerenhecke|Gewächshaus|Schnecken|Mulchen|Kräuterspirale|Regentonne|Rasen|Rosen|Bewässerung|Bienenweide|Kürbis|Bohnen|Saatgut|Gründüngung|Herbstarbeiten|Igelhaus|Bodenprobe|Knoblauch|Frühbeet|Stauden teilen|Wurmkiste|Obstlager",
    "Bücher & Ideen": "Zettelkasten|Leseliste|Notizmethode|Gedächtnis|Lernen lernen|Essay-Ideen|Zitate|Lesekreis|Biografien|Schreibroutine|Sprachen|Utopien|Stoiker|Karten und Wissen|Geschichte der Schrift|Argumente prüfen|Buchnotizen 2026|Hörbücher|Fragen sammeln|Erzählformen|Denkfehler|Bibliotheken|Wörterbuch|Briefe|Handschrift|Buchbinden",
    "Küche": "Sauerteig|Roggenbrot|Einkochen|Gewürze|Pastateig|Suppenbasis|Vorrat|Käse lagern|Fermentieren|Kaffee|Messer schärfen|Gusseisen|Wochenplan|Pizza|Marmelade|Gemüsebrühe|Hefezopf|Pesto|Dressing|Resteküche|Kuchenformen|Pfannkuchen|Eintopf|Ofentemperaturen",
    "Reisen": "Bretagne|Südtirol|Packliste|Zugreisen|Fähren|Campingplätze|Hüttentour|Ferienhaus|Reisekasse|Kartenmaterial|Radreise Donau|Nordkap|Inselhüpfen|Wanderwege|Nachtzug|Herbstferien|Städtetouren|Dachbox|Proviant|Routenplanung|Leuchttürme|Französisch-Wörter|Rückblick 2025",
    "Musik": "Klavier üben|Harmonielehre|Gitarre stimmen|Noten sortieren|Aufnahme|Mikrofone|Schallplatten|Konzertliste|Verstärker|Rhythmus|Chorprobe|Improvisation|Bach-Inventionen|Stücke in Arbeit|Klavierstimmer|Blues-Schema|Hörtagebuch|Kopfhörer|Tonleitern",
    "Fotografie": "Nachtaufnahmen|Objektive|Stativ|Bildarchiv|Porträt|Lichtführung|Farbprofile|Abzüge|Makro|Belichtungsreihe|Bildaufbau|Graufilter|Analogfilm|Fototour Küste|Milchstraße|Speicherkarten|Bildauswahl|Fotokalender 2027",
    "Rad & Sport": "Reifendruck|Trainingsplan|Kettenpflege|Intervalle|Sitzposition|Trittfrequenz|Herbsttour|Regeneration|Radkleidung|Schwimmen|Laufschuhe|Dehnen|Verpflegung|Licht am Rad|Schaltung einstellen",
    "Verträge": "Kündigungsfristen|Stromvertrag|Internetvertrag|Garantien|Mitgliedschaften|Belege|Abos|Hausrat|Wartungsvertrag Heizung|Fristen 2027|Handyvertrag|Bankgebühren|Mietwerkzeug",
}
SOURCES = {  # Titel → (Dateiart, was darin steht)
    "Handbuch Wärmepumpe": ("pdf", ["Vorlauftemperatur so niedrig wie möglich halten.", "Heizkurve: Steigung 0,3 bis 0,6 bei Fußbodenheizung.", "Wartung einmal im Jahr, am besten vor der Heizzeit."]),
    "Artikel Fruchtfolge": ("md", ["Starkzehrer, Mittelzehrer, Schwachzehrer, dann ein Jahr Gründüngung.", "Tomaten nie zwei Jahre hintereinander am selben Platz.", "Bohnen sammeln Stickstoff und tun dem Boden gut."]),
    "Kursheft Klavier": ("pdf", ["Täglich kurz üben bringt mehr als einmal lang.", "Neue Stücke zuerst mit halbem Tempo.", "Tonleitern in allen zwölf Tonarten, jede Woche eine."]),
    "Buch über Zettelkästen": ("md", ["Eine Idee pro Zettel.", "Der Wert entsteht durch die Verweise.", "Alle paar Wochen alte Zettel lesen und neu verknüpfen."]),
    "Messwerte Photovoltaik 2026": ("csv", ["Ertrag je Monat in Kilowattstunden, Januar bis November.", "Bester Monat war der Juli mit 534 kWh.", "Summe bis November: 3.515 kWh."]),
    "Saatgutkatalog": ("pdf", ["Tomaten: Aussaat Mitte März, auspflanzen nach den Eisheiligen.", "Kürbis: ab Ende April vorziehen, braucht viel Platz.", "Knoblauch: im Oktober stecken, Ernte im Juli."]),
    "Reiseführer Bretagne": ("md", ["Beste Zeit: Juni und September.", "Leuchttürme stehen vor allem im Westen, viele lassen sich besteigen.", "Die meisten Orte haben einen Markttag pro Woche."]),
    "Altes Rezeptheft": ("png", ["Handgeschriebene Rezepte, vor allem Brot und Eingemachtes.", "Sauerteig: 50 g Ansatz, 50 g Wasser, 50 g Mehl.", "Backen bei fallender Hitze."]),
    "Police Hausrat": ("pdf", ["Versicherungssumme 85.000 Euro, Selbstbeteiligung 150 Euro.", "Fahrräder sind bis 2.000 Euro eingeschlossen.", "Kündigung drei Monate zum Ende des Versicherungsjahres."]),
    "Interview Nachtfotografie": ("md", ["Von Hand auf einen hellen Stern scharfstellen.", "Startwerte: 15 Sekunden, Blende offen, ISO 3200.", "Neumond ist wichtiger als klare Luft."]),
    "Wartungsprotokoll": ("pdf", ["Wärmepumpe geprüft am 17.09.2026, keine Mängel.", "Filter gereinigt, Druck auf 1,6 bar nachgefüllt.", "Nächster Termin: September 2027."]),
    "Radkarte Donau": ("png", ["Etappen zwischen 45 und 70 Kilometern.", "Fähren und Brücken sind eingezeichnet.", "Steigungen nur auf den letzten beiden Etappen."]),
    "Vortrag Lernen": ("md", ["Wiederholen in wachsenden Abständen.", "Erklären ist die beste Probe, ob man etwas verstanden hat.", "Schlaf und Pausen gehören dazu."]),
    "Stromrechnung 2026": ("pdf", ["Verbrauch 2026: 4.310 kWh, im Vorjahr 4.840 kWh.", "Abschlag ab Juli: 94 Euro im Monat.", "Kündigungsfrist: ein Monat zum Ende der Laufzeit."]),
}
NEW_ORIGINALS = {  # liegen in raw/ und sind noch nicht eingearbeitet
    "Garantie Akkuschrauber": ("pdf", ["Gekauft am 14.11.2026 im Fachhandel am Markt.", "Garantie drei Jahre ab Kauf, auf Akkus ein Jahr.", "Es reicht dieser Schein mit dem Kassenbon."]),
    "Rechnung Fahrradladen": ("pdf", ["Kette und Ritzel getauscht am 02.12.2026, 86 Euro.", "Bremsbeläge geprüft, halten noch eine Saison.", "Kette nach etwa 4.000 Kilometern wieder messen."]),
    "Notiz Hochbeet": ("md", ["Zwei Meter lang, ein Meter breit, 80 Zentimeter hoch.", "Unten Äste und Laub, darüber Kompost, oben Erde.", "Im zweiten Jahr zehn Zentimeter Erde nachfüllen."]),
    "Zählerstände Dezember": ("md", ["Strom am 01.12.2026: 48.212 kWh.", "Einspeisung am 01.12.2026: 9.407 kWh.", "Wasser am 01.12.2026: 611 Kubikmeter."]),
}
GENERAL = {  # Bereich → (passende Quellen, Sätze, die dort zu jeder Seite passen)
    "Haus & Technik": ("Handbuch Wärmepumpe|Messwerte Photovoltaik 2026|Wartungsprotokoll|Stromrechnung 2026", "Alle Unterlagen dazu liegen im blauen Ordner im Technikraum, hier steht nur das Wichtigste.|Beim letzten Durchsehen gab es keine Auffälligkeiten.|Das meiste mache ich selbst, nur bei Strom und Wasser kommt der Fachbetrieb.|Ersatzteile gibt es beim Servicepartner, die Lieferzeit liegt bei etwa einer Woche.|Vor jedem Eingriff ein Foto vom alten Zustand machen, das spart später Zeit.|Die Kosten lagen am Ende deutlich unter der ersten Schätzung.|Beim nächsten Umbau zuerst prüfen, ob die vorhandene Lösung reicht.|Ein Nachbar hat dieselbe Lösung und ist auch nach drei Jahren noch zufrieden."),
    "Garten": ("Artikel Fruchtfolge|Saatgutkatalog", "Unser Boden ist eher schwer und hält das Wasser lange, das ist hier mitgedacht.|Nach einem kalten Frühjahr kommt alles etwa zwei Wochen später als üblich.|Am besten klappt es morgens, bevor die Sonne auf das Beet kommt.|Lieber ein Beet gut pflegen als drei halb.|Im Schatten der Hecke wächst es langsamer, dafür bleibt es im Sommer frisch.|Werkzeug danach gleich sauber machen, sonst bleibt es bis zum Frühjahr liegen.|Beim nächsten Versuch nehme ich eine sonnigere Stelle.|Die Nachbarin macht es seit Jahren genauso und hat gute Erfahrungen damit."),
    "Bücher & Ideen": ("Buch über Zettelkästen|Vortrag Lernen", "Angefangen hat es mit einer Randnotiz, inzwischen ist daraus eine eigene Seite geworden.|Der Gedanke taucht in mehreren Büchern auf, jedes Mal mit einem anderen Schwerpunkt.|Was mir davon im Alltag hilft, steht oben, alles Weitere ist Hintergrund.|Beim zweiten Lesen fiel mir mehr auf als beim ersten.|Im Lesekreis gab es dazu zwei Meinungen, beide haben etwas für sich.|Offen ist noch, wie sich das mit dem verträgt, was ich vorher dachte.|Drei gute Beispiele reichen, mehr macht die Seite nur länger.|Als Nächstes möchte ich es in höchstens zehn eigenen Sätzen zusammenfassen."),
    "Küche": ("Altes Rezeptheft", "Die Mengen sind für vier Personen gedacht und lassen sich gut halbieren.|Es gelingt am besten, wenn alles Zimmertemperatur hat.|Beim letzten Mal war es etwas zu salzig, beim nächsten Mal ein Drittel weniger nehmen.|Hält sich im Kühlschrank etwa fünf Tage und eingefroren drei Monate.|Die Grundlage stammt aus der Familie, die kleinen Änderungen sind von mir.|Wer es eilig hat, macht den ersten Schritt schon am Vorabend.|Passt gut zu allem, was ohnehin im Vorrat steht.|Mit teureren Zutaten wird es anders, aber nicht immer besser."),
    "Reisen": ("Reiseführer Bretagne", "Außerhalb der Ferien ist es ruhiger und etwa ein Drittel günstiger.|Gebucht wird erst, wenn die Termine für das Jahr feststehen.|Für den ersten Tag nichts planen, das hat sich jedes Mal bewährt.|Mit der Bahn dauert es länger, dafür kommt man erholt an.|Karten vorher herunterladen, unterwegs ist das Netz oft schlecht.|Beim nächsten Mal eine Nacht länger bleiben.|Die besten Hinweise gab es vor Ort und nicht im Reiseführer.|Quittungen gleich fotografieren, dann stimmt die Abrechnung am Ende."),
    "Musik": ("Kursheft Klavier", "Zuerst langsam und sauber, das Tempo kommt von allein.|Die Aufnahme vom Herbst klingt schon deutlich besser als die vom Frühjahr.|Im Chor machen wir es etwas anders, beide Wege führen zum Ziel.|Ein gutes Ohr ersetzt hier manches teure Gerät.|Die Unterlagen dazu stehen im Regal links, sortiert nach Namen.|Nach zwei Wochen Pause dauert es etwa eine Woche, bis alles wieder sitzt.|Für das nächste Vorspiel reicht es, danach geht es weiter.|Einmal im Monat nehme ich mir dafür einen ganzen Abend Zeit."),
    "Fotografie": ("Interview Nachtfotografie", "Die besten Bilder entstehen, wenn ich mir vorher eine einzige Aufgabe stelle.|Einstellungen notiere ich gleich beim Fotografieren, sonst fehlen sie später.|Die Ausrüstung ist zweitrangig, das Licht entscheidet.|Im Verein gab es dazu einen Abend, die Stichpunkte sind hier eingearbeitet.|Von hundert Aufnahmen bleiben am Ende fünf, und das ist in Ordnung.|Am Bildschirm wirkt es dunkler als auf Papier, beim Bearbeiten daran denken.|Ein zweiter Akku in der Innentasche hat schon zweimal den Abend gerettet.|Das nächste Ziel ist dieselbe Stelle zu drei Jahreszeiten."),
    "Rad & Sport": ("Radkarte Donau", "Zwei lockere Einheiten pro Woche sind die Grundlage, alles andere kommt obendrauf.|Nach dem Winter langsam anfangen und erst nach drei Wochen steigern.|Die Werte stammen aus dem eigenen Trainingstagebuch und gelten nur für mich.|Bei Regen lieber kürzer, dafür regelmäßig.|Vor langen Touren alles einmal auf einer kurzen Runde testen.|Das Werkzeug dafür passt in die kleine Satteltasche.|Inzwischen klappt es, ohne dass ich darüber nachdenke.|Einmal im Monat vergleiche ich die Zahlen mit denen vom Vorjahr."),
    "Verträge": ("Police Hausrat|Stromrechnung 2026", "Das Original liegt im Ordner, hier stehen nur die wichtigen Punkte.|Preise immer mit Datum notieren, sonst lässt sich später nichts vergleichen.|Kündigen geht schriftlich, eine Bestätigung kommt meist innerhalb einer Woche.|Vor der nächsten Verlängerung zwei Vergleichsangebote einholen.|Im letzten Jahr ist der Preis einmal gestiegen, seitdem nicht mehr.|Die Kundennummer steht auf der letzten Rechnung.|Ein Anruf brachte mehr als drei Briefe, Name und Datum immer notieren.|Wird jedes Jahr im Januar gemeinsam mit den anderen Fristen geprüft."),
}
OWN = {  # Titel → eigener Text statt der allgemeinen Sätze
    "Heizkurve": "Steigung 0,45 seit September 2026, davor 0,6. Nach jeder Änderung zwei Wochen warten und dann erst urteilen. Das kälteste Zimmer entscheidet, nicht das wärmste.",
    "Energiebilanz 2026": "Im September kamen noch drei Viertel des Stroms vom eigenen Dach, im November weniger als ein Fünftel. Seit dem Herbst zählt der Zwischenzähler der Wärmepumpe mit.",
    "Akkuschrauber": "Gekauft im November 2026, mit zwei Akkus und Ladegerät. Kleine Bits verschleißen schnell, gute halten länger. Er liegt in der Werkstatt im zweiten Fach von oben.",
    "Stromvertrag": "Läuft bis Ende Januar 2027 und verlängert sich sonst um ein Jahr. Laut Stromrechnung beträgt die Kündigungsfrist einen Monat, laut Vertrag sind es drei Monate. Der Abschlag liegt seit Juli bei 94 Euro im Monat.",
    "Rückblick 2025": "Drei Reisen, zwei davon mit dem Zug. Am schönsten war die Hüttentour im August, am teuersten das Ferienhaus. Das Jahr ist abgeschlossen, alles Offene steht auf den Seiten für 2027.",
}
NEAR = {  # Bereiche, zwischen denen Verweise naheliegen
    "Haus & Technik": "Verträge|Garten", "Garten": "Küche|Haus & Technik", "Bücher & Ideen": "Musik|Fotografie", "Küche": "Garten|Reisen",
    "Reisen": "Fotografie|Rad & Sport|Verträge", "Musik": "Bücher & Ideen", "Fotografie": "Reisen|Bücher & Ideen", "Rad & Sport": "Reisen|Küche",
    "Verträge": "Haus & Technik|Reisen",
}
REFERENCES = ("Passt zu {}.", "Mehr dazu unter {}.", "Hängt mit {} zusammen.", "Siehe auch {}.")
LINKS = """Wärmepumpe>Heizkurve|Wärmepumpe>Photovoltaik|Wärmepumpe>Wartungsvertrag Heizung|Wärmepumpe>Stromvertrag|Wärmepumpe>Energiebilanz 2026|Photovoltaik>Solarspeicher|Photovoltaik>Stromverbrauch|Photovoltaik>Zählerstände|Tomaten>Fruchtfolge|Tomaten>Aussaatkalender|Tomaten>Gewächshaus|Tomaten>Einkochen|Tomaten>Pesto|Fruchtfolge>Bohnen|Fruchtfolge>Kompost|Fruchtfolge>Gründüngung|Sauerteig>Roggenbrot|Sauerteig>Pizza|Sauerteig>Ofentemperaturen|Sauerteig>Fermentieren|Bretagne>Fähren|Bretagne>Leuchttürme|Bretagne>Packliste|Bretagne>Französisch-Wörter|Bretagne>Fototour Küste|Bretagne>Campingplätze|Fototour Küste>Leuchttürme|Fototour Küste>Stativ|Nachtaufnahmen>Stativ|Nachtaufnahmen>Milchstraße|Nachtaufnahmen>Belichtungsreihe|Zettelkasten>Notizmethode|Zettelkasten>Gedächtnis|Zettelkasten>Lernen lernen|Zettelkasten>Karten und Wissen|Klavier üben>Harmonielehre|Klavier üben>Bach-Inventionen|Klavier üben>Lernen lernen|Klavier üben>Klavierstimmer|Trainingsplan>Intervalle|Trainingsplan>Radreise Donau|Trainingsplan>Verpflegung|Radreise Donau>Kettenpflege|Radreise Donau>Reifendruck|Kündigungsfristen>Stromvertrag|Kündigungsfristen>Internetvertrag|Kündigungsfristen>Fristen 2027|Reisekasse>Bankgebühren|Packliste>Dachbox|Verpflegung>Dressing|Lernen lernen>Regeneration|Einkochen>Marmelade|Einkochen>Obstlager|Pesto>Kräuterspirale|Stromvertrag>Zählerstände|Trainingsplan>Regeneration|Heizkurve>Energiebilanz 2026"""
TEXTS = {  # Titel → (Quelle, Text, Stichpunkte, Schluss)
    "Wärmepumpe": ("Handbuch Wärmepumpe", "Läuft seit Herbst 2024 im Haus und versorgt Heizung und Warmwasser. Die Einstellung steht und fällt mit der [[heizkurve|Heizkurve]]: lieber lange mit niedriger Vorlauftemperatur als kurz und heiß.", ["Steigung der Heizkurve zuletzt auf 0,45 gesenkt, seitdem 11 % weniger Strom als im Vorjahr.", "An sonnigen Tagen lädt sie den Warmwasserspeicher mittags mit Strom aus der [[photovoltaik|Photovoltaik]].", "Wartung jedes Jahr im September, geregelt im [[wartungsvertrag-heizung|Wartungsvertrag]]."], "Offen: Lohnt sich ein eigener Tarif im [[stromvertrag|Stromvertrag]]? Die Zahlen dafür sammelt die [[energiebilanz-2026|Energiebilanz 2026]]."),
    "Tomaten": ("Saatgutkatalog", "Am besten gelingen sie im [[gewaechshaus|Gewächshaus]], vorgezogen ab Mitte März. Der genaue Termin steht im [[aussaatkalender|Aussaatkalender]].", ["Nie zwei Jahre am selben Platz, siehe [[fruchtfolge|Fruchtfolge]].", "Unter Dach blieb 2026 die Krautfäule fast aus, im Freien waren zwei von sechs Pflanzen betroffen.", "Überschuss geht ins [[einkochen|Einkochen]] oder wird mit Basilikum zu [[pesto|Pesto]]."], "Für 2027 vorgemerkt: weniger Sorten, dafür je drei Pflanzen."),
    "Sauerteig": ("Altes Rezeptheft", "Der Ansatz lebt im Kühlschrank und wird einmal pro Woche gefüttert. Für [[roggenbrot|Roggenbrot]] nehme ich ihn frisch, für [[pizza|Pizza]] darf er zwei Tage alt sein.", ["Füttern: 50 g Ansatz, 50 g Wasser, 50 g Mehl.", "Riecht er stechend, hilft zweimal Füttern im Abstand von zwölf Stunden.", "Backen bei fallender Hitze, Werte unter [[ofentemperaturen|Ofentemperaturen]]."], "Verwandt im Prinzip: alles unter [[fermentieren|Fermentieren]]."),
    "Bretagne": ("Reiseführer Bretagne", "Zwei Wochen im Juni 2027, erst Nordküste, dann Halbinsel Crozon. Anreise mit dem Auto, Rückweg eventuell mit einer der [[faehren|Fähren]].", ["Drei Tage nur für Küste und [[leuchttuerme|Leuchttürme]], passt gut zur [[fototour-kueste|Fototour Küste]].", "Zwei [[campingplaetze|Campingplätze]] sind vorgemerkt, gebucht ist noch nichts.", "Für den Markt reicht mein Wortschatz aus [[franzoesisch-woerter|Französisch-Wörter]]."], "Vor der Abfahrt die [[packliste|Packliste]] durchgehen."),
    "Zettelkasten": ("Buch über Zettelkästen", "Eine Idee pro Zettel, dafür viele Verweise. Der Wert entsteht nicht durch Sammeln, sondern durch das Verknüpfen. Genau so arbeitet auch dieses Brain.", ["Kurze Seiten altern besser als lange, siehe [[notizmethode|Notizmethode]].", "Wer beim Schreiben verknüpft, behält mehr: [[gedaechtnis|Gedächtnis]] und [[lernen-lernen|Lernen lernen]]."], "Schöner Seitengedanke: [[karten-und-wissen|Karten und Wissen]]."),
    "Klavier üben": ("Kursheft Klavier", "Täglich zwanzig Minuten schlagen zwei Stunden am Wochenende. Aufbau: fünf Minuten Tonleitern, zehn Minuten Stück, fünf Minuten frei.", ["Aktuell zwei [[bach-inventionen|Bach-Inventionen]], langsam und mit Metronom.", "Zu jedem Stück ein Blatt [[harmonielehre|Harmonielehre]], damit die Hände wissen, wohin.", "Pausen gehören dazu: [[lernen-lernen|Lernen lernen]]."], "Der [[klavierstimmer|Klavierstimmer]] war zuletzt im Oktober 2026 da."),
    "Nachtaufnahmen": ("Interview Nachtfotografie", "Ohne [[stativ|Stativ]] geht nichts. Scharfstellen von Hand auf einen hellen Stern, dann nicht mehr anfassen.", ["Für die [[milchstrasse|Milchstraße]]: 15 Sekunden, Blende offen, ISO 3200.", "Bei Straßenlicht lieber eine [[belichtungsreihe|Belichtungsreihe]] machen."], "Nächster guter Termin: Neumond im März."),
}
TABLES = {
    "Energiebilanz 2026": "| Monat | Verbrauch | Eigener Strom |\n|---|---:|---:|\n| September | 312 kWh | 241 kWh |\n| Oktober | 398 kWh | 187 kWh |\n| November | 521 kWh | 94 kWh |\n",
    "Ofentemperaturen": "| Gebäck | Start | Ende |\n|---|---:|---:|\n| Roggenbrot | 250 °C | 190 °C |\n| Pizza | 280 °C | 280 °C |\n| Hefezopf | 180 °C | 170 °C |\n",
}


def slug(title: str) -> str:
    return slugify(title, "")


def page(title: str, born: date, updated: date, sources: list, tag: str, body: str) -> str:
    refs = ", ".join(f'"{s}"' for s in sources)
    return (f"---\ntitel: {title}\nerstellt: {born}\naktualisiert: {updated}\nquellen: [{refs}]\ntags: [{tag}]\n---\n\n"
            f"# {title}\n\n{body.rstrip()}\n")


def pdf(title: str, lines: list) -> bytes:
    """Kleine gültige PDF-Datei: Überschrift und Zeilen."""
    latin = [s.encode("latin-1", "replace").replace(b"(", b"\\(").replace(b")", b"\\)") for s in (title, *lines)]
    stream = b"BT /F1 20 Tf 60 760 Td (" + latin[0] + b") Tj /F1 12 Tf 0 -14 Td" + b"".join(b" 0 -22 Td (" + s + b") Tj" for s in latin[1:]) + b" ET"
    objects = [b"<< /Type /Catalog /Pages 2 0 R >>", b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
               b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>",
               b"<< /Length %d >>\nstream\n%s\nendstream" % (len(stream), stream),
               b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>"]
    out, places = b"%PDF-1.4\n", []
    for i, body in enumerate(objects, 1):
        places.append(len(out))
        out += b"%d 0 obj\n%s\nendobj\n" % (i, body)
    table = b"".join(b"%010d 00000 n \n" % p for p in places)
    return out + b"xref\n0 6\n0000000000 65535 f \n" + table + b"trailer << /Size 6 /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % len(out)


def png(seed: int, size: int = 240) -> bytes:
    """Kleines Bild: ruhiger Farbverlauf mit Linien."""
    r, g, b = [(196, 148, 92), (106, 146, 160), (140, 158, 104)][seed % 3]
    rows = b"".join(b"\0" + b"".join(bytes(max(0, min(255, int(c * (0.7 + 0.4 * y / size) - (40 if (x + y * 2 + seed * 17) % 40 < 2 else 0))))
                                           for c in (r, g, b)) for x in range(size)) for y in range(size * 2 // 3))
    chunk = lambda kind, data: struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    head = struct.pack(">IIBBBBB", size, size * 2 // 3, 8, 2, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", head) + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b"")


def original(title: str, kind: str, lines: list) -> bytes:
    if kind == "pdf":
        return pdf(title, lines)
    if kind == "png":
        return png(sum(title.encode()))
    if kind == "csv":
        return ("Monat;Ertrag kWh\n" + "".join(f"2026-{m:02d};{v}\n" for m, v in enumerate((61, 118, 289, 402, 498, 521, 534, 470, 341, 187, 94), 1))).encode()
    return (f"# {title}\n\n" + "".join(f"{s}\n" for s in lines)).encode()


def big_brain(root: Path) -> None:
    R = random.Random(2026)
    name, purpose = "Zuhause", "Alles rund um Haus, Garten, Reisen und Hobbys."
    areas = [(title, slug(title)) for title in AREAS]
    wiki = root / "wiki"
    for folder in ("raw", "wiki", "wiki/quellen", "wiki/archiv", *(f"wiki/{s}" for _, s in areas)):
        (root / folder).mkdir(parents=True)
    pages = {t: slug(area) for area, titles in AREAS.items() for t in titles.split("|")}
    days = (TODAY - FIRST).days
    links = {t: [] for t in pages}

    def connect(a, b):
        if a != b and b not in links[a] and a not in links[b]:
            links[a].append(b)
    for pair in LINKS.split("|"):
        connect(*pair.split(">"))
    names = list(pages)
    near = {slug(area): [slug(x) for x in others.split("|")] for area, others in NEAR.items()}
    for t in names:
        same = [x for x in names if pages[x] == pages[t] and x not in TEXTS]
        if t in TEXTS:
            continue
        for _ in range(R.choice((1, 1, 2, 2, 3))):
            connect(t, same[int(R.random() ** 1.7 * len(same))])
        if R.random() < 0.34:
            other = R.choice([x for x in names if pages[x] in near[pages[t]] and x not in TEXTS])
            connect(t, other)
    dates = {}
    for i, t in enumerate(names):
        born = FIRST + timedelta(days=int(R.random() ** 0.8 * days * 0.96))
        dates[t] = (born, min(TODAY, born + timedelta(days=int(R.random() ** 2 * 300))))
    dates["Zettelkasten"] = (FIRST, date(2026, 11, 22))
    for t, day in (("Heizkurve", date(2026, 10, 4)), ("Energiebilanz 2026", date(2026, 12, 18)), ("Stromvertrag", date(2026, 12, 18)),
                   ("Akkuschrauber", date(2026, 11, 17)), ("Rückblick 2025", date(2026, 1, 6))):
        dates[t] = (min(day, dates[t][0]), day)
    for t in ("Bretagne", "Wärmepumpe", "Klavier üben", "Trainingsplan", "Einkochen", "Fristen 2027"):
        dates[t] = (dates[t][0], TODAY - timedelta(days=R.choice((0, 1, 2, 3))))
    general = {slug(area): (sources.split("|"), sentences.split("|")) for area, (sources, sentences) in GENERAL.items()}
    for t in names:
        fitting, sentences = general[pages[t]]
        source = TEXTS[t][0] if t in TEXTS else R.choice(fitting) if R.random() < 0.42 else None
        born, updated = dates[t]
        if t in TEXTS:
            _, text, points, end = TEXTS[t]
            body = f"{text}\n\n" + "".join(f"- {p}\n" for p in points) + f"\n{end}\n"
        else:
            said = R.sample(sentences, 6)
            body = OWN.get(t) or " ".join(said[:3])
            body += "\n\n" + (TABLES[t] + "\n" if t in TABLES else "")
            body += "".join(f"- {R.choice(REFERENCES).format(f'[[{slug(x)}|{x}]]')}\n" for x in links[t])
            body += "\n" + " ".join(said[3:]) + "\n"
        missing = [x for x in links[t] if f"[[{slug(x)}" not in body]
        if missing:
            body += "\n## Verwandt\n\n" + "".join(f"- [[{slug(x)}|{x}]]\n" for x in missing)
        if source:
            body += f"\n## Quellen\n\n- [[{slug(source)}|{source}]]\n"
        path = wiki / pages[t] / f"{slug(t)}.md"
        path.write_text(page(t, born, updated, [f"[[{slug(source)}]]"] if source else [], pages[t], body), encoding="utf-8")
    for i, (title, (kind, lines)) in enumerate(SOURCES.items()):
        file = f"{slug(title)}.{kind}"
        (root / "raw" / file).write_bytes(original(title, kind, lines))
        born = FIRST + timedelta(days=20 + i * 29)
        body = f"Das Wichtigste aus „{title}“:\n\n" + "".join(f"- {s}\n" for s in lines)
        (wiki / "quellen" / f"{slug(title)}.md").write_text(page(title, born, born, [f"raw/{file}"], "quelle", body), encoding="utf-8")
    for title, (kind, lines) in NEW_ORIGINALS.items():
        (root / "raw" / f"{slug(title)}.{kind}").write_bytes(original(title, kind, lines))
    for t, reason in (("Alte Heizung", "Ersetzt durch die Wärmepumpe."), ("Reisekasse 2025", "Abgerechnet."), ("Rasenmäher", "Verkauft im Mai 2026.")):
        (wiki / "archiv" / f"{slug(t)}.md").write_text(page(t, FIRST, TODAY - timedelta(days=60), [], "archiv", reason), encoding="utf-8")
    start = (f"{purpose}\n\n## Stand\n\n- {len(names)} Seiten in neun Bereichen, zuletzt aufgeräumt am 20.12.2026.\n\n## Was ansteht\n\n"
             "- [[kuendigungsfristen|Kündigungsfristen]] im Januar prüfen.\n- [[bretagne|Bretagne]]: Campingplätze buchen.\n\n"
             f"## {vorlagen.QUESTIONS}\n\n- Auf [[stromvertrag|Stromvertrag]] stehen zwei Kündigungsfristen. Gilt ein Monat oder drei? (ein Monat / drei Monate)\n"
             "- [[rueckblick-2025|Rückblick 2025]] ist abgeschlossen. Soll die Seite ins Archiv? (ja / nein)\n\n"
             "Alles im Überblick: [[index]]. Chronik: [[log]]. Arbeitsweise: [[meine-arbeitsregeln]].")
    (wiki / "start.md").write_text(page("Start", FIRST, TODAY, [], "", start), encoding="utf-8")
    index = "".join(f"## {area}\n\n" + "".join(f"- [[{slug(t)}]]: {t}\n" for t in titles.split("|") if t != "Mietwerkzeug") + "\n"
                    for area, titles in AREAS.items())
    index += "## Quellen\n\n" + "".join(f"- [[{slug(t)}]]: {t}\n" for t in SOURCES)
    (wiki / "index.md").write_text("# Index\n\nAlle Seiten nach Bereichen, jede mit einer Zeile.\n\n" + index, encoding="utf-8")
    log = [(FIRST, "regel", "Zuhause angelegt", "Regeln, Startseite, Index und Log sind angelegt."),
           (date(2026, 12, 13), "aufräumen", "Wochenlauf", "Neun Seiten geprüft, vier Verweise gerichtet, [[rasenmaeher|Rasenmäher]] ins Archiv verschoben."),
           (date(2026, 12, 18), "neu", "Stromrechnung 2026", "Zahlen auf [[energiebilanz-2026|Energiebilanz 2026]] und [[stromvertrag|Stromvertrag]] nachgetragen."),
           (TODAY, "aufräumen", "Wochenlauf", "Zwölf Seiten geprüft, zwei Fragen auf die Startseite gelegt.")]
    (wiki / "log.md").write_text("# Log\n\nChronik, neue Einträge kommen ans Ende.\n\n" + "\n".join(
        f"## [{d}] {kind} | {what}\n\n{text}\n" for d, kind, what, text in log), encoding="utf-8")
    (wiki / "meine-arbeitsregeln.md").write_text(page("Meine Arbeitsregeln", FIRST, TODAY, [], "",
                                                      "- Kurz antworten (2026-02-01).\n- Preise immer mit Stand-Datum (2026-05-11).\n"), encoding="utf-8")
    (root / "AGENTS.md").write_text(vorlagen.agents(name, purpose, areas, "privat"), encoding="utf-8")
    (root / "CLAUDE.md").write_text(vorlagen.IMPORT + "\n", encoding="utf-8")


def small_brain(root: Path) -> None:
    name, purpose = "Fotoverein", "Treffen, Ausstellungen und Technik im Verein."
    areas = [("Treffen", "treffen"), ("Ausstellungen", "ausstellungen"), ("Technik", "technik")]
    titles = {"treffen": "Jahresplan 2027|Themenabende|Ausflug Hafen", "ausstellungen": "Frühjahrsausstellung|Rahmen und Passepartouts|Hängeplan",
              "technik": "Beamer|Vereinslaptop|Farbmanagement|Lichtzelt"}
    for folder in ("raw", *(f"wiki/{s}" for _, s in areas)):
        (root / folder).mkdir(parents=True)
    day = date(2026, 6, 3)
    for area, names in titles.items():
        names = names.split("|")
        for i, t in enumerate(names):
            body = f"Notizen zu „{t}“.\n\n- Siehe auch [[{slug(names[(i + 1) % len(names)])}|{names[(i + 1) % len(names)]}]].\n"
            (root / "wiki" / area / f"{slug(t)}.md").write_text(page(t, day, day + timedelta(days=20 * i), [], area, body), encoding="utf-8")
            day += timedelta(days=11)
    for core in vorlagen.CORE_PAGES:
        (root / "wiki" / f"{core}.md").write_text(vorlagen.core_page(core, name, purpose, areas, "2026-06-01"), encoding="utf-8")
    (root / "AGENTS.md").write_text(vorlagen.agents(name, purpose, areas), encoding="utf-8")
    (root / "CLAUDE.md").write_text(vorlagen.IMPORT + "\n", encoding="utf-8")


def main(argv) -> int:
    if len(argv) != 1:
        print(__doc__)
        return 2
    target = Path(argv[0]).expanduser()
    if target.exists() and any(target.iterdir()):
        print(f"{target} ist nicht leer. Bitte einen neuen Ordner angeben.", file=sys.stderr)
        return 1
    big_brain(target / "Zuhause")
    small_brain(target / "Fotoverein")
    brains = [{"rel": "Fotoverein", "name": "Fotoverein", "purpose": "Treffen, Ausstellungen und Technik im Verein."},
              {"rel": "Zuhause", "name": "Zuhause", "purpose": "Alles rund um Haus, Garten, Reisen und Hobbys."}]
    (target / "CLAUDE.md").write_text(vorlagen.signpost(brains), encoding="utf-8")
    print(f"Beispiel angelegt: {target}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
