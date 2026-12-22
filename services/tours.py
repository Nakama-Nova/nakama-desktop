"""
services/tours.py

The quick tour shown after an update. Add an entry here with every release: the release build
fails without one (see .github/workflows/windows-installer.yml). A step names a menu entry,
which the tour opens and highlights; people only see steps for screens they can use.
"""

from services import app_settings
from services.version import parse_version

# (release, [(menu entry or None, heading, what to try)]), newest first
TOURS = [
    (
        "4.3.0",
        [
            ("Shop settings", "WhatsApp bot setup", "Open Payments, SMS & WhatsApp to enter your Meta Cloud API tokens, copy the Webhook URL, and enable the 2-way WhatsApp bot."),
            ("Reports", "Partner commissions", "Check the Partner commissions tab for architect, interior designer, and temple-trust orders and commissions."),
            ("Website", "Live site builder", "Customize storefront theme presets, sections, custom pages, and promos directly from the desktop app."),
        ],
    ),
    (
        "4.1.0",
        [
            ("Orders", "Workshop progress photos", "Open any order and press Progress photos to upload stage photos (timber selected, carving, polishing, ready) for customers to see on /track."),
            ("Reports", "GSTR-1 & GSTR-3B exports", "In GST for the accountant, press GSTR-1 CSV or GSTR-3B CSV to download ready-to-file tax returns."),
            ("Reports", "Ageing & care reminders", "Check the Ageing tab for who owes whom (0-30, 31-60, 61-90, 90+ days) and Care reminders for 6-month and 1-year wood-care follow-ups."),
        ],
    ),
    (
        "4.0.0",
        [
            ("Places", "Stock counting sheet", "Pick a place and press Print count sheet. Write what you really count beside each name, then compare it with the screen."),
            ("Daily labour", "Month register", "Press Print month register on Today's sheet for the muster roll and wage register of that place and month, with a column to sign or put a thumb mark."),
            ("Attendance", "Staff muster roll", "In Month sheet press Print register for the month's muster roll of staff, with a column to sign."),
            ("Letters", "Purchase orders", "New letter now has Purchase order: pick the supplier, add goods with quantity, unit and rate, and print it with a place for the supplier to accept."),
            ("Daily labour", "Accident register", "Press Accident register on Daily labour or Demolition. Note an injury, near miss or damage, come back to add treatment, days lost and the fix, close it, and print the register for the inspector."),
            ("Bill History", "Goods that came back", "In Delivery challans, press Goods came back when carved or polished work returns. The list shows what is still out; the printed challan shows Back and Still out."),
        ],
    ),
    (
        "3.22.0",
        [
            ("Bill History", "Delivery challans", "Press Delivery challans for goods going out without a bill: a delivery, carving or polish sent out, or goods on approval. Type the lines or fill them from a bill, then print three copies."),
            ("Letters", "Papers for someone leaving", "New letter now also has resignation acceptance, exit checklist and full and final settlement. Check the settlement amounts before you hand it over."),
        ],
    ),
    (
        "3.21.0",
        [
            ("Loans", "Loans in your language", "The Loans screen now follows the language you chose, and the buttons on each loan are shown in full."),
        ],
    ),
    (
        "3.20.0",
        [
            ("Home", "Your language and text size", "Telugu, Tamil, Kannada, English or Hindi, and larger text: choose them in Settings or on the sign-in window."),
        ],
    ),
    (
        "3.19.0",
        [
            ("Loans", "See where each loan went", "Press Where used on a loan and add what went to demolition, timber, wood carving and the rest. The screen totals each across all loans and shows what is not yet marked."),
        ],
    ),
    (
        "3.18.0",
        [
            ("Website editor", "Every page of your website", "Pick a page at the top left. About, custom orders and policy pages can be edited, and Change picture swaps a photo."),
            ("Purchases", "Money we owe suppliers", "Payments on a received purchase records what you paid. Money we owe lists every unpaid bill."),
            ("Statutory pay", "ESI and PF files", "ESI and PF files makes the month's two upload files and lists anyone missing a number."),
            ("Letters", "More staff letters", "New letter now has appointment, salary certificate, salary revision, warning, and the ESI and PF joining sheet."),
        ],
    ),
    (
        "3.17.0",
        [
            ("Shop settings", "Change these without us", "Delivery pincodes, refund days, the shop's UPI ID, letter wording and alerts are filled in here. Only what your login may change shows."),
        ],
    ),
    (
        "3.16.1",
        [("Accounts", "See who changed what", "The History tab lists entries typed in, corrected or reversed, account changes and closing the books, with who did each and when.")],
    ),
    (
        "3.16.0",
        [
            ("Website editor", "Change your website from here", "Edit the words on your pages, the message at the top, the home banner, customer reviews and product labels."),
            (None, "Menu tidied", "Journal and the new Website editor sit under Website. Tasks is under Workshop."),
        ],
    ),
    (
        "3.15.3",
        [
            ("Orders", "See what is late and due this week", "On Orders, choose Late and due this week. The soonest date comes first, with how late or how soon."),
        ],
    ),
    (
        "3.15.2",
        [
            ("New Bill", "See who owes you money", "On Buyers, tick Only those who owe money. The longest unpaid come first, with a Remind button on each."),
        ],
    ),
    (
        "3.15.1",
        [
            ("Orders", "Send estimates and orders on WhatsApp", "Press WhatsApp on an estimate or an order. It opens the customer's chat with the message typed in; you press send."),
        ],
    ),
    (
        "3.15.0",
        [
            ("New Bill", "Send the bill on WhatsApp", "After making a bill, press Send last bill on WhatsApp. It opens the buyer's chat with the bill typed in; you press send."),
        ],
    ),
    (
        "3.14.0",
        [
            ("New Bill", "Look things up without internet", "If the connection drops, Stock and Buyers show the last saved list, and New Bill still finds a buyer by phone."),
        ],
    ),
    (
        "3.13.0",
        [
            ("Home", "Two-step sign-in", "Click your name at the top, then Two-step sign-in. After that a new device also needs the code from your phone."),
            ("Stock", "Product page for the website", "Edit a product and open the Product page tab: highlights, details, care and warranty show on your website."),
        ],
    ),
    (
        "3.12.0",
        [
            ("Orders", "Set up SMS codes", "Owner: press SMS codes to enter your SMS company's key and your DLT numbers, then send yourself a test message."),
        ],
    ),
    (
        "3.11.0",
        [
            ("Estimates", "Timber from your price list", "In an estimate, choose a timber under Add timber from the price list. The rate fills in; you type the quantity."),
            ("Staff", "A login for your accountant", "Add them with the role Accountant / CA. They can see bills, expenses, reports and pay, and change nothing."),
        ],
    ),
    (
        "3.10.0",
        [
            ("Estimates", "Price an enquiry", "New estimate adds up your costs and profit. Quotation prints it for the customer, and Accept turns it into an order."),
            ("Home", "You stay signed in", "The app no longer signs you out through the day. Sign out yourself on a shared computer."),
        ],
    ),
    (
        "3.9.0",
        [
            ("New Bill", "Take a bill by Razorpay", "With online payments on, press Take by Razorpay. The buyer scans the QR and pays, and the bill is made by itself."),
        ],
    ),
    (
        "3.8.0",
        [
            ("Orders", "Take payments online", "Owner: press Online payments to enter your Razorpay keys and switch it on. Customers can then pay a confirmed order on the website."),
            ("New Bill", "A discount lowers the GST", "GST is now charged on what the customer pays, and a discounted bill shows the discount on each line."),
        ],
    ),
    (
        "3.7.0",
        [
            ("Home", "How to use any screen", "The How to use button at the bottom of the menu explains each screen with a small example. Choose Everything or one group."),
            ("Production", "See the carving design", "Press Design on a job to see the pictures for what is being made, and where each one is carved."),
        ],
    ),
    (
        "3.6.1",
        [("Timber", "Enter a lot's cost later", "Cost on a lot sets or corrects what the whole lot cost, even after it is used up. The wood cost on its production jobs follows.")],
    ),
    (
        "3.6.0",
        [
            ("Production", "Jobs and their wood", "New job says what is being made. Open a job's wood to issue timber to it from the yard, give back what was not used, and see what the wood cost."),
            ("Timber", "Issue wood to a job", "When you issue pieces from a lot, choose the production job they are for."),
        ],
    ),
    (
        "3.5.0",
        [("Reports", "Sales insights", "Under the GST summary: compare this month with the days before, see what each product earns, who your best and quiet buyers are, and how long stock will last.")],
    ),
    (
        "3.4.0",
        [
            ("Timber", "Saw logs, price list and register", "Saw turns a log lot into planks. Price list holds your rates, and the bill fills them in. Register prints a yard's forest register."),
            ("New Bill", "Sales to another state", "Choose where the goods are going: another state is charged IGST. This needs the shop's GSTIN."),
            ("Bill History", "E-way bill", "On a timber bill, E-way shows whether one is needed, saves the upload file and keeps its number."),
        ],
    ),
    (
        "3.3.1",
        [("Home", "A new side panel", "The menu now floats beside the page and keeps one group open at a time. Click a group name to open it; Ctrl+K still jumps to any screen.")],
    ),
    (
        "3.3.0",
        [
            ("Tasks", "A board for the team's work", "New task gives work to yourself or someone under you. Drag a card between columns, double-click it to comment. Managers get a Team tab with everyone's load."),
        ],
    ),
    (
        "3.2.1",
        [("Home", "New icon", "The program now shows the full Vriksha Studios logo as its icon.")],
    ),
    (
        "3.2.0",
        [
            ("Demolition", "Partner or lender", "On a building's Partners tab choose the terms: a fixed percentage, a share by the money each put in (record yours with Our money), or a debt you return."),
        ],
    ),
    (
        "3.1.0",
        [
            ("Demolition", "Partners in a building", "Pick a building and open the Partners tab. Add each partner with their share, then record what they give and what you give back. It shows each one's part of the profit or loss and who owes whom."),
        ],
    ),
    (
        "3.0.2",
        [
            ("Loans", "Delete a loan entered by mistake", "Press Delete on a loan and say why. It leaves the list and the books correct themselves. A loan with payments needs those undone first."),
        ],
    ),
    (
        "3.0.1",
        [
            ("Loans", "Correct a loan typed wrong", "Press Edit on a loan, change what was wrong and save. Payments already recorded stay, and the books correct themselves."),
        ],
    ),
    (
        "3.0.0",
        [
            ("Demolition", "Print the statement", "Open a building and press Print statement: details, money, costs, what came out and the result as a PDF, ending with the signature lines."),
            ("Demolition", "Print all buildings or the unsold items", "Print all buildings gives one line per building (agreed, paid, balance, result). Print unsold items lists what came out and is not sold yet. Both end with signature lines."),
            ("Timber", "Print the stock or one lot's ledger", "Print stock makes a PDF of the lots now on screen (same filters) with totals by species. In a lot's ledger, Print gives that lot's history. Both end with signature lines."),
        ],
    ),
    (
        "2.38.0",
        [
            ("Accounts", "Type in an opening balance", "On the Entries tab, New entry takes a date, what it is and the accounts with a debit or a credit. It saves only when both sides are equal. For the owner."),
            ("Accounts", "Correct or reverse an entry you typed", "Open an entry that says Typed in: Correct changes it and Reverse cancels it. Both ask why and the old entry stays in the history."),
        ],
    ),
    (
        "2.37.0",
        [
            ("Loans", "Money borrowed, with interest", "Add a loan from a relative, friend, bank or a gold loan, with simple or compound interest (for example ₹2 per 100 a month). The screen shows what is owed today and what to pay by."),
            ("Loans", "Paying it back", "Pay back opens with the interest due filled in. Principal repaid is not a cost; interest paid shows in Expenses as Loan interest."),
        ],
    ),
    (
        "2.36.0",
        [
            ("Demolition", "Agreement with the other party", "On a private building, Agreement drafts a letter you can rewrite. The owner reads it, approves and signs it; print it for the other party and upload the signed copy. Set your picture under My signature."),
            ("Journal", "Write for the website", "New post takes a title, words and photos. The owner publishes it; a manager sends it for approval."),
            (None, "Changes from others show at once", "When someone saves on another computer, the open screen reloads by itself. While you are typing, it waits."),
        ],
    ),
    (
        "2.35.0",
        [
            ("Purchases", "Cancel a pending purchase", "Cancel asks why and keeps the reason on record. Buttons now show only to those whose role allows them."),
            ("Wages", "Void a wrong pay-out or advance", "For the owner: Void pay-out on a pay-out, or Advance list on a person to void a wrong advance or repayment."),
            ("Machines and tools", "Correct a maintenance entry", "Open a machine, then double-click a maintenance entry to correct it."),
            ("Activity", "Older activity", "The last 90 days are shown. Load older lines brings up more of them."),
            (None, "New logo", "The new Vriksha Studios logo is on sign-in, the menu, bills, pay slips, hang tags and staff cards."),
        ],
    ),
    (
        "2.34.0",
        [
            ("New Bill", "Sell what came out of a building", "Add recovered puts doors, old teak or scrap on the same bill, with its price, GST and weighbridge slip."),
            ("Demolition", "Old wood into the timber depot", "Open a building, then What came out: To timber depot turns beams and logs into a timber lot."),
        ],
    ),
    (
        "2.33.0",
        [
            ("Profit", "Shop, timber depot and demolition", "Money in, money out and the result for each business. Double-click a line to read what makes it up."),
            ("Expenses", "Whose expense is it", "Choose the business when you add an expense, and filter the list by business."),
            (None, "Keyboard and mouse", "Right-click any row for its actions. Ctrl+N adds, Alt+Left goes back (also the mouse side button), F1 lists every shortcut."),
        ],
    ),
    (
        "2.32.1",
        [("Statutory pay", "Dates and tick boxes", "Tick Set a date to choose a date, for example under Joining details or a demolition building. Tick boxes now show clearly in the dark theme.")],
    ),
    (
        "2.32.0",
        [("Demolition", "Pictures of the site", "Open a building, then Pictures: add photos from your GPS map camera app. The place printed on them is read for you; check it. Write a short account under Edit.")],
    ),
    (
        "2.31.0",
        [
            ("Statutory pay", "Joining details", "Pick a full-time person: what is still needed from them is listed, and Joining details records it."),
            ("Demolition", "Weighbridge sales", "A sale can be marked by weight, load or piece, with the weighbridge slip."),
            (None, "Staff notice", "Everyone is asked once to read and accept what the system records."),
        ],
    ),
    (
        "2.30.0",
        [
            ("Demolition", "Demolition contracts", "Add each old building: what was agreed, instalments and payments, loads and other costs, and the list of what came out. The statement shows where it stands."),
            ("Daily labour", "Coolies on a building", "Choose the demolition building above the day's sheet, and those days count on it."),
            ("Activity", "More in the activity log", "Lines now show what was sent with each change (double-click), screens opened and signing out."),
        ],
    ),
    (
        "2.29.0",
        [
            ("Daily labour", "Daily labour (coolies)", "Add your coolies under Workers, tick who came on Today's sheet, and pay them under To pay. Daily and weekly pay both work."),
            (None, "What's new", "After each update this short tour shows what changed. The What's new button at the bottom of the menu brings it back."),
        ],
    ),
    (
        "2.28.0",
        [("Activity", "Activity log", "Who did what, when and from which computer. On each shop PC press Set this computer's place once.")],
    ),
    (
        "2.27.0",
        [
            ("Staff", "A tidier staff list", "Each person has Edit and More. Owners draw no pay."),
            ("Statutory pay", "Pay follows the staff form", "A monthly salary fills in a new salary structure; check the split before saving."),
            ("Places", "Easier map", "Zoom the outline map with the wheel or the + and - buttons; Fit shows the whole outline."),
        ],
    ),
    (
        "2.26.0",
        [("New Bill", "Cut timber and returns", "On Add timber you can keep the offcut in stock. Timber can also be returned from Bill History.")],
    ),
]


