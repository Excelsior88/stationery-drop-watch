# Independent publication timer

This scheduled Worker requests the [publication lag alarm](../../.github/workflows/publication-lag.yml) on `main` at :02, :12, :22, :32, :42 and :52 UTC each hour. The 144 daily requests are separate from the stock checker. The Worker has no HTTP route, takes no inputs and never reads a shop. The existing alarm still owns the 75-minute threshold, issue updates and recovery.

The timer runs independently of GitHub's scheduler. It still needs Cloudflare, GitHub's API, Actions runners and issue reporting. A successful dispatch only confirms a request. A missing run or a green run with skipped jobs is a monitoring gap.

## Verify the stock timer separately

The reporting job uses its built-in GitHub token with `actions: read` to check the latest stock request whose five-minute grace period has ended. No extra Worker credential or check of a retailer is needed.

- The :22 probe normally covers :17–:22 UTC, and :52 covers :47–:52 UTC. Each later probe checks the latest due window using its actual execution time. A missed window stays in alarm until a matching request is visible or the next due window succeeds. Only a complete read can establish that a request was missing.
- A request counts by its GitHub creation time, even while queued. A rebuild, an older rerun or an alarm invocation cannot fill the window. A manual dispatch of the same workflow on main during the window is indistinguishable from an automated request. Verify Cloudflare invocation logs when investigating the source.
- A received request can still fail or be cancelled. The separate feed checks still use 75 minutes. A short gap can go unobserved if no alarm executes for the entire reporting window. GitHub outages can also prevent notification.

## Activation after approval

1. Confirm the alarm workflow on `main` accepts `workflow_dispatch`. Pages does not install this Worker. Keep the existing independent freshness watch running through verification.
2. Use a dedicated expiring credential for this repository only, with the [Actions write permission required for dispatch](https://docs.github.com/en/rest/actions/workflows?apiVersion=2026-03-10#create-a-workflow-dispatch-event). That permission covers more than this workflow. Limit access, record its expiry and rotate it before then. Store it only as the private `ALARM_DISPATCH_TOKEN` secret on `sdw-publication-alarm-trigger`. Never reuse the stock checker's secret.
3. Activate this Worker and its [Cron Trigger](https://developers.cloudflare.com/workers/configuration/cron-triggers/) separately using the configuration in this directory. Leave the stock Worker's :17/:47 schedule and both existing alarm triggers in place.
4. Observe two consecutive natural ticks ten minutes apart. For each logged run ID, open the matching GitHub Actions run and confirm the event is `workflow_dispatch` on `main`, both feeds were checked and the reporting job ran. Inspect the run summary and any incident, including an incident that remains open on a green run. Verify the ticks added no stock or Pages runs. Do not manufacture an outage.
5. Before retiring the separate watch, also observe both a :17 and a :47 stock request. Match each GitHub creation time to the stock Worker's natural invocation and the subsequent :22 or :52 report. Confirm both feeds advanced after the scans and no incident remains open. Keep independent monitoring if any check is missing or unverifiable.

## Troubleshooting

If a tick is missing, inspect Cloudflare's schedule and invocation history. If the Worker reports a dispatch error, check the secret expiry, permissions and workflow revision. A timeout may follow an accepted dispatch, so check Actions before intervening. The Worker disables automatic retries and waits for the next scheduled tick. A run ID without a completed probe needs investigation in Actions.

Keep a separate freshness watch during any interruption. To roll back after approval, disable only this Worker's trigger and revoke its dedicated credential. The checker-request trigger and GitHub schedule continue to work independently of this Worker.
