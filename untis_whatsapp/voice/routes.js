"use strict";

const { baseRequire } = require("./base");
const express = baseRequire("express");
const { createApiAuth } = baseRequire("./api");
const { createIngressGuard, normalizeBaseHref, renderWebUi } = baseRequire("./webui");
const { userJid } = require("./options");
const { normalizeList } = require("./allowlist");

/** Validate a single byte range for seekable WAV responses, returning null for invalid input. */
function recordingRange(header, size) {
  if (!header) return { start:0, end:size - 1, partial:false };
  const match = /^bytes=(\d*)-(\d*)$/.exec(header);
  if (!match || (!match[1] && !match[2])) return null;
  if (match.slice(1).some(part => part && !Number.isSafeInteger(Number(part)))) return null;
  const start = match[1] ? Number(match[1]) : Math.max(0, size - Number(match[2]));
  const end = match[1] && match[2] ? Math.min(size - 1, Number(match[2])) : size - 1;
  if (!Number.isSafeInteger(start) || !Number.isSafeInteger(end) || start < 0 || start > end || start >= size || (!match[1] && Number(match[2]) === 0)) return null;
  return { start, end, partial:true };
}

/** Build voice routes for wrappers that enforce API authentication or the ingress guard. */
function voiceRoutes(controller, { allowlistWritable = false } = {}) {
  const router = express.Router();
  router.use(express.json({ limit:"4kb", strict:true }));
  router.use((_req, res, next) => { res.set("Cache-Control", "no-store"); next(); });
  router.get("/status", (_req, res) => res.json(controller.status()));
  router.get("/recordings", (_req, res, next) => {
    void (async () => res.json({ ...(controller.recordings?.status() || { enabled:false, retention_days:30 }),
      recordings:await controller.recordings?.list() || [] }))().catch(next);
  });
  router.get("/recordings/:filename", (req, res, next) => {
    void (async () => {
      const file = await controller.recordings?.open(req.params.filename);
      if (!file) { res.status(404).json({ error:{ code:"recording_unavailable", message:"This recording is unavailable or has expired." } }); return; }
      const size = file.metadata.size_bytes;
      const range = recordingRange(req.get("range"), size);
      if (!range) { await file.handle.close(); res.status(416).set("Content-Range", `bytes */${size}`).end(); return; }
      res.status(range.partial ? 206 : 200).set({ "Content-Type":"audio/wav", "Accept-Ranges":"bytes", "Cache-Control":"no-store",
        "X-Content-Type-Options":"nosniff", "Content-Length":String(range.end - range.start + 1),
        "Content-Disposition":`${req.query.download === "1" ? "attachment" : "inline"}; filename="${file.metadata.filename}"`,
        ...(range.partial ? { "Content-Range":`bytes ${range.start}-${range.end}/${size}` } : {}) });
      if (req.method === "HEAD") { await file.handle.close(); res.end(); return; }
      const stream = file.handle.createReadStream({ start:range.start, end:range.end, autoClose:true });
      res.on("close", () => stream.destroy());
      stream.on("error", () => res.destroy());
      stream.pipe(res);
    })().catch(next);
  });
  router.get("/allowlist", (_req, res) => res.json(controller.allowlist ? controller.allowlist.snapshot() : { outgoing:[], incoming:[], disabled:true }));
  if (allowlistWritable) {
    // Only the Home Assistant ingress UI (admin) may change who can be called.
    router.post("/allowlist", (req, res) => {
      const body = req.body;
      if (!controller.allowlist || !body || Array.isArray(body) || Object.keys(body).some(key => !["outgoing", "incoming"].includes(key))) {
        res.status(400).json({ error:{ code:"invalid_request", message:"Ungültige Anfrage." } }); return;
      }
      try {
        normalizeList(body.outgoing ?? []); normalizeList(body.incoming ?? []);
      } catch (error) {
        res.status(400).json({ error:{ code:"invalid_number", message:error.message } }); return;
      }
      try { res.json(controller.allowlist.update({ outgoing:body.outgoing ?? [], incoming:body.incoming ?? [] })); }
      catch { res.status(500).json({ error:{ code:"save_failed", message:"Die Liste konnte nicht gespeichert werden." } }); }
    });
  }
  router.post("/call", (req, res, next) => {
    if (!req.body || Array.isArray(req.body) || Object.keys(req.body).some(key => !["to", "clientId", "message"].includes(key)) || typeof req.body.to !== "string" ||
      (req.body.message !== undefined && (typeof req.body.message !== "string" || !req.body.message.trim() || req.body.message.length > 1000))) {
      res.status(400).json({ error:{ code:"invalid_request", message:"Provide one WhatsApp user JID in to." } });
      return;
    }
    if (req.body.clientId !== undefined && req.body.clientId !== controller.options.clientId) {
      res.status(400).json({ error:{ code:"client_not_found", message:"Select the account configured for voice calls." } }); return;
    }
    try { userJid(req.body.to); } catch { res.status(400).json({error:{code:"invalid_request",message:"Provide one WhatsApp user JID."}}); return; }
    void controller.dial(req.body.to, { message:req.body.message }).then(result => res.json(result)).catch(next);
  });
  router.post("/group", (req, res, next) => {
    const body = req.body;
    const keys = ["clientId", "subject", "members", "description", "announce"];
    if (!body || Array.isArray(body) || Object.keys(body).some(key => !keys.includes(key)) ||
      typeof body.subject !== "string" || !body.subject.trim() || body.subject.length > 100 ||
      !Array.isArray(body.members) || !body.members.length || body.members.length > 20 ||
      (body.description !== undefined && (typeof body.description !== "string" || body.description.length > 500)) ||
      (body.announce !== undefined && typeof body.announce !== "boolean")) {
      res.status(400).json({ error:{ code:"invalid_request", message:"Ungültige Gruppen-Anfrage." } }); return;
    }
    if (body.clientId !== undefined && body.clientId !== controller.options.clientId) {
      res.status(400).json({ error:{ code:"client_not_found", message:"Select the account configured for voice calls." } }); return;
    }
    try { body.members.forEach(member => userJid(member)); } catch {
      res.status(400).json({ error:{ code:"invalid_request", message:"Mitglieder als WhatsApp-JID angeben." } }); return;
    }
    void controller.createGroup({ subject:body.subject.trim(), members:[...new Set(body.members)],
      description:body.description || "", announce:body.announce !== false }).then(result => res.json(result)).catch(next);
  });
  router.post("/hangup", (req, res, next) => {
    if (!req.body || Array.isArray(req.body) || Object.keys(req.body).some(key => key !== "clientId")) {
      res.status(400).json({ error:{ code:"invalid_request", message:"Provide only the calling account." } }); return;
    }
    if (req.body.clientId !== undefined && req.body.clientId !== controller.options.clientId) {
      res.status(400).json({ error:{ code:"client_not_found", message:"Select the account configured for voice calls." } }); return;
    }
    void controller.end().then(() => res.json({ status:"ended" })).catch(next);
  });
  router.use((error, _req, res, _next) => {
    if (error?.code === "recipient_not_allowed") {
      res.status(403).json({ error:{ code:"recipient_not_allowed", message:"Diese Nummer steht nicht auf der Liste der erlaubten ausgehenden Rufnummern." } }); return;
    }
    if (_req.path === "/group") {
      const code = typeof error?.code === "string" ? error.code : "group_failed";
      res.status(Number.isInteger(error?.status) && error.status >= 400 ? error.status : 502)
        .json({ error:{ code, message:`Gruppe konnte nicht erstellt werden: ${error?.message || "unbekannter Fehler"}` } }); return;
    }
    const status = error?.type === "entity.parse.failed" || error instanceof TypeError ? 400 : [409, 503].includes(error?.status) ? error.status : 503;
    res.status(status).json({ error:{ code:"voice_unavailable", message:"The voice request could not complete. Check connection and voice settings." } });
  });
  return router;
}

