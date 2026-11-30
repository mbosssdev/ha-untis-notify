"use strict";

// Persistent call allowlists edited only from the Home Assistant ingress Web UI.
// Outgoing: calls are refused unless the recipient is listed (empty list = no outgoing calls).
// Incoming: listed numbers are answered in addition to the add-on's allowed_callers option.

const fs = require("node:fs");
const path = require("node:path");

const MAX_ENTRIES = 50;
const LID = /^[1-9]\d{4,30}@lid$/;

/** Turn "+43 664 123", "0043664123", a phone JID or a LID into a user JID, or throw. */
function normalizeEntry(value) {
  if (typeof value !== "string") throw new TypeError("Invalid number.");
  const text = value.trim();
  if (LID.test(text)) return text;
  const jid = /^(\d{6,15})@s\.whatsapp\.net$/.exec(text);
  if (jid) return jid[1] + "@s.whatsapp.net";
  if (!/^[+0-9 ()./-]+$/.test(text)) throw new TypeError(`"${text.slice(0, 40)}" ist keine gültige Rufnummer.`);
  let digits = text.replace(/\D/g, "");
  if (text.startsWith("00")) digits = digits.slice(2);
  else if (!text.startsWith("+") && digits.startsWith("0")) throw new TypeError(`"${text.slice(0, 40)}": Bitte mit Ländervorwahl angeben, z. B. +43…`);
  if (!/^[1-9]\d{5,14}$/.test(digits)) throw new TypeError(`"${text.slice(0, 40)}" ist keine gültige Rufnummer.`);
  return digits + "@s.whatsapp.net";
}

function normalizeList(values) {
  if (!Array.isArray(values)) throw new TypeError("Expected a list of numbers.");
  const result = [...new Set(values.filter(value => typeof value === "string" && value.trim()).map(normalizeEntry))];
  if (result.length > MAX_ENTRIES) throw new TypeError(`Höchstens ${MAX_ENTRIES} Einträge pro Liste.`);
  return result;
}

class Allowlist {
  constructor(file = "/data/call-allowlist.json") {
    this.file = file;
    this.outgoing = [];
    this.incoming = [];
    this.version = 0;
    try {
      const saved = JSON.parse(fs.readFileSync(file, "utf8"));
      this.outgoing = normalizeList(saved.outgoing ?? []);
      this.incoming = normalizeList(saved.incoming ?? []);
    } catch { /* Missing or unreadable file: start empty, which blocks outgoing calls. */ }
  }

  snapshot() { return { outgoing:[...this.outgoing], incoming:[...this.incoming] }; }

  update({ outgoing, incoming }) {
    const next = { outgoing:normalizeList(outgoing), incoming:normalizeList(incoming) };
    fs.mkdirSync(path.dirname(this.file), { recursive:true });
    const tmp = this.file + ".tmp";
    fs.writeFileSync(tmp, JSON.stringify(next, null, 2), { mode:0o600 });
    fs.renameSync(tmp, this.file);
    this.outgoing = next.outgoing;
    this.incoming = next.incoming;
    this.version += 1;
    return this.snapshot();
  }
}

module.exports = { Allowlist, normalizeEntry, normalizeList };
