"use strict";

// createGroup() of the call controller, with the base-image modules stubbed out.
const test = require("node:test");
const assert = require("node:assert/strict");
const Module = require("node:module");
const path = require("node:path");

const stubs = {
  "./process": { JsonProcess:class {}, childEnvironment:() => ({}) },
  "./wire": { encodeNode:x => x, decodeNode:x => x, decodeBytes:x => x },
  "./options": {
    userJid:v => v,
    sameUser:(a, b) => String(a).replace(/:\d+@/, "@") === String(b).replace(/:\d+@/, "@"),
  },
  "./greetings.json": [],
};
const load = Module._load;
Module._load = function (request, parent, isMain) {
  if (parent && parent.filename && parent.filename.endsWith(path.join("voice", "calls.js")) && request in stubs) return stubs[request];
  return load.call(this, request, parent, isMain);
};
const { CallController } = require("../../untis_whatsapp/voice/calls");
Module._load = load;

function fakeController({ allowed = ["436641234567@s.whatsapp.net"], participants = 2 } = {}) {
  const log = [];
  const socket = {
    groupCreate:async (subject, members) => { log.push(["create", subject, members]);
      return { id:"120363000000000001@g.us", participants:Array.from({ length:participants }, (_, i) => ({ id:`${i}@lid` })) }; },
    groupUpdateDescription:async (jid, d) => log.push(["desc", jid, d]),
    groupSettingUpdate:async (jid, s) => log.push(["setting", jid, s]),
    groupInviteCode:async () => "INVITE123",
    sendMessage:async (jid, msg) => log.push(["send", jid, msg.text]),
  };
  const self = Object.create(CallController.prototype);
  Object.assign(self, { connected:true, socket, allowlist:{ outgoing:allowed }, setTimeout, clearTimeout });
  return { self, log };
}

test("creates an announcement group with the allowed member", async () => {
  const { self, log } = fakeController();
  const r = await self.createGroup({ subject:"🎒 Untis – Max", members:["436641234567@s.whatsapp.net"], description:"Nur Untis" });
  assert.deepEqual(r, { status:"created", jid:"120363000000000001@g.us", subject:"🎒 Untis – Max", participants:2, invited:[] });
  assert.deepEqual(log.map(x => x[0]), ["create", "desc", "setting"]);
  assert.equal(log[2][2], "announcement");
});

test("sends an invite link when the member could not be added", async () => {
  const { self, log } = fakeController({ participants:1 });
  const r = await self.createGroup({ subject:"Untis", members:["436641234567@s.whatsapp.net"], announce:false });
  assert.deepEqual(r.invited, ["436641234567@s.whatsapp.net"]);
  const sent = log.find(x => x[0] === "send");
  assert.match(sent[2], /chat\.whatsapp\.com\/INVITE123/);
  assert.ok(!log.some(x => x[0] === "setting"));
});

test("refuses members that are not on the outgoing allowlist", async () => {
  const { self, log } = fakeController({ allowed:["439999999999@s.whatsapp.net"] });
  await assert.rejects(self.createGroup({ subject:"Untis", members:["436641234567@s.whatsapp.net"] }), /recipient_not_allowed/);
  assert.equal(log.length, 0);
});

test("needs a connected WhatsApp account", async () => {
  const { self } = fakeController();
  self.connected = false;
  await assert.rejects(self.createGroup({ subject:"x", members:["436641234567@s.whatsapp.net"] }), /not connected/);
});
