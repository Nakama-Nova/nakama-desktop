# Design: demolition and salvage

Status: proposal, nothing here is built yet.

Each old building is a contract. Money goes out on it (the contract itself, deposits, coolies,
loads, machines), things come out of it (teak, doors, windows, logs, scrap), and the question is:
**what did this building cost, what did it give, and did it make money?**

## Assumptions (please correct)

- A handful of buildings open at a time, up to a few dozen a year; each yields tens to hundreds
  of recorded items. One office, managers on site with phones.
- Money can go either way: we pay the owner or department for the right to take the building
  down, or they pay us to clear it. Both are supported.
- Existing pieces are reused: places, casual labour, expenses, timber depot, counter bill,
  activity log.

## A separate service, but not a separate server

```
                    FastAPI + Postgres (as today)
  ┌───────────────────────── demolition module ──────────────────────────┐
  │  /demolition   own tables, own rights, own screen                    │
  │                                                                      │
  │  Building (contract)                                                 │
  │    ├── money     instalments, deposits (EMD), refunds, fees          │
  │    ├── costs     coolies, loads, machines, permits, other            │
  │    ├── loads     lorry trips: site → yard or → buyer                 │
  │    └── recovered the list: what came out, where it is, what it fetched│
  └───────┬─────────────┬──────────────┬──────────────┬──────────────────┘
          │             │              │              │
     casual labour   expenses      timber depot    counter bill
     (days carry     (every cost   (teak and logs  (sales of what
      the building)   lands here)   become lots)    came out)
```

| Option | For | Against |
|---|---|---|
| **Module inside the current backend (recommended)** | Coolies, stock, bills and accounts work at once; one deploy, one login, one backup | Shares the database and release cycle |
| Separate microservice with its own database | Can be released and scaled alone | Every sale, expense and coolie day must be copied between two systems; double the hosting and failure points, for no load that needs it |

The module keeps to its own tables and talks to the others only through their service functions,
so it can be split out later if the demolition business ever needs it.

## Data

| Table | Main fields |
|---|---|
| `demo_buildings` | code (DM-0001), name, government / private, client or department, contact, address, map point, tender or work-order number, agreement date, start, deadline, agreed price and direction (we pay / they pay), status (quoting, won, working, cleared, closed), managing place |
| `demo_schedule` | building, due date, amount, direction, purpose (price instalment, deposit, fee) |
| `demo_payments` | building, date, amount, in or out, method, reference, against which instalment, voided with reason |
| `demo_costs` | building, date, kind (load, machine, permit, fuel, food, other), amount, payee, note; creates the expense |
| `demo_loads` | building, date, vehicle number, driver, from, to (yard or buyer), contents, weighbridge slip and weight, charge |
| `demo_recovered` | building, tag code, kind, wood type (Burma teak, Balharshah teak, country teak, other), description, pieces, measurements, weight or volume, photos, place now, estimated value, state (at site, in yard, moved to timber depot, sold, used, written off) |
| `casual_days` (existing) | gains an optional building |

Kinds of recovered thing: simhadwaram (main door frame), door, window, beam, log, plank, other
carved work, iron scrap, wood scrap, brick or stone, other.

- **One-off pieces** (a simhadwaram, a carved window) are single items with their own tag and photos.
- **Bulk** (iron, wood scrap, brick) is recorded and sold by weight or load.
- **Teak and logs** can be sent to the timber depot as lots, carrying the building they came from.

## What the office sees

A statement per building:

```
DM-0007  Old tahsil office, Puttur            government · working
Money    agreed we pay 4,00,000   paid 2,50,000 (3 payments)   due 1,50,000 on 15 Jan
         deposit 40,000 (refund pending)
Costs    coolies 86,500 (142 days)   loads 38,000 (19 trips)   machine 22,000   other 6,300
Got      Burma teak 118 cft · simhadwaram 2 · windows 34 · logs 12 · iron 3.4 t · wood scrap 5 loads
Sold     3,10,000          Still in yard (estimate) 4,25,000
Result   so far  -93,000 cash     +3,32,000 counting the yard
```

Cash result and "counting the yard" are always shown apart: the yard figure is an estimate.

## Main calls

- `GET/POST /demolition/buildings`, `GET /demolition/buildings/{id}/statement`
- `POST .../schedule`, `POST .../payments`, `POST .../payments/{id}/void`
- `POST .../costs`, `POST .../loads`
- `POST .../recovered`, `POST /demolition/recovered/{id}/photos`, `.../to-timber`, `.../sell`
- Rights: `demolition:building:read | write`, `demolition:money:write`,
  `demolition:recovered:write`. Owner all; a manager only the buildings of their place. Money and
  results can be hidden from site staff.

## Reliability and size

Tiny load: thousands of rows a year. Photos go to the existing file store. Payments follow the
existing rules: nothing is deleted, a wrong entry is voided with a reason, and the activity log
records who did it. Sites with weak signal: the phone app should queue entries and send later
(later phase).

## GST and other law: settle this first

The business is described as running **without GST** today. Please take this to the accountant
before it is built on:

- Selling scrap, reclaimed teak, doors and windows is normally a taxable sale of goods. If the
  business holds a GST registration (or its turnover requires one), these sales are normally part
  of it. Metal scrap also has its own reverse-charge and TDS rules.
- Government contracts and auctions have their own tax and document conditions.
- Moving old teak and logs may need forest department transit papers.

The system will record every sale in full, with a tax field set to what the accountant says. It is
not designed to keep a separate set of sales outside the books.

## Order of building

1. Buildings, payment schedule and payments, costs, coolies tagged to a building, the statement.
2. The recovered list with tags and photos; loads.
3. Selling from the list on the counter bill (including by weight); teak into the timber depot.
4. Deposit and due-date reminders by email, government tender documents, phone entry on site.

## Revisit when

Several businesses or branches need their own books, or sites need to work fully offline for days.

## Questions

1. Do you usually **pay** for a building, get **paid** to clear it, or both?
2. Is the business GST registered? What has the accountant said about these sales?
3. Do you weigh scrap on a weighbridge, or sell by the load?
4. Who records on site: you, a manager, or the coolie leader?
