import assert from "node:assert/strict";
import { test } from "node:test";
import { publishWebcam } from "../src/lib/whip.ts";

test("only an active broadcast can start the authenticated WHIP publisher", async () => {
  let script;
  const sessions = [];
  globalThis.document = {
    createElement: () => ({}),
    head: { append: (element) => (script = element) },
  };
  globalThis.MediaMTXWebRTCPublisher = class {
    constructor(options) {
      sessions.push(options);
    }
    close() {
      sessions.pop();
    }
  };

  const credentials = {
    username: "A+B",
    password: "publish", // pragma: allowlist secret
    stream_ro_password: "read", // pragma: allowlist secret
  };
  const stream = {};
  const statuses = [];
  const start = () =>
    publishWebcam("mtx.example.org", credentials, stream, 2500, (s) =>
      statuses.push(s),
    );
  const cancel = start();
  cancel();
  assert.equal(script.src, "https://mtx.example.org:9889/publisher.js");
  assert.match(script.integrity, /^sha384-/);
  script.onload();
  await Promise.resolve();
  assert.equal(sessions.length, 0);

  const stop = start();
  await Promise.resolve();
  const [session] = sessions;
  assert.equal(
    session.url,
    "https://mtx.example.org:9889/live/ipcam/A%2BB/webcam/whip",
  );
  assert.equal(session.stream, stream);
  assert.equal(session.user, credentials.username);
  assert.equal(session.pass, credentials.password);
  assert.equal(session.videoCodec, "h264/90000");
  session.onConnected();
  session.onError("peer connection closed, retrying in some seconds");
  session.onError("Error: bad status code 401, retrying in some seconds");
  assert.deepEqual(statuses, ["live", "reconnecting", "authError"]);
  stop();
  assert.equal(sessions.length, 0);
});
