"""
services/guide.py

The "How to use" guide: for every menu entry, how to use it and a small example. The examples are
only words; nothing is saved. A new screen needs a line here (tests/test_guide.py checks), and a
renamed button needs its line changed.
"""

# menu entry -> (how to use it, an example)
GUIDE = {
    "Home": (
        "Your starting page: today's numbers, quick buttons and what needs attention. Ctrl+K jumps to any screen.",
        "press New bill to start selling, or read Needs attention for a machine due for service.",
    ),
    "New Bill": (
        "Search an item by name or scan its tag and add it, set the quantity, choose how it is paid, then press Create bill.",
        "a buyer takes 2 teak chairs. Add the chair, make the quantity 2, choose Cash, press Create bill, then print the receipt.",
    ),
    "Till": (
        "Open till with the cash in the drawer, use Cash in or Cash out with a reason, and Close till by counting the notes.",
        "you start the day with ₹2,000. Open till with 2000. Take ₹100 for tea with Cash out and write 'tea'.",
    ),
    "Bill History": (
        "Every bill and its payment. Search by bill number to view or print one again. Delivery challans makes the paper for goods going out without a bill.",
        "a buyer lost the receipt. Type the bill number, open it and print it again.",
    ),
    "Orders": (
        "Work to be delivered later. New order records the pieces and the promised date; Record payment takes the advance and the balance.",
        "a table is ordered for next month with ₹5,000 advance. Press New order, then Record payment, and move it to Ready when made.",
    ),
    "Estimates": (
        "Work out a price for an enquiry from your costs. New estimate takes the costs and your profit; Quotation prints what the customer sees; Accept makes the order.",
        "a customer asks for a teak table. Add the wood and labour lines, set 25% profit, press Quotation, and Accept when they agree.",
    ),
    "Buyers": (
        "Your customers. Add Buyer keeps name, phone and place; Dues shows what they still have to pay.",
        "Ramesh owes ₹1,200. Search 'Ramesh', press Dues, then Remind on WhatsApp.",
    ),
    "Letters": (
        "Official letters on the shop's letterhead: quotation, order confirmation, purchase order, receipts, certificates and staff letters. Press New letter.",
        "a temple asks the price of a carved door. New letter, choose Quotation, add the line, then Open PDF to print.",
    ),
    "Website editor": (
        "Change what your website says: page words, the message at the top, the home banner, customer reviews and product labels.",
        "a festival offer. Open Top bar message, write it, give an until date, tick Show it, then Save.",
    ),
    "Journal": (
        "Posts for the website. New post takes a title, words and photos; Save draft keeps it until it is ready.",
        "write about a finished carving, Add photo, then Publish (owner) or Send for approval.",
    ),
    "Stock": (
        "Every product and how many you have. Add product adds one; ± Stock changes the count with a reason.",
        "one stool got damaged. Find the stool, press ± Stock, take away 1 and write 'damaged'.",
    ),
    "Materials": (
        "Raw materials such as wood, ply and hardware. Add material adds one; ± Stock changes the quantity with a reason.",
        "you used 3 sheets of ply. Press ± Stock on ply, take away 3 and say which work it was for.",
    ),
    "Timber": (
        "The timber yard, lot by lot. Receive a lot books wood in and works out the cubic feet as you type the sizes.",
        "20 teak planks arrive. Receive a lot, choose teak, enter the size and 20 pieces, and pick the bay.",
    ),
    "Demolition": (
        "Old buildings you take down. Add building, then record instalments, payments, costs and what came out.",
        "you agree to buy a house for ₹1 lakh. Add building, Add payment for what you paid, Add what came out for each door and beam.",
    ),
    "Purchases": (
        "Buying from suppliers. New purchase records what you ordered; Confirm when the goods arrive, which adds them to stock. Payments records what you paid, and Money we owe lists unpaid bills.",
        "you order 10 kg of nails. Save it with New purchase; when the box arrives, press Confirm.",
    ),
    "Places": (
        "Where the stock is kept. Pick a place to see what it holds; Move stock takes things from one place to another; Print count sheet gives a paper to count one place by hand.",
        "4 chairs go from the workshop to the showroom. Press Move stock, choose the chair, 4, from and to.",
    ),
    "Production": (
        "Workshop jobs: what is being made and the wood that went into it. Press New job.",
        "make a teak bed by the 20th. New job, choose the product and date, then open the job's wood to issue planks.",
    ),
    "3D Lab": (
        "Furniture pieces with their parts. Open shows the parts, build order, sizes and cutting list in the browser.",
        "before cutting wood for a cot, press Open on the cot and read its cutting list.",
    ),
    "Restoration": (
        "A record of each old carving being restored. New restoration keeps the temple, the piece and its condition.",
        "a broken pillar carving arrives. New restoration, write what is damaged, then Add photos.",
    ),
    "Designs": (
        "Patterns you can use again. New design saves one; Create a product turns it into something to sell.",
        "save a peacock panel pattern with its size and wood, so the next carver makes it the same.",
    ),
    "Machines and tools": (
        "Machines: value, next service and repairs. Tools: who has which tool, handed out and taken back.",
        "Suresh takes a chisel. On the Tools tab hand it to Suresh, and take it back in the evening.",
    ),
    "Tasks": (
        "The team's work on a board. New task gives work to a person; drag the card as it moves along.",
        "ask Ravi to polish a table by Friday. New task, give it to Ravi; he drags it to Done.",
    ),
    "Attendance": (
        "Press Check In when work starts and Check Out when it ends. Month sheet shows the whole month.",
        "you arrive at 9. Press Check In; at 6 press Check Out. The hours are worked out for you.",
    ),
    "Leave": (
        "Your leave balance and requests. Ask for leave sends one; the owner or manager approves it.",
        "you need Monday off. Press Ask for leave, choose Monday and write why.",
    ),
    "Wages": (
        "What each person is owed. Add piece work, overtime or a bonus, give an advance, and press Pay on a person.",
        "give Ravi ₹500 in advance: press Advance. On pay day press Pay and check the amount first.",
    ),
    "Daily labour": (
        "Coolies. Add worker once, tick who came on Today's sheet, then Save the day. Pay them under To pay. Print month register gives the muster roll and wage register.",
        "two men unload timber today. Tick both, Save the day, and pay them under To pay in the evening.",
    ),
    "Statutory pay": (
        "Monthly salary with PF, ESI and professional tax. Pick a person, save what they earn, then Work out the month. ESI and PF files makes the two monthly upload files.",
        "choose Anita, enter basic and HRA, press Save structure, then Work out the month to see the net pay.",
    ),
    "Staff": (
        "Who works here and can sign in. Add staff gives a name, username, role and pay; More has the other actions.",
        "a new salesman joins. Add staff, choose the sales role and enter his daily wage.",
    ),
    "Staff letters": (
        "HR and staff letters on the shop letterhead: offer, appointment, payslip, salary revision, warning, experience and settlement letters.",
        "issue an offer letter or payslip for a team member with New letter.",
    ),
    "Expenses": (
        "Money going out that is not timber or wages, such as rent, power and transport. Press Add expense.",
        "the power bill is ₹2,400. Add expense, choose the heading and the business, enter 2400 and save.",
    ),
    "Profit": (
        "Money in, money out and the result for each business, month by month. Double-click a line to see what makes it up.",
        "did the timber depot earn this month? Read its result, then double-click to see where the money went.",
    ),
    "Budgets": (
        "A spending limit for machines and raw materials. The bar turns amber at 80% and red when used up.",
        "set ₹20,000 a month for materials with Set a budget, and check the bar before a big purchase.",
    ),
    "Accounts": (
        "The books: profit and loss, balance sheet, trial balance and every entry, for the period you pick.",
        "the accountant asks for last year. Pick the dates and open Profit and loss.",
    ),
    "Loans": (
        "Money borrowed and its interest. Add loan records it; Pay back records what you return; Where used notes what the money was spent on.",
        "you borrow ₹50,000 at ₹2 per 100 a month. Add loan, and each month press Pay back for the interest.",
    ),
    "Reports": (
        "Summaries of sales, items running low, GST for the accountant and what sells.",
        "before ordering, read Low Stock Alerts to see what is about to run out.",
    ),
    "Roles": (
        "Who may do what. Each role is a list of ticked actions; New role makes another.",
        "make 'Shop supervisor': New role, tick billing and stock, leave money unticked, then Save.",
    ),
    "Activity": (
        "Who did what, when and from which computer. Pick a day, a person or a word.",
        "a bill is missing. Type 'delete' in Find and press Enter to see who removed it.",
    ),
    "Shop settings": (
        "Delivery pincodes, policy promises, payment details, letter wording, alerts and the website's usual words.",
        "you start delivering to a new area: add its pincode (or the first digits, for a whole area) under Delivery and website, then Save.",
    ),
    "Backup": (
        "The copy of everything kept in Google Drive: when it last ran, when it runs next, and Back up now.",
        "before changing many prices, press Back up now, then Refresh after a few minutes.",
    ),
}


def groups(menu: list, sections: dict) -> list:
    """The menu groups that hold at least one of this person's screens."""
    return [name for name, labels in sections.items() if any(label in menu for label in labels)]


def steps(menu: list, sections: dict, group: str | None = None) -> list[dict]:
    """One tour step per screen in `menu` (kept in its order), for one group or for everything."""
    group_of = {label: name for name, labels in sections.items() for label in labels}
    return [
        {
            "page": label,
            "group": group_of.get(label, "Start here"),
            "title": label,
            "text": f"{GUIDE[label][0]}\n\nExample: {GUIDE[label][1]}",
        }
        for label in menu
        if label in GUIDE and (group is None or group_of.get(label) == group)
    ]
