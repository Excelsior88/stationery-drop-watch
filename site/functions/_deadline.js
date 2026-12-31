// Each request gets its own clock. Never attach per-request state to shared bindings.
const deadlines = new WeakMap();
const TOTAL_MS = 25000;
const CALL_MS = 5000;

export function requestBindings(bindings, budget = TOTAL_MS) {
  const env = Object.create(bindings || null);
  deadlines.set(env, Date.now() + budget);
  return env;
}

export function timeLeft(env) {
  return (deadlines.get(env) ?? (Date.now() + TOTAL_MS)) - Date.now();
}

// Pass an operation, not an already started promise. A late storage reply
// must never resume a save beyond the original request's budget.
export async function boundedCall(env, start, cap = CALL_MS, onTimeout) {
  const ms = Math.min(cap, timeLeft(env));
  const timeout = new Error("Upstream deadline exceeded");
  timeout.name = "TimeoutError";
  if (ms <= 0) throw timeout;
  let timer;
  try {
    const value = await Promise.race([
      new Promise((_, reject) => {
        timer = setTimeout(() => { reject(timeout); onTimeout?.(); }, ms);
      }),
      start(),
    ]);
    if (timeLeft(env) <= 0) throw timeout;
    return value;
  } finally {
    clearTimeout(timer);
  }
}

// Cover response bodies as well as headers. Never replay a POST on timeout.
export function boundedFetch(env, url, init, read, cap = CALL_MS) {
  const controller = new AbortController();
  return boundedCall(env, () => fetch(url, { ...init, signal: controller.signal }).then(read),
    cap, () => controller.abort());
}
