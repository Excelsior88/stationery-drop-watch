import assert from "node:assert/strict";
import test from "node:test";
import worker from "../infra/publication-alarm-trigger/worker.mjs";

const credential = "synthetic-private-credential";
const runId = 52709343900;
const ok = () => Response.json({ workflow_run_id: runId, other: "untrusted text" });

function invoke(t, reply, binding = { ALARM_DISPATCH_TOKEN: credential }) {
  const fetch = t.mock.method(globalThis, "fetch", reply);
  const log = t.mock.method(console, "log", () => {});
  const noRetry = t.mock.fn();
  const done = worker.scheduled({ noRetry, cron: "2,12,22,32,42,52 * * * *" }, binding);
  assert.equal(noRetry.mock.callCount(), 1);
  return { done, fetch, log };
}

test("only requests the main alarm and records a numeric run ID", async t => {
  assert.deepEqual(Object.keys(worker), ["scheduled"]);
  const { done, fetch, log } = invoke(t, ok);
  await done;
  assert.equal(fetch.mock.callCount(), 1);
  const [url, init] = fetch.mock.calls[0].arguments;
  assert.equal(url, "https://api.github.com/repos/Excelsior88/stationery-drop-watch/actions/workflows/publication-lag.yml/dispatches");
  assert.equal(init.method, "POST");
  assert.equal(init.redirect, "error");
  assert.ok(init.signal instanceof AbortSignal);
  assert.equal(init.headers.Authorization, `Bearer ${credential}`);
  assert.equal(init.headers["X-GitHub-Api-Version"], "2026-03-10");
  assert.deepEqual(JSON.parse(init.body), { ref: "main" });
  assert.deepEqual(log.mock.calls.map(c => c.arguments), [[`Publication alarm requested, run ${runId}`]]);
});

for (const value of [undefined, "", " ", "bad\ntoken", 12]) {
  test(`rejects invalid binding ${JSON.stringify(value)} without using the checker secret`, async t => {
    const { done, fetch, log } = invoke(t, ok, { ALARM_DISPATCH_TOKEN: value, GITHUB_TOKEN: credential });
    await assert.rejects(done, { message: "Missing or invalid alarm dispatch credential" });
    assert.equal(fetch.mock.callCount(), 0);
    assert.equal(log.mock.callCount(), 0);
  });
}

for (const status of [204, 302, 401, 403, 429, 503]) {
  test(`HTTP ${status} fails without a second request or response text`, async t => {
    const { done, fetch, log } = invoke(t, () => new Response(status === 204 ? null : credential, { status }));
    await assert.rejects(done, { message: `Alarm dispatch returned HTTP ${status}` });
    assert.equal(fetch.mock.callCount(), 1);
    assert.equal(log.mock.callCount(), 0);
  });
}

test("an ambiguous timeout never leaks the request or retries", async t => {
  const { done, fetch, log } = invoke(t, async () => { throw new Error(credential); });
  await assert.rejects(done, { message: "Alarm dispatch failed before confirmation" });
  assert.equal(fetch.mock.callCount(), 1);
  assert.equal(log.mock.callCount(), 0);
});

for (const id of [undefined, null, "123", -1, 0, 1.5, Number.MAX_SAFE_INTEGER + 1]) {
  test(`rejects invalid run ID ${JSON.stringify(id)}`, async t => {
    const { done, fetch, log } = invoke(t, () => id === undefined
      ? new Response(credential) : Response.json({ workflow_run_id: id, id: runId }));
    await assert.rejects(done, { message: "No valid alarm run ID in dispatch response" });
    assert.equal(fetch.mock.callCount(), 1);
    assert.equal(log.mock.callCount(), 0);
  });
}
