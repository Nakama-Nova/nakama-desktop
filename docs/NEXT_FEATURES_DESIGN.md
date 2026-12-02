# Design: coolies, activity log, scanners, email notifications

Status: proposal, nothing here is built yet. Stack stays as it is: FastAPI + Postgres on AWS,
PyQt desktop, mobile app. No new service, no MongoDB, no queue product at this size.

Assumed load: under 30 staff, 3 to 5 places, a few hundred bills a day at most.

```
desktop / mobile ──HTTPS──> FastAPI ──> Postgres
   scanner = keyboard         │            ├─ casual_workers, casual_days
   (types code + Enter)       │            ├─ activity_log (one row per action)
                              │            └─ email_outbox
                              └─ server timer (every minute) ──> Zoho SMTP ──> owner
```

## 1. Coolies (casual daily-wage labour)

They do not sign in and may have no email, so they are **not** staff accounts.

| Table | Fields |
|---|---|
| `casual_workers` | name, phone, usual place, usual day rate, active, optional card code |
| `casual_days` | worker, date, place, full / half / hours, rate used, extra, work note, marked by, paid on, paid by, method |

- Screen "Daily labour": today's list for a place, tick who came, change the rate if agreed
  differently, pay in cash now or at the week end. One row per worker per day per place.
- Paying records an expense in the accounts, so profit and the till cash are right.
- Managers work only their own place (the existing place-aware rights).
- Trade-off: reusing staff accounts would save a table but forces emails and logins on people
  who will never use them, and mixes them into leave, HR letters and statutory pay.
- **Ask the accountant:** PF and ESI law can cover casual labour engaged by the business. The
  screen will keep the days so a case can be worked out; it will not decide this.

## 2. Activity log for the owner

Today only some changes are written to `audit_logs`. The aim is one line for every action.

- A server middleware writes a row for every change request (create, edit, delete, pay, print)
  and every sign-in, failed sign-in and sign-out: time, person, action in words, record touched,
  result, IP address, device name, place.
- Location: a phone sends GPS with the action; a shop PC has no GPS, so each PC is bound to a
  place once by the owner and the row carries that place. No continuous tracking.
- Never stored: passwords, codes, tokens, or request bodies as a whole. Field changes keep using
  `audit_logs`, linked by a request id.
- Looking at screens is not logged at first (it multiplies the rows and says little).
- Size: about 10,000 rows a day, under 4 million a year, about 1 GB. Postgres handles this; the
  table is split by month and kept 12 months.
- Writing happens after the reply is sent, so billing never waits. If a write fails it goes to
  the server log, not to the user.
- Owner screen "Activity": a timeline by day, filtered by person, place and kind, minute by minute,
  with export. Owner only.
- **Tell staff in writing** that actions and location at the time of an action are recorded
  (India's data protection law expects notice).

## 3. USB barcode and QR scanners

- A normal USB scanner acts as a keyboard: it types the code and presses Enter. Windows needs no
  driver and the app needs **no USB permission**. Scanners in serial (COM) mode should be switched
  to keyboard mode with the barcode in their manual.
- Already works: scanning an item tag in New Bill, and the attendance card scan window.
- To add: scan from any screen (a fast burst of keys ending in Enter) and route it: a staff card
  marks attendance, an item tag goes on the bill.
- To add: only PCs the owner marks as an "attendance point" may record attendance by scan.
- Rooms and door access: later, as asked.

## 4. Email notifications

Sending already works (Zoho SMTP). What is missing is deciding what to send.

| When | Mail |
|---|---|
| Every evening | Owner digest: sales and cash per place, attendance, daily labour paid, low stock |
| At once | A bill deleted, a till closed short, statutory rates changed, attendance off site, repeated failed sign-ins |

- `email_outbox` table; a server timer sends and retries with back-off, so a mail outage never
  fails a bill.
- The owner chooses which alerts and which address in Settings.
- Digest first, few instant alerts: mail providers limit daily sends, and too many alerts get ignored.

## Order and trade-offs

1. Activity log (everything after it is then recorded from day one).
2. Daily labour.
3. Email digest and alerts (it summarises 1 and 2).
4. Scan from anywhere and attendance points.

Revisit when: places pass about 20 or the log passes tens of millions of rows (move the log to
cheaper storage); mail volume outgrows the mailbox limits (move to SES).

## Decisions needed

- Coolies: paid daily, weekly, or both? Overtime or piece work?
- Which instant alerts matter, and to which email address?
- How long to keep the activity log (12 months proposed)?
