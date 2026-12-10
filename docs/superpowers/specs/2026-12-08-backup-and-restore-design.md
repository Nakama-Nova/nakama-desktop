# Backup and restore

Approved and built. As built, the restore script takes the backup sign-in file instead of asking for
the password and Google details, and the owner chose to skip the rehearsal for now.

## Why
If the AWS account is closed or blocked, the business must come back with its records, using only
what is outside AWS. The owner must also see that backups are happening.

## Part 1: one backup in Google Drive

    VrikshaBackup/
      latest/   database and settings, replaced on every backup
      files/    one copy of each photo, scan and document; nothing is ever deleted
      older/    one database copy a day, the last 7 days

- Four times a day, India time: 06:00, 12:00, 18:00, 23:30. (The server is off 00:00 to 04:55.)
- `latest` is replaced only after the new copy has fully arrived.
- If a new database copy is less than half the size of the one before, `latest` is **not** replaced
  and the owner sees a warning. This guards against a wiped or damaged database.
- Old deployment packages are no longer copied.
- Still encrypted, names included.
- The copies already in `db/` and `settings/` are left alone until they pass 30 days.

## Part 2: the owner's backup screen (desktop and server)

    Backup to Google Drive
    Last backup:  today, 12:00   (database, settings, 40 files)
    Next backup:  today, 18:00
    [ Back up now ]

- Owner only; the server refuses everyone else.
- Warns if the last good backup is more than a day old, or the last run failed.
- The backup script records each run in the database. "Back up now" records a request, which the
  server picks up within a few minutes. No Google sign-in on any shop computer.
- No Restore button: a restore replaces everyone's data.

## Part 3: restore without AWS
One script, run on a blank Ubuntu server rented from any other company:

1. Asks for the backup password, the Google client ID and secret, and a Google sign-in.
2. Fetches the code from GitHub and the backup from Drive (`latest`, or a chosen day in `older`).
3. Restores the database and puts the files into new storage (Cloudflare R2).
4. Writes the settings from the backup, makes a new database password and sign-in key, and starts
   the system.
5. Prints what to change at the domain provider. Shop computers keep the same address, so nothing
   is reinstalled.

**What is lost or changes after a restore**
- Work done since the last backup: usually under 7 hours.
- Staff sign in again. Online-payment (Razorpay) keys must be typed in again.
- SMS and anything else that is an AWS service stops until replaced.

**The owner must keep outside AWS:** the backup password on paper, the Google client ID and secret,
and sign-in access to Google, GitHub and the domain provider.

## Rehearsal
Done once on the owner's PC with Docker, from the real backup, before this counts as finished.
Email, SMS and alerts are switched off for it, so no customer or staff member hears from the copy.
The restored data is deleted afterwards.

## Not wanted
A second live server, load balancer, gateway or sharding. A restore that can run over a live
system by mistake: the script refuses if the database it is about to fill already has data.

## Approaches considered
- **Chosen:** rebuild on a new server only when needed. Costs nothing until then.
- A shop computer: no rent, but only works inside the shop and the website stays down.
- A spare server always on: fastest, but a monthly bill.
- A single backup copy with no `older` folder: a mistake would overwrite the only good copy.

## Left to the builder
Script and endpoint names, table layout, screen wording.

## Not checked yet
That the current Drive backup restores. The rehearsal will show it.
