# Untis Benachrichtigungen für Home Assistant

Erinnerungen zum WebUntis-Stundenplan per **Telegram, WhatsApp oder Handy-App** – und **WhatsApp-Anrufe,
die Hausübungen, Prüfungen und den Stundenplan vorlesen**, z. B. am Heimweg nach der Schule.

Alles wird in der Oberfläche eingerichtet, ohne YAML und ohne Automationen – und fast alles lässt sich anpassen.

## Überblick

| Funktion | Beispiel |
|---|---|
| Stunde beginnt bald | 📚 *Netzwerktechnik in 5 Minuten* – Raum, Lehrer, wie viele Stunden noch, wann Schluss ist |
| Halbzeit | ⏳ *Halbzeit: Deutsch* – noch 25 Minuten, Ende um 15:05 |
| Stunde endet bald | 🔔 *Deutsch endet in 5 Minuten* – was danach kommt, oder 🎉 Schluss |
| Stundenplan geändert | ⚠️ Tabelle mit Raum-/Lehrer-/Fachwechseln, Entfall, neuen und gestrichenen Stunden |
| **Abläufe** (beliebig viele) | 📞 Anruf und/oder 📝 Nachricht zu einem frei wählbaren Zeitpunkt, mit frei wählbarem Inhalt |

Beispiel-Anruf am Heimweg:

> „Hallo, hier ist dein Stundenplan. Du hast 2 Hausübungen in den nächsten 3 Tagen. Morgen in Deutsch:
> Schularbeit unterschrieben mitbringen. … Am Donnerstag in Angewandte Mathematik: Beispiel 4.12 bis 4.15.
> Am Freitag hast du eine Prüfung in Angewandte Mathematik. Außerdem ist 1 Hausübung überfällig, in Deutsch.“

Abgesagte Stunden werden übersprungen, parallele Gruppen (zwei Lehrer / zwei Räume) zusammengefasst, und
Fachkürzel aus der Hausübungsliste („D“, „AM“) werden automatisch zu „Deutsch“, „Angewandte Mathematik“.
Aus „S. 54“ wird „Seite 54“, aus „SA“ „Schularbeit“, aus „Bsp“ „Beispiel“.

## Voraussetzungen

