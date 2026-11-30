"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs/promises");
const os = require("node:os");
const path = require("node:path");
const { installIntegration, notifyRestart, withUntisDiscovery } = require("../../untis_whatsapp/voice/untis");

const quiet = { info() {}, warn() {} };

async function fixture(version) {
  const root = await fs.mkdtemp(path.join(os.tmpdir(), "untis-"));
  const source = path.join(root, "src");
  await fs.mkdir(path.join(source, "translations"), { recursive: true });
  await fs.writeFile(path.join(source, "manifest.json"), JSON.stringify({ domain:"untis_notify", version }));
  await fs.writeFile(path.join(source, "__init__.py"), "# v" + version);
  await fs.writeFile(path.join(source, "translations", "de.json"), "{}");
  await fs.mkdir(path.join(source, "__pycache__"));
  await fs.writeFile(path.join(source, "__pycache__", "x.pyc"), "");
  const config = path.join(root, "config");
  await fs.mkdir(config);
  return { root, source, config, target:path.join(config, "custom_components", "untis_notify") };
}

test("installs, keeps current and updates the integration", async () => {
  const f = await fixture("0.3.0");
  let result = await installIntegration({ source:f.source, configRoot:f.config, logger:quiet });
  assert.deepEqual(result, { status:"installed", version:"0.3.0", previous:null });
  assert.equal(await fs.readFile(path.join(f.target, "__init__.py"), "utf8"), "# v0.3.0");
  assert.equal(await fs.readFile(path.join(f.target, "translations", "de.json"), "utf8"), "{}");
  await assert.rejects(fs.access(path.join(f.target, "__pycache__")));

  result = await installIntegration({ source:f.source, configRoot:f.config, logger:quiet });
  assert.equal(result.status, "current");

  await fs.writeFile(path.join(f.target, "stale.py"), "old");
  await fs.writeFile(path.join(f.source, "manifest.json"), JSON.stringify({ version:"0.4.0" }));
  result = await installIntegration({ source:f.source, configRoot:f.config, logger:quiet });
  assert.equal(result.status, "updated");
  assert.equal(result.previous, "0.3.0");
  await assert.rejects(fs.access(path.join(f.target, "stale.py")));  // old folder replaced
  const leftovers = (await fs.readdir(path.join(f.config, "custom_components"))).filter(n => n !== "untis_notify");
  assert.deepEqual(leftovers, []);
});

test("disabled or missing config does not throw", async () => {
  const f = await fixture("0.3.0");
  assert.equal((await installIntegration({ enabled:false, source:f.source, configRoot:f.config })).status, "disabled");
  const r = await installIntegration({ source:f.source, configRoot:path.join(f.root, "nope"), logger:quiet });
  assert.equal(r.status, "unavailable");
  assert.equal((await installIntegration({ source:path.join(f.root, "none"), configRoot:f.config })).status, "unavailable");
});

test("whatsapp discovery is mirrored for untis_notify", async () => {
  const posts = [];
  const client = { get:async () => ({}), post:async (url, data) => { posts.push([url, data]); return { data:{} }; } };
  const wrapped = withUntisDiscovery(client, { logger:quiet });
  await wrapped.post("http://supervisor/discovery", { service:"whatsapp", config:{ host:"h", port:3000, api_token:"t" } });
  await wrapped.post("http://supervisor/other", { service:"whatsapp" });
  assert.deepEqual(posts.map(p => [p[0], p[1].service]), [
    ["http://supervisor/discovery", "whatsapp"],
    ["http://supervisor/discovery", "untis_notify"],
    ["http://supervisor/other", "whatsapp"],
  ]);
  assert.equal(posts[1][1].config.api_token, "t");
  assert.equal(withUntisDiscovery(client, { enabled:false }), client);
});

test("restart hint goes to Home Assistant only after a change", async () => {
  const posts = [];
  const client = { post:async (url, data) => { posts.push([url, data]); } };
  assert.equal(await notifyRestart({ status:"current" }, { httpClient:client, token:"x" }), false);
  assert.equal(await notifyRestart({ status:"installed", version:"0.3.0" }, { httpClient:client, token:"x" }), true);
  assert.equal(posts[0][0], "http://supervisor/core/api/services/persistent_notification/create");
  assert.match(posts[0][1].message, /neu starten/);
  const failing = { post:async () => { throw new Error("down"); } };
  assert.equal(await notifyRestart({ status:"updated", version:"1" }, { httpClient:failing, token:"x", logger:quiet }), false);
});

test("never downgrades a newer installed version (e.g. from HACS)", async () => {
  const { compareVersions } = require("../../untis_whatsapp/voice/untis");
  assert.equal(compareVersions("0.10.0", "0.9.1"), 1);
  assert.equal(compareVersions("0.3.0", "0.3.0"), 0);
  const f = await fixture("0.3.0");
  await fs.mkdir(f.target, { recursive:true });
  await fs.writeFile(path.join(f.target, "manifest.json"), JSON.stringify({ version:"0.4.0" }));
  const result = await installIntegration({ source:f.source, configRoot:f.config, logger:quiet });
  assert.deepEqual(result, { status:"current", version:"0.4.0" });
});
