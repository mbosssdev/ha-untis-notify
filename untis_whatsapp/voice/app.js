"use strict";

const fs = require("node:fs/promises");
const path = require("node:path");
const { pathToFileURL } = require("node:url");
const { EventEmitter } = require("node:events");
const { baseRequire } = require("./base");
const { parseVoiceOptions } = require("./options");
const { CallController, withCalls } = require("./calls");
const { createVoiceApi, createVoiceIngress } = require("./routes");
const { RecordingStore } = require("./recordings");
const { Allowlist } = require("./allowlist");
const { installIntegration, notifyRestart, withUntisDiscovery } = require("./untis");
const { startAddon } = baseRequire("./runtime");
const { WhatsappClient, WhatsappDisconnectedError } = baseRequire("./whatsapp");

class OfflineClient extends EventEmitter {
  async disconnect() {}
  async logout() { throw new WhatsappDisconnectedError(); }
  async sendMessage() { throw new WhatsappDisconnectedError(); }
  get status() { return { connected:false, disconnected:true }; }
}

function isolatedHttpClient(client, { live }) {
  return { get(url, options) {
    if (!live) {
      return Promise.resolve({ data:{ready:false} });
    }
    return client.get(url, options);
  }, post(url, data, options) {
    // A live app owns messaging, events, and discovery together. Offline
    // simulation never contacts Home Assistant or takes over its integration.
    if (!live) {
      return Promise.resolve({ data:{} });
    }
    return client.post(url, data, options);
  } };
}

/**
 * Keep the add-on alive when the WhatsApp library rejects a promise nobody awaits
 * (e.g. "Connection Closed" while WhatsApp logs the linked device out). Without this,
 * Node exits and Home Assistant gets no messages until someone restarts the add-on.
 */
let rejectionGuard = false;
function installRejectionGuard(logger) {
  if (rejectionGuard) return;
  rejectionGuard = true;
  process.on("unhandledRejection", (reason) => {
    const message = reason instanceof Error ? reason.message : String(reason);
    logger.warn?.("Ignored unhandled WhatsApp error; the connection recovers on its own.", { error:message });
  });
}

async function startVoiceApp({
  rawOptions, optionsPath="/data/options.json", dataRoot="/data", logger=console, simulation=false,
  startAddonFn=startAddon, controllerOptions={},
  baileysLoader=() => import(pathToFileURL(baseRequire.resolve("@whiskeysockets/baileys")).href),
  readFile=fs.readFile, listenFn, recordingStore, installUntis=installIntegration, ...runtimeOptions
} = {}) {
  installRejectionGuard(logger);
  const raw = rawOptions || JSON.parse(await readFile(optionsPath,"utf8"));
  const options = parseVoiceOptions(raw, { simulation });
  // Bundled "Untis Benachrichtigungen" integration: keep /config/custom_components in sync.
  const untisEnabled = options.live && raw.untis_integration !== false;
  const untis = await installUntis({ enabled:untisEnabled, logger });
  const recordings = recordingStore || new RecordingStore({ ...options.recording, enabled:options.live && options.recording.enabled, logger });
  void recordings.start();
  const controller = new CallController(options, { logger, recordings, allowlist:new Allowlist(path.join(dataRoot || "/data", "call-allowlist.json")), ...controllerOptions });
  const runtimeLogger = new Proxy(logger, { get(target, key) {
    if (key === "info") return (message, ...facts) => target.info?.(!options.live && message === "WhatsApp add-on discovery registered."
      ? "Offline simulation discovery is disabled." : message, ...facts);
    const value = Reflect.get(target, key);
    return typeof value === "function" ? value.bind(target) : value;
  } });
  const express = baseRequire("express");
  const serverListen = listenFn || ((app, port) => new Promise((resolve,reject) => {
    const server = app.listen(port, () => resolve(server)); server.once("error",reject);
  }));
  let runtime;
  try {
    runtime = await startAddonFn({
      ...runtimeOptions, logger:runtimeLogger, dataRoot,
      additionalCapabilities:["make_call", "hang_up"],
      optionsLoader:async () => options.messaging,
      httpClient:isolatedHttpClient(withUntisDiscovery(runtimeOptions.httpClient || baseRequire("axios"),
        { enabled:untisEnabled, logger }), options),
      clientFactory:clientOptions => {
        if (!options.live) return new OfflineClient();
        const selected = !!(options.bridge.agent_id || options.bridge.tts_engine) && path.basename(clientOptions.path) === options.clientId;
        return new WhatsappClient({ ...clientOptions, ...(selected ? { baileys:withCalls(baileysLoader(),controller) } : {}) });
      },
      listenFn:(app,port,listenerOptions={}) => {
        const outer = express();
        outer.disable("x-powered-by");
        if (Object.hasOwn(listenerOptions, "apiToken")) {
          const { apiToken } = listenerOptions;
          if (!apiToken) throw new Error("Internal API authentication is required.");
          outer.use("/voice",createVoiceApi(controller,apiToken));
        } else {
          outer.use("/voice",createVoiceIngress(controller));
        }
        // Both original routers finish with a catch-all; mount additive routes first.
        outer.use(app);
        return serverListen(outer,port);
      },
    });
  } catch (error) {
    await controller.close();
    recordings.close();
    throw error;
  }
  if (untisEnabled && ["installed", "updated"].includes(untis.status)) {
    // Home Assistant may still be starting: retry the restart hint for a few minutes.
    void (async () => {
      for (let attempt = 0; attempt < 10; attempt += 1) {
        if (await notifyRestart(untis, { httpClient:runtimeOptions.httpClient || baseRequire("axios"), logger })) return;
        await new Promise(resolve => setTimeout(resolve, 30000).unref?.());
      }
    })();
  }
  let closing;
  return { ...runtime, voice:controller, untis, close:() => closing ||= (async () => {
    await controller.close();
    recordings.close();
    await runtime.close();
  })() };
}

module.exports = { startVoiceApp, OfflineClient, isolatedHttpClient };