- Eine WebUntis-Integration mit **Stundenplan-Kalender**, z. B.
  [WebUntis (QR-Login)](https://github.com/NiklasM-foss/ha-webuntis-qr) oder
  [Untis](https://github.com/JonasJoKuJonas/homeassistant-WebUntis).
- Für Hausübungen: der Sensor *Hausübungsliste* der Untis-Integration (Attribut `homeworks`) **oder** ein Hausübungs-Kalender.
- Für Prüfungen (optional): ein Prüfungs-Kalender, z. B. *… Prüfungen* der Untis-Integration.
- Für Nachrichten: Telegram-Bot, WhatsApp oder ein `notify`-Dienst (z. B. die Companion-App).
- Für Anrufe: das Add-on **[WhatsApp (TTS Calls)](https://github.com/mbosssdev/ha-whatsapp-tts)** mit einer TTS-Engine
  (z. B. `tts.piper`) und die **WhatsApp**-Integration. Jede angerufene Nummer muss im Add-on unter
  **Anrufe → Erlaubte Rufnummern → Ausgehend** stehen.
  Ab Add-on **3.5.0-tts3** werden bis zu 1000 Zeichen vorgelesen und das Add-on meldet, ob abgehoben wurde
  (nötig für „Wiederholen, wenn nicht abgehoben“). Ältere Versionen funktionieren auch – dann mit 300 Zeichen und ohne Wiederholung.

## Installation

1. Marketplace/HACS → ⋮ → *Benutzerdefinierte Repositories* → `https://github.com/mbosssdev/ha-untis-notify`, Typ **Integration**.
2. „Untis Benachrichtigungen“ installieren, Home Assistant neu starten.
3. *Einstellungen → Geräte & Dienste → Integration hinzufügen → Untis Benachrichtigungen*.
   Im letzten Schritt kannst du gleich einen Anruf „Hausübungen am Heimweg“ anlegen lassen.

Ohne HACS: den Ordner `custom_components/untis_notify` nach `/config/custom_components/` kopieren.
Für mehrere Kinder die Integration einfach mehrfach hinzufügen (ein Eintrag pro Stundenplan).

## Einstellungen

### Hauptmenü (Eintrag → *Konfigurieren*)

**Quellen & Kanal** – Stundenplan-, Hausübungs- und Prüfungsquelle; Nachrichten über Telegram (Bot und Chat-IDs wählbar),
WhatsApp (Nummer oder Gruppe), Notify oder gar nicht.

**Erinnerungen an Stunden**

| Einstellung | Bedeutung |
|---|---|
| Vor Stundenbeginn melden, Minuten | z. B. 5 Minuten vorher |
| … nur vor der ersten Stunde | nur morgens eine Erinnerung |
| … nur wenn sich der Raum ändert | keine Erinnerung, wenn man ohnehin im selben Raum bleibt |
| Halbzeit melden | |
| Vor Stundenende melden, Minuten, … nur letzte Stunde | inkl. „danach: …“ |
| Wochentage, nur ab/bis Uhrzeit | z. B. nicht am Wochenende, nicht vor 7 Uhr |
| Fächer ignorieren | Kürzel oder Name, z. B. `BSPK` |
| Eigene Texte | Jinja-Vorlagen für Titel und Text jeder Erinnerung (siehe unten) |

**Stundenplan-Änderungen** – an/aus, wie viele Tage im Voraus beobachtet werden, Ruhezeit
(Änderungen werden gesammelt und am Ende der Ruhezeit geschickt).

### Abläufe (Eintrag → ⋮ → *Ablauf hinzufügen*)

Ein Ablauf ist ein Anruf und/oder eine Nachricht. Es gibt beliebig viele, jeder mit eigenem Gerät,
einem **Aktiv**-Schalter (z. B. in den Ferien aus), einem **Jetzt ausführen**-Button und den Sensoren
**Nächste Ausführung** und **Letztes Ergebnis**.

| Bereich | Einstellung | Möglichkeiten |
|---|---|---|
| | Was | Anruf · nur Nachricht · Anruf und Nachricht |
| | Nummern | mehrere, werden nacheinander angerufen |
| **Wann** | Zeitpunkt | nach Schulschluss · feste Uhrzeit · vor/nach Schulbeginn · nach Ende von Stunde Nr. · vor/nach Beginn von Stunde Nr. |
| | Versatz | Minuten, negativ = vorher (z. B. −30 = halbe Stunde vor Schulbeginn) |
| | Wochentage | beliebig |
| | Nur an … | allen Tagen · Schultagen · schulfreien Tagen · Tagen, wenn morgen Schule ist |
| | Uhrzeit an Tagen ohne Schule | z. B. 18:00, wenn der Zeitpunkt sonst schulbezogen ist |
| | Frühestens / spätestens | der Zeitpunkt wird in dieses Fenster geschoben |
| **Inhalt** | Blöcke (Reihenfolge wählbar) | Hausübungen · Prüfungen · Überfällige · Stundenplan (heute oder nächster Schultag) · Änderungen der letzten 24 h |
| | Tage | Hausübungen der nächsten *n* Tage, Prüfungen der nächsten *n* Tage |
| | Nur diese Fächer | z. B. nur Mathematik |
| | Begrüßung, Schluss-Satz | frei |
| | Auslassen, wenn nichts zu sagen | kein Anruf, wenn es nichts gibt |
| | Eigener Text | Jinja-Vorlage ersetzt den ganzen Text |
| **Anruf** | WhatsApp-Konto, maximale Länge | bis 1000 Zeichen; was nicht passt, kommt als Nachricht |
| | Wiederholen, wenn nicht abgehoben | Anzahl und Abstand in Minuten |
| | Zusätzlich als Nachricht / Nachricht, wenn niemand abhebt | |

Beispiele:

- **Heimweg:** nach Schulschluss +10 min, Schultage, Hausübungen 3 Tage + Prüfungen + Überfällige, 2× wiederholen.
- **Abends:** feste Uhrzeit 19:00, So–Do, „wenn morgen Schule ist“, Stundenplan nächster Schultag + Prüfungen.
- **Morgens:** 30 min vor Schulbeginn, nur Nachricht, Stundenplan heute + Änderungen.
- **Sonntag:** feste Uhrzeit 18:00, nur Sonntag, Hausübungen 7 Tage, nur Nachricht.

### Eigene Texte (Vorlagen)

Erinnerungen – Variablen: `subject`, `short`, `room`, `teacher`, `rooms`, `start`, `end`, `minutes`, `minutes_left`,
`lessons_after`, `school_end`, `is_first`, `is_last`, `room_changed`, `next_subject`, `next_rooms`, `next_start`,
`default_title`, `default_message`.

```jinja
{{ subject }} um {{ start }} in {{ room }}{% if room_changed %} – Raumwechsel!{% endif %}
```

Abläufe – Variablen: `default` (der normale Text), `default_message`, `homework` (Liste mit `day`, `subject`, `text`, `spoken`, `due`),
`overdue`, `exams` (`day`, `subject`, `text`, `date`), `plan` (`count`, `start`, `end`, `first_subject`, `first_room`, `subjects`),
`changes`, `today`, `weekday`, `name`.

```jinja
Servus! {% for h in homework %}{{ h.day }} {{ h.subject }}: {{ h.spoken }} {% endfor %}Bis später!
```

## Dienste

```yaml
action: untis_notify.run            # Ablauf sofort ausführen
data:
  schedule: Hausübungen am Heimweg
  to: ["+436641234567"]             # optional, andere Nummern
  wait: true                        # optional: warten und Ergebnis zurückgeben

action: untis_notify.call           # beliebigen Text vorlesen lassen
data:
  to: "+436641234567"
  message: "Vergiss den Turnbeutel nicht!"   # leer = Hausübungs-Übersicht
```

`untis_notify.send_overview` schickt Hausübungen, Prüfungen und Überfälliges als Nachricht, `untis_notify.refresh` liest alles neu.
Nach jedem Ablauf wird das Ereignis `untis_notify_run` (mit `schedule`, `status`, `answered`, `speech`) ausgelöst.

## Umstieg von eigenen Automationen

Wer bisher eigene Automationen wie „Untis – Stunde in 5 Minuten“, „Halbzeit der Stunde“, „5 Minuten vor Stundenende“
oder „Stundenplan geändert“ nutzt: nach dem Einrichten deaktivieren, sonst kommt jede Nachricht doppelt.

## Lizenz

MIT
