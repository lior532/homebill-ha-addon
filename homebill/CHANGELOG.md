# 0.2.0

- Profile settings allow creating nicknames linked to Home Assistant Person entities with linked accounts, and standalone guest profiles.
- The linked account is resolved by the server through Home Assistant, not supplied by the browser. Existing expenses and account IDs remain unchanged.
- The add-on now requires Home Assistant Core API access to list Person entities; this API grants the app administrator-level access.
- Existing profiles may be changed only by their linked account. Guests have no login and join groups separately.

# 0.1.0

- First HomeBill app for Home Assistant OS.
- Hebrew RTL interface with multiple groups, per-payer tables and current-day date highlighting.
- Per-group privacy, automatic creator administrator and member management inside group settings.
- Integer-agorot equal splits, historical membership snapshots and monthly settlement suggestions.
- Partial repayments, closed months, audit trail, idempotent retries and concurrent-edit protection.
- Ingress identity checks and server-side access control.
- SQLite persistence and cold backups. No exposed host port or Home Assistant API token required.
