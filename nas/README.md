# Sternbasis auf der NAS

Der Kern von Sternbasis läuft hier in einem Docker-Container. iPhone, iPad und der Wochenlauf gehen dann auch, wenn der Mac aus ist. Die Mac-App bleibt, wie sie ist, und reicht alles verschlüsselt an die NAS weiter.

**Du brauchst:** eine NAS mit Docker und `docker compose` (x86-64 oder ARM, 4 GB freier Speicher), eine feste Adresse der NAS im Heimnetz, die Mac-App in derselben Version und für alles mit KI ein Abo von Claude oder ChatGPT (eines, zu dem Codex gehört). Mit beiden teilen sie sich die Arbeit.

Befehle mit **[Mac]** gibst du im Terminal des Macs ein, die mit **[NAS]** auf der NAS (per SSH). Braucht Docker auf deiner NAS Verwalterrechte, schreib `sudo` vor jedes `docker`. Die Pfade und Adressen sind Beispiele.

Zuerst ausprobieren? Dann nimm in Schritt 3 bei `BRAINS` eine **Kopie** deines Ordners. Alles andere bleibt gleich, und an deinen echten Seiten ändert sich nichts.

## 1. Ordner anlegen [NAS]

App-Daten und Papierkorb liegen **neben** deinen Brains, nicht darin. Sie gehören dem Benutzer, dem auch die Brains gehören.

```
mkdir -p /volume1/the-brain/papierkorb
cd /volume1/the-brain
curl -fLO https://raw.githubusercontent.com/Blutbart/Sternbasis/v1.5.0/nas/compose.yml
curl -fLO https://raw.githubusercontent.com/Blutbart/Sternbasis/v1.5.0/nas/env.beispiel
cp env.beispiel .env && chmod 600 .env
id -u; id -g
```

Die beiden Zahlen am Ende brauchst du in Schritt 3 für `BENUTZER`.

## 2. App-Daten kopieren [Mac]

Beende Sternbasis. Der Befehl legt eine Kopie deiner App-Daten an und liest das Original nur:

```
"/Applications/Sternbasis.app/Contents/Resources/python/bin/python3" -I -B -m thebrain umzug ~/Desktop/daten
scp -rp ~/Desktop/daten nas.fritz.box:/volume1/the-brain/
```

Mit kommen Ordnerliste, Einstellungen, Wochenpläne, Läufe, Fragen, Sicherungen und erkannte Texte. Mac, iPhone und iPad koppelst du neu. Liegen deine Brains nicht unter `/Volumes`, sagt der Befehl, was fehlt, zum Beispiel `--ordner /Users/ich/Notizen=/brains/Notizen`.

In alten Sicherungen steckt auch, was du längst aus deinen Ordnern entfernt hast. Soll das nicht auf die NAS, häng `--ohne-sicherungen` an. Die Stände bleiben dann am Mac.

Die Kopie auf dem Schreibtisch brauchst du danach nicht mehr.

Ohne diesen Schritt fängt die NAS leer an: Leg dann `/volume1/the-brain/daten` selbst an. Nach dem Koppeln schaltest du unter **Einstellungen → NAS** um und bindest die Ordner in der App neu ein, so wie sie am Mac unter `/Volumes` heißen.

## 3. Einrichten [NAS]

Öffne die `.env`, zum Beispiel mit `nano .env`, und trag ein:

| Zeile | Was hinein gehört |
|---|---|
| `VERSION` | dieselbe Version wie in der Mac-App |
| `ADRESSE` | die feste Adresse der NAS. Nur dort öffnet der Container seine Anschlüsse. |
| `NAMEN` | die Namen der NAS im Heimnetz, zum Beispiel `nas.fritz.box` |
| `BENUTZER` | die Zahlen aus Schritt 1 mit Doppelpunkt |
| `APPDATEN`, `PAPIERKORB` | die Ordner aus Schritt 1 und 2 |
| `BRAINS`, `BRAINS_NAME` | dein Ordner und sein Name unter `/Volumes` am Mac |
| `CLAUDE_CODE_OAUTH_TOKEN` | nur für Claude: der Schlüssel, siehe unten. Nur mit ChatGPT bleibt die Zeile leer. |

**Mit Claude:** Den Schlüssel erzeugst du am Mac im Terminal mit `claude setup-token`. Er läuft über dein Abo und gilt ein Jahr. Er steht nur in der `.env`. Gib ihn nie weiter und schreib ihn nirgends sonst hin. Ohne ihn geht alles außer Fragen und Pflege.

**Mit ChatGPT:** Hier ist nichts einzutragen. Du meldest dich in Schritt 5 in der App an.

**Mit beiden:** Trag den Schlüssel für Claude ein und melde dich in Schritt 5 zusätzlich bei ChatGPT an.

Hast du mehrere Ordner, bekommt jeder in `compose.yml` unter `volumes` eine eigene Zeile. Der Container sieht nur, was dort steht.

## 4. Starten [NAS]

```
docker compose up -d
docker compose logs
```

Dort steht „Sternbasis 1.5.0 läuft“. Beim ersten Mal holt der Container das Programm jeder gewählten KI von der offiziellen Paketquelle und prüft die Prüfsumme: Claude Code für Claude, Codex für ChatGPT. Danach liest er deine Ordner ein, das dauert je nach Zahl der PDFs einige Minuten.

Von allein tut er noch nichts. Der Wochenlauf beginnt erst, wenn ein Mac auf die NAS umgeschaltet hat.

## 5. Mac koppeln

