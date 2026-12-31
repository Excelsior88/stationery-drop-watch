# Preference saves and rate limits

This draft does not change any hosted binding or setting. It uses the existing SQLite-backed MANAGE_LINK_LIMITER namespace.

## Review order for a separately approved release

1. Check that Pages is bound to the expected private limiter namespace. Release the backward-compatible Worker before the Pages code. The private Worker has no public management endpoint. A bare 204, a reservation acknowledgement or a missing Worker will block saving before the one-use link is claimed.
2. Confirm the Worker still accepts old reserve, used and consume operations. Test two distinct management links loaded at the same state in an isolated environment with a controlled subscriber. Only one save may write. The other reader must reopen their own link. A completed save still requires the exact managed tags on read-back. Confirm the privacy notice and effective date for the short-lived coordination record before publication.
3. Check that the visible privacy date, its JSON-LD dateModified and sitemap entry match the actual publication day. Only then release Pages. Roll back Pages first if needed. Keep the Worker available for current and older Pages versions.

The lock is scoped to a keyed digest of the verified address, separate from link-request quotas and link consumption. Its contents are a per-attempt random ID, a keyed nonce digest and a deadline. It expires after 60 seconds. A delayed cleanup cannot unlock the next writer. Neither a link nor the address is stored in this lock. A timeout or a Kit 5xx during a tag write leaves the lock in place until its 60-second expiry. A second link stays usable if it is blocked by the lock. Unknown write outcomes can outlive an HTTP request. The caller never repeats an uncertain write. The next authorized save reloads the actual state and applies only missing changes. This coordinates SDW management forms, not external edits made directly in Kit. A partial change can affect delivery until corrected.

If the Worker takes a lock but the reply is lost, a second submission checks the original link's usage marker. An unused link can be reopened after a minute. A used link stays spent. If the usage check fails, the form cannot save. A failed alarm registration removes only that attempt's lock.

The 25-second request budget covers token storage, link operations, failure records, Turnstile, Kit and management email, including response bodies. Turnstile, Kit and KV have a five-second limit per operation. Management email keeps its eight-second cap within the same budget. Timing out cannot cancel a KV operation already in flight. A stalled claim or token deletion stops before any Kit change and leaves the lock to expire. A failed signup retains the browser draft. Never promise that an interrupted write was reversed.

## Rate control

Absent SDW_RATE_LIMIT_MODE, compatibility mode keeps the existing native limiter, cache and isolate controls. These are best effort. Configure a dedicated random RATE_LIMIT_SALT via private configuration. A missing private salt and token key use an isolate-local random value. Only the mode and aggregate count are logged on the first and each hundredth observation in that isolate.

For the optional stricter mode, verify both endpoints in a private test environment first. Use SDW_RATE_LIMIT_MODE=shared only with the updated Worker, a dedicated private salt of at least 32 characters separate from the token key, and a trusted Cloudflare client IP header. The coordinated limit is eight submissions per endpoint per IP in a fixed ten-minute window. Confirm eight admissions, a ninth rejection and a separate allowance on the other endpoint. A missing binding, missing IP, malformed mode, weak configuration or unknown response blocks processing with HTTP 503. Use compatibility mode during a separately approved rollback. No production activation is part of this PR.
