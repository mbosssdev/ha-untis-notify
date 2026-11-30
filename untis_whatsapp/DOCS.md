# Untis Benachrichtigungen + WhatsApp

Alles in einem Add-on:

- **WhatsApp-Anrufe**, die einen Text mit jeder Home-Assistant-TTS-Engine vorlesen (Piper, Google, Microsoft …, kein OpenAI),
  plus WhatsApp-Nachrichten.
- Die Integration **Untis Benachrichtigungen**: Erinnerungen an Stunden, Stundenplan-Änderungen und beliebig viele
  geplante Anrufe/Nachrichten mit Hausübungen, Prüfungen und Stundenplan – z. B. am Heimweg nach der Schule.

## Einrichten

1. Optionen: `voice_calls.calling_account` = `default` (oder deine Konto-ID), `voice_calls.tts_engine` = z. B. `tts.piper`,
   optional `tts_language` = `de`. Add-on starten.
2. Web-UI öffnen und WhatsApp koppeln (QR-Code oder Link-Code). Von diesem Konto kommen die Anrufe.
3. **Anrufe → Erlaubte Rufnummern → Ausgehend**: jede Nummer eintragen, die angerufen werden darf (mit Ländervorwahl).
4. Das Add-on installiert die Integration und zeigt einen Hinweis → **Home Assistant neu starten**.
5. *Einstellungen → Geräte & Dienste → Entdeckt → Untis Benachrichtigungen → Hinzufügen*: Stundenplan-Kalender,
   Hausübungen und Nachrichten-Kanal wählen, optional gleich den Heimweg-Anruf mit deiner Nummer anlegen.
6. Weitere Anrufe/Nachrichten: beim Eintrag ⋮ → **Ablauf hinzufügen**.

Die Untis-Anmeldung selbst passiert in einer WebUntis-Integration (z. B. *WebUntis (QR-Login)* oder *Untis*).

Anleitung mit allen Einstellungen: <https://github.com/mbosssdev/ha-untis-notify#readme>

## Option `untis_integration`

An (Standard): das Add-on legt die Integration nach `/config/custom_components/untis_notify` und aktualisiert sie bei
Add-on-Updates (nie auf eine ältere Version). Aus: nichts wird angefasst.

## Für Automationen

```yaml
action: untis_notify.call          # beliebigen Text vorlesen lassen
data:
  to: "+436641234567"
  message: "Vergiss den Turnbeutel nicht!"
```

Wenn ein Anruf endet, gibt es das Ereignis `whatsapp_tts_call_ended` mit `answered`, `reason`, `duration_seconds`, `to`.

## Herkunft

Basiert auf [moryoav/ha-addons](https://github.com/moryoav/ha-addons) 3.5.0 (MIT) und
[mbosssdev/ha-whatsapp-tts](https://github.com/mbosssdev/ha-whatsapp-tts).
