"use strict";

/**
 * Bundled Home Assistant integration "Untis Benachrichtigungen" (untis_notify).
 *
 * The add-on ships the integration and keeps /config/custom_components/untis_notify in sync with it,
 * so users install one thing only. Home Assistant picks it up after its next restart; the add-on then
 * announces itself through Supervisor discovery so the setup shows up under "Discovered".
 */

const fs = require("node:fs/promises");
const path = require("node:path");
const crypto = require("node:crypto");

const DOMAIN = "untis_notify";
const NOTIFICATION_ID = "untis_notify_installed";

async function readVersion(dir) {
  try {
    const manifest = JSON.parse(await fs.readFile(path.join(dir, "manifest.json"), "utf8"));
    return typeof manifest.version === "string" ? manifest.version : null;
  } catch {
    return null;
  }
}

/** Compare dotted versions numerically ("0.10.0" > "0.9.1"). */
function compareVersions(a, b) {
  const pa = String(a).split(/[.-]/).map(x => Number.parseInt(x, 10) || 0);
  const pb = String(b).split(/[.-]/).map(x => Number.parseInt(x, 10) || 0);
  for (let i = 0; i < Math.max(pa.length, pb.length); i += 1) {
    if ((pa[i] || 0) !== (pb[i] || 0)) return (pa[i] || 0) > (pb[i] || 0) ? 1 : -1;
  }
  return 0;
}

async function copyTree(source, target) {
  await fs.mkdir(target, { recursive: true });
  for (const entry of await fs.readdir(source, { withFileTypes: true })) {
    if (entry.name === "__pycache__" || entry.name.startsWith(".")) continue;
    const from = path.join(source, entry.name);
    const to = path.join(target, entry.name);
    if (entry.isDirectory()) await copyTree(from, to);
    else if (entry.isFile()) await fs.copyFile(from, to);
  }
}

/**
 * Install or update the integration. Returns { status: "disabled"|"unavailable"|"current"|"installed"|"updated", version }.
 * Never throws: a broken /config must not keep WhatsApp from starting.
 */
async function installIntegration({ enabled = true, source = "/app/untis_notify", configRoot = "/config", logger = console } = {}) {
  if (!enabled) return { status:"disabled" };
  const version = await readVersion(source);
  if (!version) return { status:"unavailable" };
  const root = path.join(configRoot, "custom_components");
  const target = path.join(root, DOMAIN);
  try {
    await fs.access(configRoot);
    const installed = await readVersion(target);
    if (installed && compareVersions(installed, version) >= 0) {
      // Same or newer (e.g. installed through HACS): never downgrade.
      return { status:"current", version:installed };
    }
    await fs.mkdir(root, { recursive: true });
    // Copy next to the target first, then swap, so Home Assistant never sees a half-written folder.
    const temp = path.join(root, `.${DOMAIN}.${crypto.randomBytes(4).toString("hex")}.tmp`);
    const old = path.join(root, `.${DOMAIN}.${crypto.randomBytes(4).toString("hex")}.old`);
    await copyTree(source, temp);
    let hadOld = false;
    try {
      await fs.rename(target, old);
      hadOld = true;
    } catch (error) {
      if (error.code !== "ENOENT") throw error;
    }
    await fs.rename(temp, target);
    if (hadOld) await fs.rm(old, { recursive: true, force: true });
    logger.info?.(`Untis Benachrichtigungen ${version} ${installed ? "aktualisiert" : "installiert"}.`);
    return { status:installed ? "updated" : "installed", version, previous:installed };
  } catch (error) {
    logger.warn?.("Untis Benachrichtigungen konnte nicht installiert werden.", { error:error.message });
    return { status:"unavailable", version };
  }
}

/** Ask the user (persistent notification) to restart Home Assistant once. */
async function notifyRestart(result, { httpClient, token = process.env.SUPERVISOR_TOKEN, logger = console } = {}) {
  if (!["installed", "updated"].includes(result.status) || !httpClient || !token) return false;
  const message = result.status === "installed"
    ? `**Untis Benachrichtigungen ${result.version}** wurde mit dem WhatsApp-Add-on installiert.\n\n` +
      "Bitte Home Assistant **neu starten** (Einstellungen → System → ⏻ Neu starten). Danach erscheint " +
      "„Untis Benachrichtigungen“ unter Einstellungen → Geräte & Dienste → **Entdeckt**."
    : `**Untis Benachrichtigungen** wurde auf **${result.version}** aktualisiert. ` +
      "Bitte Home Assistant neu starten, damit die neue Version geladen wird.";
  try {
    await httpClient.post("http://supervisor/core/api/services/persistent_notification/create",
      { notification_id:NOTIFICATION_ID, title:"Untis Benachrichtigungen", message },
      { headers:{ Authorization:`Bearer ${token}` }, timeout:10000 });
    return true;
  } catch {
    // Home Assistant may still be starting; the files are in place anyway.
    logger.info?.("Hinweis zum Neustart konnte nicht angezeigt werden.");
    return false;
  }
}

/**
 * Wrap the Supervisor HTTP client: whenever the add-on registers its "whatsapp" discovery,
 * register the same connection for untis_notify as well.
 */
function withUntisDiscovery(httpClient, { enabled = true, logger = console } = {}) {
  if (!enabled) return httpClient;
  return { ...httpClient, get:httpClient.get.bind(httpClient), async post(url, data, options) {
    const result = await httpClient.post(url, data, options);
    if (url === "http://supervisor/discovery" && data?.service === "whatsapp") {
      try {
        await httpClient.post(url, { ...data, service:DOMAIN }, options);
      } catch {
        logger.info?.("Discovery für Untis Benachrichtigungen fehlgeschlagen.");
      }
    }
    return result;
  } };
}

module.exports = { installIntegration, notifyRestart, withUntisDiscovery, readVersion, compareVersions, DOMAIN };