1. **[NAS]** `docker exec the-brain python3 -m thebrain koppeln`
2. Kopier die Zeile, die mit `brain-nas:` anfängt. Sie gilt einmal und zehn Minuten.
3. Am Mac: Sternbasis öffnen, **Einstellungen → NAS**, Zeile einfügen, **Koppeln**. Die App startet neu und arbeitet ab jetzt auf der NAS. Der Wochenlauf am Mac ruht.
4. Unter **Einstellungen → KI** wählst du Claude, ChatGPT oder „Beide“. Für ChatGPT klickst du dort auf **Bei ChatGPT anmelden**, öffnest den angezeigten Link und gibst den Code ein. Was die KI für ihre Arbeit liest, geht über dein Konto an ihren Hersteller: mit Claude an Anthropic, mit ChatGPT an OpenAI.
5. **Verbindung prüfen** auf derselben Seite stellt der KI eine kurze echte Frage.

## 6. iPhone und iPad koppeln

Lösch das alte Symbol vom Home-Bildschirm und kopple jedes Gerät unter **Einstellungen → iPhone und iPad** neu. Dabei wählst du, welche Brains es sieht.

Im Heimnetz ist diese Verbindung nicht verschlüsselt. Unterwegs nimm dein VPN. Gib weder 27246 noch 27247 im Router frei.

---

## Aktualisieren

Erst die Mac-App, dann die NAS, beide auf dieselbe Version. Die App zeigt die fertigen Befehle unter **Einstellungen → App** und danach unter **Einstellungen → NAS**:

```
sed -i 's/^VERSION=.*/VERSION=1.5.0/' .env
docker compose pull && docker compose up -d
```

Starte danach Sternbasis am Mac neu, falls das Fenster offen war. Es zeigt sonst noch die alten Seiten.

Vor dem ersten Start mit einer neuen Version sichert der Container seine App-Daten nach `daten/vor-update`. Die letzten drei bleiben.

**Zurück zur vorigen Version:** Trag in der `.env` die alte Nummer ein und hol dann die App-Daten dazu zurück:

```
docker compose down
ls daten/vor-update
tar -xzf daten/vor-update/<Datei> -C daten
docker compose up -d
```

Einstellungen, Fragen und Läufe sind danach auf dem Stand von vor dem Update. Deine Seiten, die gekoppelten Geräte und der Terminplan der Pflege bleiben, wie sie sind.

## Sichern

Deine Seiten sichert, was schon heute deine Ordner sichert. Nimm `daten` und `papierkorb` in dieselbe Sicherung auf. Die `.env` gehört nicht hinein, wenn dein Schlüssel für Claude darin steht. Notier dir die übrigen Zeilen an einem anderen Ort. Nutzt du ChatGPT, nimm auch `daten/codex` aus: Dort liegt deine Anmeldung. Nach dem Zurückspielen meldest du dich einfach neu an.

Gelöschte Seiten liegen in `papierkorb`. In „Woher die Dateien stammen.txt“ steht, wohin sie gehören. Geleert wird er nie von selbst.

## Schlüssel für Claude erneuern

Sternbasis erinnert dich einen Monat vor dem Ende. Erzeug am Mac mit `claude setup-token` einen neuen, trag ihn in die `.env` ein und gib auf der NAS `docker compose up -d` ein.

## Zurück auf den Mac

1. Am Mac: **Einstellungen → NAS → Wieder auf diesem Mac arbeiten**. Die NAS startet ab dann nichts mehr von allein.
2. **[NAS]** `docker compose down`

Deine Seiten bleiben, wie sie sind. Fragen, Läufe und Einstellungen aus der Zeit auf der NAS bleiben dort. iPhone und iPad koppelst du wieder mit dem Mac.

## Einen Mac abmelden [NAS]

`docker exec the-brain python3 -m thebrain koppeln --alle-trennen` meldet jeden Mac ab, etwa wenn einer verloren geht. Sieh danach unter **Einstellungen → iPhone und iPad** nach, ob dort nur Geräte stehen, die du kennst: Ein gekoppelter Mac darf auch Geräte koppeln.

## Wenn etwas hakt

| Was du siehst | Was hilft |
|---|---|
| „darf der Container nicht schreiben“ im Protokoll | `daten` oder `papierkorb` gehören nicht dem Benutzer aus `BENUTZER`. Prüf es mit `ls -ln`. |
| Die App findet die NAS nicht | Läuft der Container (`docker compose ps`)? Stimmt `ADRESSE`? Sperrt die Firewall der NAS 27246 oder 27247? |
| „antwortet nicht deine NAS, sondern etwas anderes“ | Die App-Daten der NAS sind neu, oder ein anderes Gerät hat die Adresse. Kopple den Mac neu. |
| „lässt diesen Mac nicht herein“ | Der Mac wurde abgemeldet, oder es sind mehr als fünf gekoppelt. Kopple ihn neu. |
| „Auf der NAS startet gerade nichts von allein“ | Ein Mac arbeitet wieder selbst. Der Knopf darunter weckt die NAS. |
| Claude Code oder Codex fehlt | Der Container braucht dafür einmal Internet (`registry.npmjs.org`) und versucht es von selbst weiter. |
| Claude lehnt den Schlüssel ab | Erneuer ihn wie oben. Achte darauf, dass er ohne Leerzeichen in einer Zeile steht. |
| Die Seite von OpenAI nimmt den Code nicht an | Er gilt nur kurz: In der App abbrechen und neu anfangen. Sonst in den Sicherheitseinstellungen von ChatGPT die Anmeldung mit Gerätecode erlauben. |

## Selbst bauen

Aus dem Hauptordner des Quellcodes: `docker build -f nas/Dockerfile -t the-brain:eigen .` und in der `.env` eine Zeile `ABBILD=the-brain:eigen` ergänzen. `python3 nas/pruefen.py the-brain:eigen` startet das Abbild mit einem erfundenen Brain und prüft es.
