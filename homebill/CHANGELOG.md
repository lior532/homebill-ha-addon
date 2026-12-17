# 0.5.14

- Use the desktop expense table on phones as well, including column headings and the table total.
- Keep expense names, dates and total amounts in three columns with compact spacing and wrapping for long names.

# 0.5.13

- Open attached receipts inside HomeBill, retaining the authenticated Ingress path for local and remote access.
- Preserve image proportions and support pinch zoom, zoom buttons, panning, fit-to-screen and loading-error retries.
- Keep unsaved expense edits when closing the receipt viewer.

# 0.5.12

- Keep participant buttons pill-shaped for short names.

# 0.5.11

- Use a consistent text color for summary amounts and label the group selector.

# 0.5.10

- Blend the monthly header into the group and month controls with a fading border and floating month label.

# 0.5.9

- Compact mobile summary cards, color-coded balances and itemized expense rows.

# 0.5.8

- Move header actions into a left-side menu and align the monthly status with its heading.

# 0.5.7

- Style the existing back chevron as a circular button with a thin border and a subtle blue background; retain its size, position and behavior.

# 0.5.6

- Create guests directly in new or existing groups; exclude all guests from the global account directory and profile creation.
- Preserve existing guest memberships and accounting history without a destructive migration.
- Align participant checkboxes and add a removable guest list in the group creation form.

# 0.5.5

- Use a right-facing chevron for back navigation; center the HomeBill title row with its house icon on the left, aligned with the back button, and center the subtitle below.

# 0.5.4

- Remove the generic save-success notice and omit the redundant balanced label from the zero monthly balance, retaining errors and nonzero balance directions.
- Add an RTL back arrow in the app header and center the HomeBill branding.

# 0.5.3

- Combine settlements and repayments into a single expandable card with a down chevron when open and an up chevron when closed.
- Move the administrator-only close/reopen month action to the bottom of the expanded card.

# 0.5.2

- Move group settings into the top action row, retaining admin-only visibility and the refresh button.
- Move the existing rounded month status above the monthly overview, omit the group visibility label, and remove redundant participant instructions.

# 0.5.1

- Simplify expense rows: show description, centered date and total on one line; remove duplicate monthly paid and member count labels and per-member amounts from the table. Existing RTL direction and accounting remain unchanged.

# 0.5.0

- Attach a receipt photo to an expense; files are stored locally and removed automatically six calendar months after attachment.
- Keep the expense and its accounting history after the image expires.

# 0.4.2

- Improve mobile layout, expense list and forms while retaining the established HomeBill colors.

# 0.4.1

- Restore the pre-beta interface and remove the beta design option. Household data remains unchanged.

# 0.4.0

- Offer an optional beta design with a one-click return to the previous layout. The preference is stored per browser and does not modify household data.

# 0.3.3

- Combine the phone summary figures into one panel with dividers.

# 0.3.2

- Keep the three header action buttons on one row on phones.

# 0.3.1

- Show the three monthly summary figures side by side on phones, with amounts below their labels.

# 0.3.0

- Delete expenses from open months with confirmation, server-side access checks, preserved audit history, and recalculated balances.
- Improve phone layouts and show expenses as readable mobile rows.
- Use one date picker with current-day highlighting.

# 0.2.3

- Align the guest profile form and use a turquoise save button with consistent wording.

# 0.2.2

- Person profiles require a linked Home Assistant login; guest profiles remain available separately.
- Existing stored records and historical expenses are preserved.
- Profile settings retain separate Person and guest tabs.

# 0.2.1

- Profile settings have separate Person and guest tabs, with keyboard navigation.
- Person entities without a login can be selected and included in expense sharing without granting them login access.
- Existing account and guest records are not silently merged if a Person later receives a Home Assistant account.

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
