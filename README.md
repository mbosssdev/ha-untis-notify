# Untis Benachrichtigungen für Home Assistant

Erinnerungen zum WebUntis-Stundenplan per **Telegram, WhatsApp oder Handy-App** – und **WhatsApp-Anrufe,
die Hausübungen, Prüfungen und den Stundenplan vorlesen**, z. B. am Heimweg nach der Schule.

Alles wird in einer eigenen **Seitenleiste „Untis“** eingerichtet – Untis-Login (QR-Code oder Passwort), Kanal, Erinnerungen und
alle Anrufe/Nachrichten, mit Vorschau, was vorgelesen wird. Ohne YAML, ohne Automationen, ohne zusätzliche WebUntis-Integration.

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

## Installation – zwei Wege

### A) Alles in einem: Add-on (empfohlen, ein Download)

Das Add-on **Untis Benachrichtigungen + WhatsApp** enthält die WhatsApp-Anrufe (mit jeder TTS-Engine, ohne OpenAI)
**und** die Integration. Es läuft unabhängig von einem eventuell schon installierten „WhatsApp (TTS Calls)“-Add-on.

1. *Einstellungen → Apps → App-Store → ⋮ → Repositories* → `https://github.com/mbosssdev/ha-untis-notify` hinzufügen.
2. **Untis Benachrichtigungen + WhatsApp** installieren.
3. In den Add-on-Optionen `voice_calls.calling_account` (z. B. `default`) und `voice_calls.tts_engine` (z. B. `tts.piper`) setzen, starten.
4. Web-UI öffnen (Seitenleiste *Untis WhatsApp*) und das WhatsApp-Konto per QR-Code koppeln
   (am besten eine eigene Nummer/SIM für Home Assistant – von dieser Nummer kommen die Anrufe).
5. Das Add-on legt die Integration nach `/config/custom_components/untis_notify` und zeigt einen Hinweis:
   **Home Assistant einmal neu starten**.
6. Danach *Einstellungen → Geräte & Dienste* → bei **Entdeckt** *Untis Benachrichtigungen* → *Hinzufügen*.

Updates kommen mit dem Add-on. Wer die Integration nicht automatisch installieren lassen will: Option `untis_integration` aus.

### B) Nur die Integration über HACS

Wenn du schon ein WhatsApp-Add-on (z. B. [WhatsApp (TTS Calls)](https://github.com/mbosssdev/ha-whatsapp-tts)) hast
oder nur Telegram/Notify willst:

1. HACS → ⋮ → *Benutzerdefinierte Repositories* → `https://github.com/mbosssdev/ha-untis-notify`, Typ **Integration**.
2. *Untis Benachrichtigungen* installieren, Home Assistant neu starten, *Integration hinzufügen → Untis Benachrichtigungen*.

Nicht beides gleichzeitig verwenden – sonst gibt es zwei Kopien. (Das Add-on überschreibt nie eine neuere HACS-Version.)

## Einrichten

1. Nach dem Neustart: *Einstellungen → Geräte & Dienste* → bei **Entdeckt** *Untis Benachrichtigungen* → *Hinzufügen*
   (oder *Integration hinzufügen → Untis Benachrichtigungen*).
2. **Bei Untis anmelden** – eine von drei Möglichkeiten:
   - **QR-Code (empfohlen):** WebUntis im Browser → oben rechts **Profil** → **Freigaben** → „Zugriff über Untis Mobile“ → **Anzeigen**.
     Den QR-Code mit dem Handy scannen und den Text (`untis://…`) einfügen – oder die vier Werte darunter abtippen.
   - **Schule suchen + Benutzer/Passwort** wie auf webuntis.com.
   - **Vorhandene Untis-Integration** (z. B. *WebUntis (QR-Login)* oder *Untis*) weiterverwenden.
3. Nachrichten-Kanal wählen und optional gleich die Nummer für den Heimweg-Anruf eingeben.
4. Alles Weitere in der Seitenleiste unter **Untis**.

## Wo gebe ich was ein?

Alles in der Seitenleiste **Untis**:

| Was | Wo |
|---|---|
| **Untis-Login** | Tab **Untis-Konto** – QR-Code, Benutzer/Passwort oder vorhandene Integration; „Testen“ prüft die Anmeldung. |
| **Nummer, die angerufen wird** | Tab **Anrufe & Nachrichten** → Ablauf bearbeiten → **Nummern** (mit Ländervorwahl, z. B. `+43 664 1234567`) – oder **„Alle Mitglieder der WhatsApp-Gruppe anrufen“**: dann werden alle in der eigenen Untis-Gruppe nacheinander angerufen, neue Mitglieder automatisch (die Vorschau zeigt, wer angerufen würde). |
| **…und freigeben** | Im WhatsApp-Add-on (Seitenleiste *Untis WhatsApp*) unter **Anrufe → Erlaubte Rufnummern → Ausgehend** – nicht freigegebene Nummern werden nie angerufen. |
| **Wohin Nachrichten gehen** | Tab **Benachrichtigungen** → Kanal: WhatsApp (Nummer/Gruppe), Telegram (Bot, Chat-ID) oder Notify; „Testnachricht senden“. |
| **Erinnerungen, Änderungen** | Tab **Benachrichtigungen**. |
| **Eigene WhatsApp-Gruppe** | Tab **Benachrichtigungen** → Kanal WhatsApp → **Eigene WhatsApp-Gruppe**: Name + Mitglieder → *Gruppe erstellen*. Danach landen alle Untis-Nachrichten in dieser Gruppe – getrennt von z. B. Alarmanlagen-Meldungen. Mitglieder müssen im Add-on freigegeben sein; wer nicht direkt hinzugefügt werden kann, bekommt einen Einladungslink. |
| **Von welcher Nummer angerufen wird** | Das im Add-on gekoppelte WhatsApp-Konto. |
| **Warnung, wenn WhatsApp ausfällt** | Tab **Benachrichtigungen** → „Warnung, wenn WhatsApp nicht verbunden ist, an“ – z. B. die Home-Assistant-App am Handy. Zusätzlich erscheint eine Meldung unter *Einstellungen → Reparaturen*, und der Sensor **WhatsApp-Verbindung** zeigt den Status. |

Die Zugangsdaten werden – wie bei jeder Integration – nur in Home Assistant gespeichert.

## Einstellungen

### Benachrichtigungen (Seitenleiste *Untis* oder Eintrag → *Konfigurieren*)

**Kanal** – Nachrichten über Telegram (Bot und Chat-IDs wählbar),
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

### Anrufe & Nachrichten (Seitenleiste *Untis* oder Eintrag → ⋮ → *Ablauf hinzufügen*)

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

In allen Texten geht `**fett**` und `~~durchgestrichen~~` – das wird für WhatsApp, Telegram und die Handy-App jeweils passend umgewandelt.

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
