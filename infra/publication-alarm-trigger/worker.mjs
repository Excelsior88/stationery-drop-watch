// Scheduled only. GitHub owns the freshness threshold and the incident lifecycle.
const endpoint = "https://api.github.com/repos/Excelsior88/stationery-drop-watch/actions/workflows/publication-lag.yml/dispatches";

export default {
  async scheduled(controller, env) {
    // A timeout can occur after GitHub has already accepted the dispatch.
    controller.noRetry();
    const token = env.ALARM_DISPATCH_TOKEN;
    if (typeof token !== "string" || !/^[!-~]+$/.test(token)) {
      throw new Error("Missing or invalid alarm dispatch credential");
    }

    let response;
    try {
      response = await fetch(endpoint, {
        method: "POST",
        redirect: "error",
        signal: AbortSignal.timeout(10000),
        headers: {
          Authorization: `Bearer ${token}`,
          Accept: "application/vnd.github+json",
          "Content-Type": "application/json",
          "User-Agent": "stationerydropwatch-publication-alarm",
          "X-GitHub-Api-Version": "2026-03-10",
        },
        body: JSON.stringify({ ref: "main" }),
      });
    } catch {
      throw new Error("Alarm dispatch failed before confirmation");
    }

    if (response.status !== 200) {
      throw new Error(`Alarm dispatch returned HTTP ${response.status}`);
    }
    // Only a numeric run ID may leave the response. Never log provider text.
    const result = await response.json().catch(() => null);
    const id = result?.workflow_run_id;
    if (!Number.isSafeInteger(id) || id <= 0) {
      throw new Error("No valid alarm run ID in dispatch response");
    }
    console.log(`Publication alarm requested, run ${id}`);
  },
};