def newest() -> str:
    return TOURS[0][0]


def has_tour(version: str) -> bool:
    return any(v == version for v, _ in TOURS)


def _effective(version: str) -> tuple:
    """A program run from source (0.0.0-dev) counts as having the newest release."""
    parsed = parse_version(version)
    return parsed if parsed and parsed != (0, 0, 0) else parse_version(newest())


def pending(seen: str, current: str, menu: set) -> list[dict]:
    """The steps to show someone who last saw the tour of `seen` ("" = never) and now runs
    `current`: every release since, oldest first. Someone new gets only the latest release."""
    now, before = _effective(current), parse_version(seen)
    releases = [(v, steps) for v, steps in TOURS if parse_version(v) <= now]
    releases = releases[:1] if before is None else [r for r in releases if parse_version(r[0]) > before]
    return [
        {"version": v, "page": page, "title": title, "text": text}
        for v, steps in reversed(releases)
        for page, title, text in steps
        if page is None or page in menu
    ]


def latest(current: str, menu: set) -> list[dict]:
    """The newest release's steps, for the What's new button."""
    return pending("", current, menu)


def seen_by(username: str) -> str:
    return app_settings.get("tour_seen").get(username, "")


def mark_seen(username: str, current: str) -> None:
    seen = dict(app_settings.get("tour_seen"))
    seen[username] = ".".join(str(n) for n in _effective(current))
    try:
        app_settings.set_value("tour_seen", seen)
    except OSError:
        pass  # it will simply be offered again