/** Protect controller actions and recordings with the internal API credential. */
function createVoiceApi(controller, sharedSecret) {
  const router = express.Router();
  router.use(createApiAuth(sharedSecret));
  router.use(voiceRoutes(controller));
  return router;
}

/**
 * Render the shared account workspace with its Calls view selected.
 *
 * Kept for callers of the legacy renderer; HTTP entry points redirect to the
 * root workspace so its assets and account controls use one ingress base.
 * @param {string} ingressPath Home Assistant's ingress prefix, if present.
 * @returns {string} The unified workspace HTML.
 */
function renderVoiceUi(ingressPath) {
  return renderWebUi({ ingressPath, initialView:"calls" });
}

/** Return a local workspace URL without trusting an arbitrary redirect header. */
function voiceWorkspaceLocation(req) {
  const base = normalizeBaseHref(req.get("x-ingress-path"));
  // Backslashes can be interpreted as authority separators by browsers. Query,
  // fragment, and control characters cannot belong to an ingress prefix.
  const local = base.startsWith("/") && !base.startsWith("//") && !/[\\?#\u0000-\u0020]/.test(base);
  return `${local ? base : "/"}?view=calls`;
}

/** Guard voice endpoints and redirect legacy page navigation to the shared Calls view. */
function createVoiceIngress(controller, { allowedIngressAddress } = {}) {
  const router = express.Router();
  router.use(createIngressGuard(allowedIngressAddress));
  router.use((_req, res, next) => { res.set("Cache-Control", "no-store"); next(); });
  router.get("/", (req, res) => res.redirect(302, voiceWorkspaceLocation(req)));
  router.use(voiceRoutes(controller, { allowlistWritable:true }));
  return router;
}

module.exports = { createVoiceApi, createVoiceIngress, renderVoiceUi, recordingRange };
