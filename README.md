# Untis Benachrichtigungen für Home Assistant

Erinnerungen zum WebUntis-Stundenplan per **Telegram, WhatsApp oder Handy-App** – und ein
**WhatsApp-Anruf, der dir die Hausübungen vorliest**, z. B. am Heimweg nach der Schule.

Alles wird in der Oberfläche eingerichtet, ohne YAML oder Automationen.

## Was es macht

| Funktion | Beispiel |
|---|---|
| Stunde beginnt bald | 📚 *Netzwerktechnik in 5 Minuten* – Raum, Lehrer, wie viele Stunden noch, wann Schluss ist |
| Halbzeit | ⏳ *Halbzeit: Deutsch* – noch 25 Minuten, Ende um 15:05 |
| Stunde endet bald | 🔔 *Deutsch endet in 5 Minuten* – was danach kommt, oder 🎉 Schluss |
| Stundenplan geändert | ⚠️ Tabelle mit Raum-/Lehrer-/Fachwechseln, Entfall, neuen und gestrichenen Stunden (nächste 7 Tage) |
| Hausübungs-Übersicht | 📝 jeden Tag zu einer Uhrzeit, für die nächsten *n* Tage, inkl. überfällige |
| **Hausübungs-Anruf** | 📞 WhatsApp ruft an und liest vor: *„Du hast 2 Hausübungen in den nächsten 3 Tagen. Morgen in Deutsch: …“* – entweder zu einer festen Uhrzeit oder **X Minuten nach der letzten Stunde** (am Heimweg) |

Abgesagte Stunden („entfällt“, „Ausfall“) werden übersprungen, parallele Gruppen (zwei Lehrer / zwei Räume) zusammengefasst.
Fachkürzel aus der Hausübungsliste („D“, „AM“) werden automatisch zu „Deutsch“, „Angewandte Mathematik“, damit der Anruf gut klingt.

## Voraussetzungen

- Eine WebUntis-Integration, die einen **Stundenplan-Kalender** liefert, z. B.
  [WebUntis (QR-Login)](https://github.com/NiklasM-foss/ha-webuntis-qr) oder
  [Untis](https://github.com/JonasJoKuJonas/homeassistant-WebUntis).
- Für Hausübungen: der Sensor *Hausübungsliste* der Untis-Integration (Attribut `homeworks`) **oder** ein Hausübungs-Kalender.
- Für Nachrichten: Telegram-Bot, WhatsApp oder ein `notify`-Dienst (z. B. die Companion-App).
- Für den Anruf: das Add-on **[WhatsApp (TTS Calls)](https://github.com/mbosssdev/ha-whatsapp-tts)** mit einer TTS-Engine
  (z. B. `tts.piper`) und die **WhatsApp**-Integration (Dienst `whatsapp.make_call`).
  Die angerufene Nummer muss im Add-on unter **Anrufe → Erlaubte Rufnummern → Ausgehend** stehen.

## Installation

1. Marketplace/HACS → ⋮ → *Benutzerdefinierte Repositories* → `https://github.com/mbosssdev/ha-untis-notify`, Typ **Integration**.
2. „Untis Benachrichtigungen“ installieren, Home Assistant neu starten.
3. *Einstellungen → Geräte & Dienste → Integration hinzufügen → Untis Benachrichtigungen*.

Ohne HACS: den Ordner `custom_components/untis_notify` nach `/config/custom_components/` kopieren.

Für mehrere Kinder einfach die Integration mehrfach hinzufügen (ein Eintrag pro Stundenplan).
Alle Einstellungen lassen sich später unter *Konfigurieren* ändern.

## Entitäten

Pro Eintrag ein Gerät mit:

- Sensor **Hausübungen** – Anzahl offener Hausübungen; Attribute `speech` (Anruftext), `message`, `items`, `overdue`
- Sensor **Nächster Anruf** – wann der nächste automatische Anruf kommt
- Sensor **Letzter Anruf** – `ok` / `fehler`, mit Text und Fehlermeldung
- Buttons **Hausübungen jetzt anrufen** und **Hausübungen jetzt senden**

## Dienste

```yaml
action: untis_notify.call_homework   # sofort anrufen
data:
  to: "+436641234567"   # optional, sonst die eingestellte Nummer
  days: 3               # optional
```

`untis_notify.send_homework` schickt die Übersicht als Nachricht, `untis_notify.refresh` liest alles neu.
Nach jedem Anruf wird das Ereignis `untis_notify_call` (mit `success`, `to`, `message`, `error`) ausgelöst –
damit lässt sich z. B. bei einem Fehler nochmal anrufen.

## Länge des Anruftexts

Das WhatsApp-Add-on liest derzeit maximal **300 Zeichen** vor. Ist die Liste länger, wird gekürzt
(„… Und 2 weitere, siehe Nachricht.“) und die komplette Liste zusätzlich als Nachricht geschickt.
Ab Add-on-Version mit höherem Limit kann die *maximale Textlänge* in den Optionen bis 1000 erhöht werden.

## Umstieg von den eigenen Automationen

Wer bisher die Automationen „Untis – Stunde in 5 Minuten“, „Halbzeit der Stunde“, „5 Minuten vor Stundenende“
und „Stundenplan geändert“ nutzt: nach dem Einrichten diese Automationen deaktivieren, sonst kommt jede Nachricht doppelt.
Der Template-Sensor `untis_plan_snapshot` wird nicht mehr gebraucht.

## Lizenz

MIT
