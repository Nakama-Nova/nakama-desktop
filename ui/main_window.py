"""
ui/main_window.py

Main application shell — dark sidebar with emoji icons, active state,
auto-refresh on page switch, and themed layout.
"""

import logging

import requests

from PyQt6.QtWidgets import (
    QMainWindow,
    QWidget,
    QHBoxLayout,
    QVBoxLayout,
    QPushButton,
    QDialog,
    QStackedWidget,
    QLabel,
    QMessageBox,
    QFrame,
    QScrollArea,
    QTabBar,
    QTableWidget,
    QMenu,
)
from PyQt6.QtCore import QSize, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QKeySequence, QShortcut
from PyQt6.QtWidgets import QApplication

from services import notifications_service as ns
from ui.assets import logo_path, scaled_pixmap
from ui.components.bootstrap import Button
from ui.components.carvings import attach_empty_state
from ui.components.cards import elevate
from ui.components.glass import AnimatedSidebar, BusyLine, CommandTopBar, SlidingPill
from ui.components.pages import ScrollingPages
from ui.components.goto_dialog import GoToDialog
from ui import icons
from ui.actions import WindowActions
from ui.icons import IconButton
from ui.theme import Theme, Colors, Fonts, Radius, Spacing

from ui.dashboard_window import DashboardWindow
from ui.inventory_window import InventoryWindow
from ui.sales_screen import SalesScreen
from ui.customers_screen import CustomersScreen
from ui.leave_screen import LeaveScreen
from ui.reports_screen import ReportsScreen
from ui.sales_history_screen import SalesHistoryScreen
from ui.attendance_screen import AttendanceScreen
from ui.lab_screen import LabScreen
from ui.materials_screen import MaterialsScreen
from ui.purchases_screen import PurchasesScreen
from services import activity_service, guide, tours
from ui.activity_screen import ActivityScreen
from ui.backup_screen import BackupScreen
from ui.shop_settings_screen import ShopSettingsScreen
from services.agreement_service import SIGNATURE
from ui.demolition_agreement import SignatureDialog
from ui.demolition_screen import DemolitionScreen
from ui.labour_screen import LabourScreen
from ui.notice_dialog import NoticeDialog
from ui.tour_dialog import TourDialog
from services.notice_service import NoticeService
from ui.roles_screen import RolesScreen
from ui.staff_screen import StaffScreen, change_my_password
from ui.two_step_dialog import two_step_sign_in
from ui.expenses_screen import ExpensesScreen
from ui.payroll_screen import PayrollScreen
from ui.profit_screen import ProfitScreen
from ui.restoration_screen import RestorationScreen
from ui.orders_screen import OrdersScreen
from ui.designs_screen import DesignsScreen
from ui.letters_screen import LettersScreen
from ui.estimates_screen import EstimatesScreen
from ui.journal_screen import JournalScreen
from ui.website_screen import WebsiteScreen
from ui.tasks_screen import TasksScreen
from ui.places_screen import PlacesScreen
from ui.till_screen import TillScreen
from ui.statutory_screen import StatutoryScreen
from ui.timber_screen import TimberScreen
from ui.production_screen import ProductionScreen
from ui.machines_screen import MachinesScreen
from ui.budgets_screen import BudgetsScreen
from ui.finance_screen import FinanceScreen
from ui.loans_screen import LoansScreen
from ui.live import LiveRefresh
from ui.notifier import Notifier
from ui.workers import on_busy_changed, run_async
from ui.updater import UpdateBanner, Updater
from services.version import APP_VERSION
from services.api_client import SessionExpiredError, set_session_expired_hook
from services.session import Session
from services.sync_service import SyncService
from services.event_bus import EventBus, SALE_CREATED

logger = logging.getLogger(__name__)

# How often to run a background push/pull sync cycle, in milliseconds.
SYNC_INTERVAL_MS = 60_000

SIDEBAR_WIDTH = 232
COMPACT_WIDTH = 80  # icons only, on a window narrower than COMPACT_BELOW
COMPACT_BELOW = 1200  # below this the sidebar glides to an icon-only rail
LOGO_BOX = QSize(58, 76)  # the logo is about 3:4; this box keeps it sharp and inside the header

# What each list screen says when it has no rows (title, hint, carving set). The screens
# need no change: MainWindow lays the empty state over each screen's table.
EMPTY_STATES = {
    "New Bill": ("No items on this bill yet", "Search for an item above, or scan its code, to start the bill.", "temple"),
    "Bill History": ("No bills found", "Bills you save will be listed here. Change the date filter to look at another day.", "dark"),
    "Orders": ("No orders yet", "Orders from the counter and from the website will appear here.", "horse"),
    "Buyers": ("No buyers yet", "Add a buyer to keep their name, phone and bills together.", "dark-horse"),
    "Estimates": ("No estimates yet", "Work out a price for an enquiry with New estimate.", "pillar"),
    "Letters": ("No letters yet", "Quotes and letters you issue will be listed here.", "pillar"),
    "Journal": ("No posts yet", "Write one with New post. It shows on the website once published.", "temple"),
    "Stock": ("Nothing in stock yet", "Add your first product to start keeping stock.", "temple"),
    "Places": ("No stock counted at a place yet", "Move stock to a place, or receive a purchase there, and it will be listed here.", "horse"),
    "Materials": ("No materials yet", "Wood and other materials you add will be listed here.", "dark"),
    "Purchases": ("No purchases yet", "Record what you buy and it will show here.", "horse"),
    "Production": ("No jobs yet", "Add a job with New job, then issue timber to it from the Timber screen.", "temple"),
    "3D Lab": ("No 3D models yet", "Scan a carving and its model will appear here.", "dark-horse"),
    "Restoration": ("No restoration jobs yet", "Temple and heritage work you take up will be tracked here.", "pillar"),
    "Designs": ("No designs yet", "Designs you save will be listed here.", "temple"),
    "Machines and tools": ("No machines or tools yet", "Add a machine or tool to keep track of its service and who has it.", "pillar"),
    "Attendance": ("No attendance marked", "Mark who came in and it will be listed here.", "dark"),
    "Wages": ("No wages to show", "Wages due and paid will appear here.", "horse"),
    "Staff": ("No staff accounts yet", "People you add will be listed here.", "dark-horse"),
    "Expenses": ("No expenses yet", "Add an expense to see it here.", "pillar"),
    "Profit": ("No figures yet", "Profit shows once there are bills and expenses.", "temple"),
    "Budgets": ("No budgets set yet", "The owner can set a monthly or yearly budget for machines and raw materials.", "horse"),
    "Reports": ("No report data yet", "Reports fill in as bills are saved.", "dark"),
}


class MainWindow(QMainWindow):
    # Emitted when the server rejects our token. A signal, not a direct call: the
    # update check runs on a worker thread, and dialogs belong to the GUI thread.
    session_expired = pyqtSignal()

    # (icon, label, page index in content_stack). Listed in the order they appear in the side
    # panel, grouped under the headings in NAV_SECTIONS; Home stands alone at the top.
    NAV_ITEMS = [
        ("🏠", "Home", 0),
        ("🧾", "New Bill", 1),
        ("🧮", "Till", 24),
        ("📜", "Bill History", 4),
        ("📋", "Orders", 15),
        ("📐", "Estimates", 35),
        ("👤", "Buyers", 3),
        ("✉️", "Letters", 17),
        ("📦", "Stock", 2),
        ("🌳", "Materials", 8),
        ("🪵", "Timber", 25),
        ("🏚️", "Demolition", 29),
        ("🛒", "Purchases", 9),
        ("📍", "Places", 18),
        ("✅", "Tasks", 32),
        ("🔨", "Production", 33),
        ("🧊", "3D Lab", 7),
        ("🏛️", "Restoration", 14),
        ("🎨", "Designs", 16),
        ("🛠️", "Machines and tools", 19),
        ("👷", "Attendance", 6),
        ("📅", "Leave", 23),
        ("💰", "Wages", 11),
        ("🧺", "Daily labour", 28),
        ("🧾", "Statutory pay", 26),
        ("👥", "Staff", 10),
        ("💸", "Expenses", 12),
        ("💹", "Profit", 13),
        ("🎯", "Budgets", 20),
        ("📒", "Accounts", 21),
        ("🤝", "Loans", 31),
        ("📊", "Reports", 5),
        ("🌐", "Website editor", 36),
        ("📰", "Journal", 30),
        ("🔑", "Roles", 22),
        ("🕘", "Activity", 27),
        ("☁", "Backup", 34),
        ("⚙️", "Shop settings", 37),
    ]
    NAV_SECTIONS = {
        "Selling": ["New Bill", "Till", "Bill History", "Orders", "Estimates", "Buyers", "Letters"],
        "Stock and buying": ["Stock", "Materials", "Timber", "Demolition", "Purchases", "Places"],
        "Workshop": ["Tasks", "Production", "3D Lab", "Restoration", "Designs", "Machines and tools"],
        "People and pay": ["Attendance", "Leave", "Wages", "Daily labour", "Statutory pay", "Staff"],
        "Money": ["Expenses", "Profit", "Budgets", "Accounts", "Loans", "Reports"],
        "Website": ["Website editor", "Journal"],
        "Access": ["Shop settings", "Roles", "Activity", "Backup"],
    }
    WORKSPACES = [
        ("🏠", "Home", ["Home"]),
        ("🧾", "Billing (POS)", ["New Bill", "Bill History", "Till"]),
        ("📋", "Orders & Quotes", ["Orders", "Estimates", "Letters"]),
        ("👤", "Buyers", ["Buyers"]),
        ("📦", "Inventory", ["Stock", "Materials", "Timber", "Places", "Demolition"]),
        ("🔨", "Workshop", ["Tasks", "Production", "3D Lab", "Restoration", "Designs", "Machines and tools"]),
        ("🛒", "Purchases", ["Purchases"]),
        ("👥", "Team & Pay", ["Staff", "Attendance", "Leave", "Wages", "Daily labour", "Statutory pay"]),
        ("💰", "Money", ["Expenses", "Profit", "Reports", "Accounts", "Budgets", "Loans"]),
        ("🌐", "Website", ["Website editor", "Journal"]),
        ("⚙️", "Settings", ["Shop settings", "Roles", "Activity", "Backup"]),
    ]
    # A menu entry shows when the user may use its main action (any one of these).
    NAV_ACTIONS = {
        "Home": ("items:item:read", "attendance:record:read_own", "sales:sale:create", "reports:dashboard:read"),
        "New Bill": ("sales:sale:create",),
        "Till": ("pos:till:open", "pos:till:manage"),
        "Bill History": ("sales:sale:read",),
        "Orders": ("sales:order:read",),
        "Estimates": ("sales:estimate:read",),
        "Buyers": ("sales:customer:read",),
        "Letters": ("letters:quotation:issue", "letters:order_confirmation:issue", "letters:purchase_receipt:issue", "letters:completion_certificate:issue"),
        "Journal": ("site:journal:write",),
        "Website editor": ("site:content:manage",),
        "Tasks": ("tasks:task:work",),
        "Stock": ("items:item:read",),
        "Materials": ("inventory:raw_material:read",),
        "Timber": ("timber:lot:read",),
        "Purchases": ("purchases:purchase:create", "finance:ledger:read"),  # the accountant looks
        "Places": ("inventory:stock_location:view",),
        "Production": ("production:job:read",),
        "3D Lab": ("lab:part:read",),
        "Restoration": ("restoration:project:access",),
        "Designs": ("restoration:project:access",),
        "Machines and tools": ("machines:tool:view",),
        "Attendance": ("attendance:record:read_own", "attendance:record:read_all"),
        "Leave": ("leave:request:create", "leave:request:approve"),
        "Statutory pay": ("statutory:payroll:read",),
        "Wages": ("payroll:records:read_all",),  # plus the self-service rule in _can_see
        "Staff": ("people:user:create", "people:user:update"),
        "Expenses": ("expenses:expense:write", "expenses:expense:read"),
        "Profit": ("items:cost:read",),
        "Budgets": ("budgets:budget:read",),
        "Accounts": ("finance:ledger:read",),
        "Loans": ("finance:ledger:read",),
        "Reports": ("reports:report:read",),
        "Roles": ("iam:role:read",),
        "Activity": ("activity:log:read",),
        "Backup": ("system:backup:read",),
        "Shop settings": ("system:settings:manage", "site:content:manage", "letters:terms:write"),
        "Demolition": ("demolition:building:read",),
        "Daily labour": ("labour:casual:read",),
    }

    def __init__(self):
        super().__init__()
        self._signing_out = False
        self._sync_running = False
        self._assistant_info = None  # what the server says this person may ask; None = off, old server or unreachable
        self._assistant_dialog = None
        self._assistant_loading = False
        self._assistant_tried_at = None  # monotonic time of the last check, so a failed one is retried only now and then
        self.session_expired.connect(self._on_session_expired)
        set_session_expired_hook(self.session_expired.emit)
        self.setWindowTitle("Vriksha Studios — Staff desk")
        self.setStyleSheet(Theme.global_stylesheet())
        app = QApplication.instance()
        if app is not None:
            Theme.install(app)

        # Open at 1200x750, or the whole usable screen on a small one (1366x768 laptops
        # lose a strip to the taskbar), and centre it.
        screen = self.screen().availableGeometry()
        width, height = min(1200, screen.width()), min(750, screen.height())
        self.setMinimumSize(min(1024, screen.width()), min(600, screen.height()))
        self.resize(width, height)
        self.move(screen.x() + (screen.width() - width) // 2, screen.y() + (screen.height() - height) // 2)

        central = QWidget()
        self.setCentralWidget(central)
        main_layout = QHBoxLayout(central)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.setSpacing(0)

        # ── Sidebar ───────────────────────────────────
        self.sidebar = AnimatedSidebar(SIDEBAR_WIDTH, COMPACT_WIDTH)
        self.sidebar.setObjectName("sidebar")
        self.sidebar.settled.connect(self._apply_compact_labels)  # labels come back once the rail has widened
        self.sidebar.setStyleSheet(
            f"QFrame#sidebar {{ background-color: {Colors.RAIL_BG}; border: none; border-radius: 18px; }}"
        )
        # the rail floats: a rounded card with the page's own colour all round it
        central.setObjectName("deskFrame")
        central.setStyleSheet(f"QWidget#deskFrame {{ background-color: {Colors.BG}; }}")
        main_layout.setContentsMargins(10, 10, 0, 10)
        elevate(self.sidebar, blur=28, dy=6, alpha=70)
        sidebar_layout = QVBoxLayout(self.sidebar)
        sidebar_layout.setContentsMargins(0, 0, 0, 0)
        sidebar_layout.setSpacing(0)

        # Brand header: the Vriksha logo beside the name
        brand_container = QFrame()
        brand_container.setStyleSheet(
            "QFrame { background: transparent; border: none; }"
            "QLabel { border: none; background: transparent; }"
        )
        brand_layout = QHBoxLayout(brand_container)
        self._brand_layout = brand_layout
        brand_layout.setContentsMargins(Spacing.MD, Spacing.MD, Spacing.MD, Spacing.MD)
        brand_layout.setSpacing(Spacing.SM + 4)

        self.logo_lbl = QLabel()
        self.logo_lbl.setFixedSize(LOGO_BOX)
        self.logo_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        logo = scaled_pixmap(logo_path(), LOGO_BOX.height(), False, self.devicePixelRatioF())
        if not logo.isNull():
            self.logo_lbl.setPixmap(logo)
        # the logo is brown and gold, and the rail is deep teak: give it a light plate to sit on
        self.logo_lbl.setStyleSheet("background: #FBF6EC; border-radius: 12px;")
        brand_layout.addWidget(self.logo_lbl)

        brand_text = QVBoxLayout()
        brand_text.setSpacing(0)
        brand_text.addStretch()
        brand_lbl = QLabel("Vriksha Studios")
        brand_lbl.setStyleSheet(f"""
            font-family: '{Fonts.HEADING_FAMILY}', Georgia, serif;
            font-size: 20px;
            font-weight: bold;
            color: {Colors.RAIL_ACCENT};
        """)
        brand_lbl.setWordWrap(True)  # the name wraps to two lines rather than being cut off
        brand_text.addWidget(brand_lbl)
        brand_sub = QLabel("Staff desk")
        brand_sub.setStyleSheet(f"font-size: {Fonts.CAPTION}px; color: {Colors.RAIL_HEADING};")
        brand_text.addWidget(brand_sub)
        self._brand_words = [brand_lbl, brand_sub]
        brand_text.addStretch()
        brand_layout.addLayout(brand_text, 1)

        self._manual_compact: bool | None = None
        self.collapse_btn = QPushButton("◀")
        self.collapse_btn.setFixedSize(26, 26)
        self.collapse_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.collapse_btn.setToolTip("Collapse / expand sidebar")
        self.collapse_btn.setStyleSheet(
            f"QPushButton {{ background: transparent; color: {Colors.RAIL_HEADING}; border: none; border-radius: 6px; font-size: 11px; }}"
            f"QPushButton:hover {{ background: {Colors.RAIL_HOVER}; color: {Colors.RAIL_ACTIVE_TEXT}; }}"
        )
        self.collapse_btn.clicked.connect(lambda _=False: self._toggle_sidebar_manual())
        brand_layout.addWidget(self.collapse_btn)

        sidebar_layout.addWidget(brand_container)

        # Nav buttons
        sidebar_layout.addSpacing(Spacing.SM)
        self._nav_buttons: list[QPushButton] = []
        self._nav_mapping: dict[int, QPushButton] = {}
        self._headings: list[QPushButton] = []
        self._groups: dict[str, list[QPushButton]] = {}
        self._collapsed: set[str] = set()
        self._page_group: dict[int, str] = {}
        self._page_workspace: dict[int, tuple[str, list[tuple[str, int]]]] = {}
        self._active_workspace: str = ""
        self._compact = False

        nav_box = QWidget()
        nav_box.setObjectName("navBox")
        nav_box.setStyleSheet("QWidget#navBox { background: transparent; }")
        self._pill = SlidingPill(nav_box, Colors.RAIL_ACTIVE)
        nav_layout = QVBoxLayout(nav_box)
        nav_layout.setContentsMargins(Spacing.SM, 0, Spacing.SM, Spacing.SM)
        nav_layout.setSpacing(4)
        self._dividers: list[QFrame] = []
        item_by_label = {label: (icon, label, idx) for icon, label, idx in self.NAV_ITEMS}
        for ws_icon, ws_name, sub_labels in self.WORKSPACES:
            allowed_subs = [
                (label, item_by_label[label][2])
                for label in sub_labels
                if label in item_by_label and self._can_see(label)
            ]
            if not allowed_subs:
                continue
            first_idx = allowed_subs[0][1]
            btn = self._create_nav_button(ws_icon, ws_name, first_idx)
            self._nav_buttons.append(btn)
            for _, sub_idx in allowed_subs:
                self._nav_mapping[sub_idx] = btn
                self._page_workspace[sub_idx] = (ws_name, allowed_subs)
            nav_layout.addWidget(btn)
        nav_layout.addStretch()
        nav_scroll = QScrollArea()
        nav_scroll.setWidgetResizable(True)
        nav_scroll.setFrameShape(QFrame.Shape.NoFrame)
        nav_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        nav_scroll.setStyleSheet(
            "QScrollArea { background: transparent; border: none; }"
            f"QScrollBar:vertical {{ width: 6px; background: transparent; }}"
            f"QScrollBar::handle:vertical {{ background: {Colors.RAIL_LINE}; border-radius: 3px; min-height: 24px; }}"
            "QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }"
            "QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: transparent; }"
        )
        nav_scroll.setWidget(nav_box)
        nav_scroll.viewport().setAutoFillBackground(False)
        nav_box.setAutoFillBackground(False)
        self.nav_scroll = nav_scroll
        sidebar_layout.addWidget(nav_scroll, 1)

        # Version, and a manual "check for updates"
        self.update_btn = IconButton(f"⬆  Updates  ·  v{APP_VERSION}")
        self.update_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.update_btn.setStyleSheet(self._footer_button_css())
        self.update_btn.clicked.connect(lambda: self.updater.check(manual=True))
        sidebar_layout.addWidget(self.update_btn)
        self.news_btn = IconButton("✨  What's new")
        self.news_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.news_btn.setStyleSheet(self._footer_button_css())
        self.news_btn.clicked.connect(lambda _=False: self.show_tour(replay=True))
        sidebar_layout.addWidget(self.news_btn)
        self.guide_btn = IconButton("📖  How to use")
        self.guide_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.guide_btn.setStyleSheet(self._footer_button_css())
        self.guide_btn.clicked.connect(
            lambda _=False: self._guide_menu().exec(self.guide_btn.mapToGlobal(self.guide_btn.rect().topRight()))
        )
        sidebar_layout.addWidget(self.guide_btn)
        sidebar_layout.addSpacing(Spacing.SM)  # clear of the rounded bottom corners
        self._footer = [(self.update_btn, "⬆", f"Updates  ·  v{APP_VERSION}"), (self.news_btn, "✨", "What's new"), (self.guide_btn, "📖", "How to use")]

        main_layout.addWidget(self.sidebar)

        # ── Navbar + content area ─────────────────────
        content_wrapper = QWidget()
        content_wrapper.setStyleSheet(f"background-color: {Colors.BG};")
        content_layout = QVBoxLayout(content_wrapper)
        content_layout.setContentsMargins(0, 0, 0, 0)
        content_layout.setSpacing(0)

        # Navbar: page title on the left; notifications, who is signed in, sign out on the right
        self.navbar = CommandTopBar()
        # Ask: the chat box. Hidden until the server says the assistant is on for this person.
        self.ask_btn = Button("Ask", "secondary", "sm", outline=True)
        self.ask_btn.setToolTip("Ask about your shop (Ctrl+J)")
        self.ask_btn.setVisible(False)
        self.ask_btn.clicked.connect(self._open_assistant)
        self.navbar.add_right(self.ask_btn)
        # Notifications: a count of what is new, and the list
        self.bell_btn = Button("🔔", "secondary", "sm", outline=True)
        self.bell_btn.setToolTip("Notifications")
        self.navbar.add_right(self.bell_btn)
        # Who is signed in: their role, and the menu with change password and sign out
        self.role_badge = self.navbar.make_account_button(
            self._role_text(), lambda: change_my_password(self), self._handle_logout, self._open_settings,
            (lambda: SignatureDialog(self).exec()) if Session.can(SIGNATURE) else None,
            on_two_step=lambda: two_step_sign_in(self),
        )
        self.navbar.add_right(self.role_badge)
        self.navbar.goto_requested.connect(self._open_goto)
        content_layout.addWidget(self.navbar)
        self.busy_line = BusyLine()  # a thin gold line under the bar while anything loads in the background
        content_layout.addWidget(self.busy_line)
        on_busy_changed(self.busy_line.set_busy)  # the line glides while a screen fetches in the background

        self.workspace_tabs = QTabBar()
        self.workspace_tabs.setExpanding(False)
        self.workspace_tabs.setDrawBase(False)
        self.workspace_tabs.setStyleSheet(
            f"QTabBar {{ background: {Colors.NAVBAR_BG}; border-bottom: 1px solid {Colors.BORDER}; padding: 0 {Spacing.MD}px; }}"
            f"QTabBar::tab {{ padding: 8px 14px; color: {Colors.TEXT_SECONDARY}; font-size: {Fonts.BODY_SM}px; font-weight: 600; border: none; border-bottom: 2px solid transparent; }}"
            f"QTabBar::tab:hover {{ color: {Colors.TEXT_PRIMARY}; background: {Colors.SIDEBAR_HOVER}; }}"
            f"QTabBar::tab:selected {{ color: {Colors.TEXT_PRIMARY}; border-bottom: 2px solid {Colors.SIDEBAR_ACCENT}; }}"
        )
        self.workspace_tabs.setVisible(False)
        self.workspace_tabs.currentChanged.connect(self._on_workspace_tab)
        content_layout.addWidget(self.workspace_tabs)

        self.content_stack = ScrollingPages()  # a screen too big for the window scrolls instead of being cut off
        self.update_banner = UpdateBanner()
        content_layout.addWidget(self.update_banner)
        content_layout.addWidget(self.content_stack)
        main_layout.addWidget(content_wrapper)

        # Initialize screens
        self.dashboard_view = DashboardWindow()
        self.sales_view = SalesScreen()
        self.sales_view.counter_mode_requested.connect(self.toggle_counter_mode)
        self.inventory_view = InventoryWindow()
        self.customers_view = CustomersScreen()
        self.sales_history_view = SalesHistoryScreen()
        self.reports_view = ReportsScreen()
        self.attendance_view = AttendanceScreen()
        self.lab_view = LabScreen()
        self.materials_view = MaterialsScreen()
        self.purchases_view = PurchasesScreen()
        self.staff_view = StaffScreen()
        self.payroll_view = PayrollScreen()
        self.expenses_view = ExpensesScreen()
        self.profit_view = ProfitScreen()
        self.restoration_view = RestorationScreen()
        self.orders_view = OrdersScreen()
        self.designs_view = DesignsScreen()
        self.letters_view = LettersScreen()
        self.estimates_view = EstimatesScreen()
        self.places_view = PlacesScreen()
        self.machines_view = MachinesScreen()
        self.budgets_view = BudgetsScreen()
        self.finance_view = FinanceScreen()
        self.roles_view = RolesScreen()
        self.leave_view = LeaveScreen()
        self.till_view = TillScreen()
        self.timber_view = TimberScreen()
        self.statutory_view = StatutoryScreen()
        self.activity_view = ActivityScreen()
        self.backup_view = BackupScreen()
        self.shop_settings_view = ShopSettingsScreen()
        self.labour_view = LabourScreen()
        self.demolition_view = DemolitionScreen()
        self.journal_view = JournalScreen()
        self.website_view = WebsiteScreen()
        self.loans_view = LoansScreen()
        self.tasks_view = TasksScreen()
        self.production_view = ProductionScreen()

        self.content_stack.addWidget(self.dashboard_view)  # 0
        self.content_stack.addWidget(self.sales_view)  # 1
        self.content_stack.addWidget(self.inventory_view)  # 2
        self.content_stack.addWidget(self.customers_view)  # 3
        self.content_stack.addWidget(self.sales_history_view)  # 4
        self.content_stack.addWidget(self.reports_view)  # 5
        self.content_stack.addWidget(self.attendance_view)  # 6
        self.content_stack.addWidget(self.lab_view)  # 7
        self.content_stack.addWidget(self.materials_view)  # 8
        self.content_stack.addWidget(self.purchases_view)  # 9
        self.content_stack.addWidget(self.staff_view)  # 10
        self.content_stack.addWidget(self.payroll_view)  # 11
        self.content_stack.addWidget(self.expenses_view)  # 12
        self.content_stack.addWidget(self.profit_view)  # 13
        self.content_stack.addWidget(self.restoration_view)  # 14
        self.content_stack.addWidget(self.orders_view)  # 15
        self.content_stack.addWidget(self.designs_view)  # 16
        self.content_stack.addWidget(self.letters_view)  # 17
        self.content_stack.addWidget(self.places_view)  # 18
        self.content_stack.addWidget(self.machines_view)  # 19
        self.content_stack.addWidget(self.budgets_view)  # 20
        self.content_stack.addWidget(self.finance_view)  # 21
        self.content_stack.addWidget(self.roles_view)  # 22
        self.content_stack.addWidget(self.leave_view)  # 23
        self.content_stack.addWidget(self.till_view)  # 24
        self.content_stack.addWidget(self.timber_view)  # 25
        self.content_stack.addWidget(self.statutory_view)  # 26
        self.content_stack.addWidget(self.activity_view)  # 27
        self.content_stack.addWidget(self.labour_view)  # 28
        self.content_stack.addWidget(self.demolition_view)  # 29
        self.content_stack.addWidget(self.journal_view)  # 30
        self.content_stack.addWidget(self.loans_view)  # 31
        self.content_stack.addWidget(self.tasks_view)  # 32
        self.content_stack.addWidget(self.production_view)  # 33
        self.content_stack.addWidget(self.backup_view)  # 34
        self.content_stack.addWidget(self.estimates_view)  # 35
        self.content_stack.addWidget(self.website_view)  # 36
        self.content_stack.addWidget(self.shop_settings_view)  # 37

        Theme.stripe_tables(self)
        self._decorate_empty_states()
        self._install_shortcuts()

        # Show Home at once; its numbers load right after the window is on screen
        allowed = self._get_allowed_nav_items()
        role_name = str(getattr(Session.get_role(), "value", Session.get_role()) or "").lower()
        preferred = {"sales": "New Bill", "artisan": "Restoration", "worker": "Tasks"}.get(role_name)
        start_idx = next((idx for _, lbl, idx in allowed if lbl == preferred), None) if preferred else None
        if start_idx is None:
            start_idx = allowed[0][2] if allowed else 0
        self._switch_page(start_idx, refresh=False)  # role-aware landing page
        QTimer.singleShot(0, self._refresh_current)

        # ── Background sync ───────────────────────────
        # Runs the offline sync engine (push queued outbox operations, then
        # pull incremental updates) on a timer so it's actually exercised —
        # previously SyncService was never invoked from anywhere in the app.
        self._sync_service = SyncService()
        self._sync_timer = QTimer(self)
        self._sync_timer.timeout.connect(self._sync_async)
        self._sync_timer.start(SYNC_INTERVAL_MS)

        # The connection chip in the top bar: is the server reachable, and how many bills wait
        self._conn_timer = QTimer(self)
        self._conn_timer.timeout.connect(self._refresh_connection)
        self._conn_timer.start(5000)
        self._refresh_connection()
        self.statusBar().setSizeGripEnabled(False)
        self.statusBar().setStyleSheet(
            f"QStatusBar {{ background: {Colors.CARD_BG}; color: {Colors.TEXT_SECONDARY};"
            f" border-top: 1px solid {Colors.CARD_BORDER}; font-size: {Fonts.BODY_SM}px; }}"
        )

        # Desktop notifications (website orders, money received, low stock, finished scans)
        QTimer.singleShot(2500, self._load_person)  # who is signed in, for the top bar, once the window is up
        QTimer.singleShot(1500, self._load_shop_settings)
        # and whether the chat box is on (its own timer, so closing the window cancels it)
        self._assistant_timer = QTimer(self)
        self._assistant_timer.setSingleShot(True)
        self._assistant_timer.timeout.connect(self._load_assistant)
        self._assistant_timer.start(3000)
        self.notifier = Notifier(self)
        self.notifier.changed.connect(self._show_unread)
        self.notifier.open_screen.connect(self._open_screen)
        self.notifier.open_target.connect(self._open_target)
        self.bell_btn.clicked.connect(lambda: self.notifier.show_list())
        self._show_unread()
        self.notifier.start()

        # The server says what changed, so screens need not wait for the timers above (which stay,
        # for a server without GET /events or a dropped link)
        self.live = LiveRefresh(self)
        self.live.start()

        # Tell the user when a newer version is published (installed builds only)
        self.updater = Updater(self, self.update_banner)
        self.updater.start()
        # Run one cycle shortly after startup too, rather than waiting a
        # full interval for the first sync.
        QTimer.singleShot(2000, self._sync_async)

    def _load_shop_settings(self):
        """Keep this computer's copy of the shop's UPI ID and letter defaults up to date."""
        from services.shop_settings import ShopSettingsService
        from ui.workers import run_async

        run_async(ShopSettingsService().load, lambda _groups: None, lambda _exc: None)

    def _load_person(self):
        """Ask the server for this person's name in the background: it only decorates the top bar."""
        from services.api_client import APIClient
        from ui.workers import run_async

        def apply(me):
            if isinstance(me, dict):
                self.navbar.set_person(me.get("full_name") or me.get("username") or "")

        run_async(lambda: APIClient()._get("/auth/me", Session.get_token(), quiet=True), apply, lambda _exc: None)

    # ------------------------------------------------------------------
    # The chat box (backend /assistant)
    # ------------------------------------------------------------------
    ASSISTANT_RETRY_SECONDS = 60

    def _load_assistant(self):
        """Ask the server whether the assistant is on for this person; show the Ask button if so."""
        import time

        from services.assistant_service import AssistantService

        if self._assistant_loading or self._assistant_info is not None or self._signing_out:
            return
        self._assistant_loading = True
        self._assistant_tried_at = time.monotonic()

        def apply(info):
            self._assistant_loading = False
            if info and not self._signing_out:
                self._assistant_info = info
                self.ask_btn.setVisible(True)

        def failed(_exc):
            self._assistant_loading = False  # off, old server or no connection: try again later

        run_async(AssistantService().capabilities, apply, failed)

    def _open_assistant(self):
        """Ctrl+J or the Ask button: the chat window (one per sign-in, so the conversation stays)."""
        if self._assistant_info is None:
            return
        from services.assistant_service import suggestions
        from ui.assistant_dialog import AssistantDialog

        if self._assistant_dialog is None:
            self._assistant_dialog = AssistantDialog(self, suggestions=suggestions(self._assistant_info))
        self._assistant_dialog.show()
        self._assistant_dialog.raise_()
        self._assistant_dialog.activateWindow()
        self._assistant_dialog.input.setFocus()

    def _refresh_connection(self):
        """Online unless the last request found the server down; waiting = bills not yet sent."""
        import time

        from database.outbox_repository import OutboxRepository
        from services import api_client

        try:
            waiting = len(OutboxRepository().get_pending())
        except Exception:  # a locked or missing local database must not break the window
            waiting = 0
        online = time.monotonic() >= api_client._down_until
        self.navbar.set_connection(online, waiting)
        # the chat box was not reachable at start-up (no connection, or the server was updating): look again now and then
        if (
            online
            and self._assistant_info is None
            and self._assistant_tried_at is not None
            and time.monotonic() - self._assistant_tried_at >= self.ASSISTANT_RETRY_SECONDS
        ):
            self._load_assistant()

    def _show_unread(self):
        n = self.notifier.unread
        self.bell_btn.setText(f"🔔  {n}" if n else "🔔")
        self.bell_btn.setToolTip(f"Notifications, {n} new" if n else "Notifications")

    def _open_screen(self, screen: str):
        """Open the screen a notification is about, if this user has it in the side panel."""
        label = ns.SCREEN_LABELS.get(screen)
        index = next((i for _, name, i in self.NAV_ITEMS if name == label), None)
        if index is not None and index in self._nav_mapping:
            self._switch_page(index)

    def _open_target(self, screen: str, target_id: str):
        """...and the one thing on it that the notification is about."""
        if screen == "tasks" and self.content_stack.currentWidget() is self.tasks_view:  # it was allowed to open
            self.tasks_view.open_task(target_id)

    # ------------------------------------------------------------------
    # Background sync cycle
    # ------------------------------------------------------------------
    def _sync_work(self):
        """
        The slow part of a sync cycle: the network and the local outbox. It touches no
        widget, so it can run on a background thread. Returns the push result, or None
        when the server cannot be reached.
        """
        if not self._sync_service.is_online():
            return None
        push_result = self._sync_service.push_sync()
        try:
            self._sync_service.pull_sync()
        except SessionExpiredError:
            raise
        except Exception:
            logger.exception("Background sync pull failed")
        return push_result

    def _sync_done(self, push_result):
        """What a finished cycle changes on screen. Runs on the GUI thread."""
        if not push_result:
            return
        if push_result.get("pushed"):
            # Offline sales just got official bill numbers and moved stock.
            EventBus.emit(SALE_CREATED)
        if push_result.get("failed"):
            logger.warning("Background sync push had failures: %s", push_result)
        held = push_result.get("held", 0)
        if held:
            self.statusBar().showMessage(
                (
                    "1 bill saved by another user is waiting for them to sign in."
                    if held == 1
                    else f"{held} bills saved by other users are waiting for them to sign in."
                ),
                15000,
            )

    def _run_sync_cycle(self):
        """
        Push any queued offline changes, then pull incremental updates, and wait for it.

        The timer uses _sync_async, which does the same without freezing the window. Silently
        skips when the backend is unreachable, and never raises: a background sync failure
        shouldn't interrupt the user.
        """
        try:
            self._sync_done(self._sync_work())
        except SessionExpiredError:
            return  # the expiry hook has signed the user out; the outbox is kept
        except Exception:
            logger.exception("Background sync cycle failed")

    def _sync_async(self):
        """A sync cycle on a background thread (runs on a timer, and once after startup)."""
        if self._sync_running:
            return  # the last cycle is still going: never two on one connection

        def done(push_result):
            self._sync_running = False
            self._sync_done(push_result)

        def failed(exc):
            self._sync_running = False
            if not isinstance(exc, SessionExpiredError):  # expiry: the hook has signed the user out
                logger.error("Background sync cycle failed", exc_info=exc)

        self._sync_running = True
        run_async(self._sync_work, done, failed)

    @classmethod
    def _can_see(cls, label: str) -> bool:
        if Session.can_any(*cls.NAV_ACTIONS[label]):
            return True
        if label == "Wages":  # people who are not on the sales desk see their own pay
            return Session.can("attendance:record:read_own") and not Session.can("attendance:record:read_all")
        return False

    def _get_allowed_nav_items(self):
        """The menu entries this user may use, from what the server says they can do."""
        return [i for i in self.NAV_ITEMS if self._can_see(i[1])]

    # ------------------------------------------------------------------
    # Nav button factory
    # ------------------------------------------------------------------
    def _section_heading(self, text: str) -> QPushButton:
        """A section title that folds its entries away when clicked."""
        heading = IconButton(text)
        heading.setProperty("section", text)
        heading.setCursor(Qt.CursorShape.PointingHandCursor)
        heading.setStyleSheet(
            f"QPushButton {{ color: {Colors.RAIL_HEADING}; font-size: {Fonts.CAPTION}px; font-weight: 700;"
            f" letter-spacing: 1px; padding: {Spacing.MD}px 12px {Spacing.XS}px 12px; background: transparent; border: none;"
            " text-align: left; }"
            f"QPushButton:hover {{ color: {Colors.RAIL_ACTIVE_TEXT}; }}"
        )
        heading.clicked.connect(lambda _=False, name=text: self._toggle_group(name))
        self._set_heading_text(heading, text)
        return heading

    def _set_heading_text(self, heading: QPushButton, name: str) -> None:
        heading.setText(name.upper())
        chevron = "chevron-right" if name in self._collapsed else "chevron-down"  # right opens, down folds
        heading.setIcon(icons.icon(chevron, Colors.RAIL_HEADING, 12))
        heading.setIconSize(QSize(12, 12))

    def _toggle_group(self, name: str) -> None:
        if name in self._collapsed:
            self._open_only(name)
            return
        self._collapsed.add(name)
        self._apply_groups()

    def _open_only(self, name: str) -> None:
        """Open one group and fold the rest, so the menu stays short."""
        self._collapsed = set(self._groups) - {name}
        self._apply_groups()

    def _apply_groups(self) -> None:
        """Show each group's entries unless it is folded (a narrow, icons-only sidebar shows all)."""
        for heading in self._headings:
            name = heading.property("section")
            self._set_heading_text(heading, name)
            for btn in self._groups.get(name, []):
                btn.setVisible(self._compact or name not in self._collapsed)

    def _create_nav_button(self, icon: str, label: str, index: int) -> QPushButton:
        btn = IconButton(f"  {label}")
        btn.setProperty("icon_text", icon)
        btn.setProperty("label_text", label)
        btn.setIconSize(QSize(18, 18))
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        btn.setFixedHeight(36)
        self._style_nav(btn, active=False)
        btn.clicked.connect(lambda _, idx=index: self._switch_page(idx))
        return btn

    def _style_nav(self, btn: QPushButton, active: bool) -> None:
        """The button's look and its line icon, in the colour the state needs."""
        btn.setStyleSheet(self._nav_button_css(active))
        colour = Colors.RAIL_ACCENT if active else Colors.RAIL_TEXT
        btn.setIcon(icons.icon(icons.for_label(btn.property("label_text")), colour))
        if active:
            self._pill.follow(btn)

    def _nav_button_css(self, active: bool) -> str:
        """Entries are clear so the sliding pill shows behind the open one; the rest tint on hover."""
        align = "center" if self._compact else "left"
        colour, weight = (Colors.RAIL_ACTIVE_TEXT, 700) if active else (Colors.RAIL_TEXT, 500)
        hover = "" if active else (
            f"QPushButton:hover {{ background-color: {Colors.RAIL_HOVER}; color: {Colors.RAIL_ACTIVE_TEXT}; }}"
        )
        return (
            f"QPushButton {{ background-color: transparent; color: {colour}; border: none; border-radius: 10px;"
            f" padding: 0 12px; font-size: {Fonts.BODY}px; font-weight: {weight}; text-align: {align}; }}" + hover
        )

    def _footer_button_css(self) -> str:
        align = "center" if self._compact else "left"
        return f"""
            QPushButton {{
                background-color: transparent;
                color: {Colors.RAIL_TEXT};
                border: none;
                border-radius: 10px;
                margin: 2px {Spacing.SM}px;
                padding: 7px 12px;
                font-size: {Fonts.BODY_SM}px;
                text-align: {align};
            }}
            QPushButton:hover {{
                color: {Colors.RAIL_ACTIVE_TEXT};
                background-color: {Colors.RAIL_HOVER};
            }}
        """

    def _role_text(self) -> str:
        role = Session.get_role()
        return str(getattr(role, "value", role) or "staff").title()

    def _decorate_empty_states(self):
        """Lay an empty state (carving pair, title, hint) over each list screen's table."""
        by_index = {index: label for _, label, index in self.NAV_ITEMS}
        for index in range(self.content_stack.count()):
            spec = EMPTY_STATES.get(by_index.get(index, ""))
            if spec is None:
                continue
            view = self.content_stack.widget(index)
            table = getattr(view, "table", None)
            if not isinstance(table, QTableWidget):
                tables = view.findChildren(QTableWidget)
                table = tables[0] if tables else None
            if table is not None:
                attach_empty_state(table, *spec)
            # Any other list on the screen (a second tab, a history under the main list) says
            # so too, in words only, instead of showing a blank box.
            for other in view.findChildren(QTableWidget):
                if other is not table and other.parent() is not None and not other.property("no_empty_state"):
                    attach_empty_state(other, "Nothing here yet", "", show_carvings=False)

    # ------------------------------------------------------------------
    # Page switching with active state + auto-refresh
    # ------------------------------------------------------------------
    actions_ = None  # keyboard and mouse: ui/actions.WindowActions

    def _on_workspace_tab(self, tab_index: int):
        if tab_index < 0:
            return
        page_index = self.workspace_tabs.tabData(tab_index)
        if isinstance(page_index, int) and page_index != self.content_stack.currentIndex():
            self._switch_page(page_index)

    def _sync_workspace_tabs(self, index: int):
        ws = self._page_workspace.get(index)
        self.workspace_tabs.blockSignals(True)
        try:
            if not ws or len(ws[1]) <= 1:
                self._active_workspace = ws[0] if ws else ""
                while self.workspace_tabs.count():
                    self.workspace_tabs.removeTab(0)
                self.workspace_tabs.setVisible(False)
                return
            ws_name, subs = ws
            if ws_name != self._active_workspace:
                self._active_workspace = ws_name
                while self.workspace_tabs.count():
                    self.workspace_tabs.removeTab(0)
                for label, sub_idx in subs:
                    ti = self.workspace_tabs.addTab(label)
                    self.workspace_tabs.setTabData(ti, sub_idx)
            for ti in range(self.workspace_tabs.count()):
                if self.workspace_tabs.tabData(ti) == index:
                    self.workspace_tabs.setCurrentIndex(ti)
                    break
            self.workspace_tabs.setVisible(not self.counter_mode and self.workspace_tabs.count() > 1)
        finally:
            self.workspace_tabs.blockSignals(False)

    def _switch_page(self, index: int, refresh: bool = True):
        if self.actions_ is not None:
            self.actions_.visited(self.content_stack.currentIndex(), index)
        self.content_stack.setCurrentIndex(index)
        label = next((name for icon, name, i in self.NAV_ITEMS if i == index), "")
        self.navbar.set_title(label)
        if label and label != self._reported_page:  # the owner's activity log
            self._reported_page = label
            activity_service.report("screen", label)

        # Update active state on workspace buttons and sub-tabs
        active_btn = self._nav_mapping.get(index)
        for btn in self._nav_buttons:
            self._style_nav(btn, active=(btn is active_btn))
        self._sync_workspace_tabs(index)
        if active_btn is not None:
            self.nav_scroll.ensureWidgetVisible(active_btn, 0, Spacing.XL)

        if refresh:
            self._refresh_current()

    def _toggle_sidebar_manual(self):
        self._manual_compact = not self._compact
        self._set_compact(self._manual_compact)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self._manual_compact is not None:
            return
        compact = self.width() < COMPACT_BELOW
        if compact != self._compact:
            self._set_compact(compact)

    def _set_compact(self, on: bool):
        """A narrow window gives the sidebar's room to the page: icons only, labels as tooltips."""
        self._compact = on
        self.collapse_btn.setText("▶" if on else "◀")
        if on:  # icon-only first, then the rail narrows around it
            self._apply_compact_labels(True)
        self.sidebar.set_collapsed(on)  # glides; for a rail that is widening, the labels return when it settles

    def _apply_compact_labels(self, on: bool):
        """What the rail shows at each width: icons only (the names are tooltips) or icons and names."""
        if on != self._compact:  # a later change of mind: ignore the earlier glide finishing
            return
        m = Spacing.SM + 4 if on else Spacing.MD
        self._brand_layout.setContentsMargins(m, Spacing.MD, m, Spacing.MD)
        for w in self._brand_words + self._headings:
            w.setVisible(not on)
        for w in self._dividers:
            w.setVisible(on)
        self._apply_groups()
        active_btn = self._nav_mapping.get(self.content_stack.currentIndex())
        for btn in self._nav_buttons:
            icon, label = btn.property("icon_text"), btn.property("label_text")
            btn.setText("" if on else f"  {label}")
            btn.setToolTip(label if on else "")
            self._style_nav(btn, active=(btn is active_btn))
        for btn, icon, words in self._footer:
            btn.setText(icon if on else f"{icon}  {words}")
            btn.setToolTip(words if on else "")
            btn.setStyleSheet(self._footer_button_css())

    def _install_shortcuts(self):
        """F5 refreshes this screen, Ctrl+F jumps to its search box, Ctrl+1..9 open the first nine
        sidebar entries (the ones this role can see, in the order shown)."""
        keys = {"F11": self.toggle_counter_mode, "F5": self._refresh_current, "Ctrl+F": self._focus_search, "Ctrl+K": self._open_goto, "Ctrl+,": self._open_settings, "Ctrl+J": self._open_assistant}
        for n in range(1, 10):
            keys[f"Ctrl+{n}"] = lambda n=n: self._go_to_nth(n)
        self.actions_ = WindowActions(self)
        self._shortcuts = []
        for key, slot in keys.items():
            sc = QShortcut(QKeySequence(key), self)
            sc.activated.connect(slot)
            self._shortcuts.append(sc)

    counter_mode = False

    def toggle_counter_mode(self) -> None:
        """Full screen with the side panel out of the way, for a till all day: the bill, the till and
        the keyboard shortcuts stay. F11 or Esc leaves it."""
        self.counter_mode = not self.counter_mode
        self.sidebar.setVisible(not self.counter_mode)
        self.workspace_tabs.setVisible(not self.counter_mode and self.workspace_tabs.count() > 1)
        if self.counter_mode:
            self._was_maximised = self.isMaximized()
            self.showFullScreen()
            new_bill = next((i for _, label, i in self.NAV_ITEMS if label == "New Bill"), None)
            if new_bill is not None and self._can_see("New Bill"):
                self._switch_page(new_bill)
        else:
            self.showMaximized() if getattr(self, "_was_maximised", True) else self.showNormal()

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape and self.counter_mode:
            self.toggle_counter_mode()
            return
        super().keyPressEvent(event)

    def _open_settings(self):
        """Ctrl+, or the account menu: this computer's settings."""
        from ui.settings_dialog import SettingsDialog

        dialog = SettingsDialog(self, notifier=self.notifier, updater=self.updater)
        if dialog.exec():
            self.sales_view.apply_settings()  # a new default for Paid by applies to the bill on screen too

    def _open_goto(self):
        """Ctrl+K: type a screen's name and press Enter."""
        entries = [(label, index) for _, label, index in self._get_allowed_nav_items()]
        dialog = GoToDialog(entries, self)
        if dialog.exec() and dialog.chosen is not None:
            self._switch_page(dialog.chosen)

    def _go_to_nth(self, n: int):
        if n <= len(self._nav_buttons):
            self._nav_buttons[n - 1].click()

    def _focus_search(self):
        from PyQt6.QtWidgets import QLineEdit

        for box in self.content_stack.currentWidget().findChildren(QLineEdit):
            if box.isVisibleTo(self) and box.isEnabled() and not box.isReadOnly():
                box.setFocus()
                box.selectAll()
                return

    def _refresh_current(self):
        # Auto-refresh data for the visible screen
        widget = self.content_stack.currentWidget()
        if hasattr(widget, "refresh_async"):
            widget.refresh_async()  # fetches in the background; the old rows stay until the new ones arrive
        elif hasattr(widget, "refresh_data"):
            try:
                widget.refresh_data()
            except requests.RequestException:
                # Server unreachable: keep the window usable (New Bill can
                # still save sales offline) instead of crashing.
                logger.warning(
                    "Could not refresh %s: backend unreachable", type(widget).__name__
                )
                self.statusBar().showMessage(
                    "No connection to the server. This screen shows older data.", 8000
                )

    # ------------------------------------------------------------------
    # The quick tour after an update (services/tours.py)
    # ------------------------------------------------------------------
    _tour = None
    _reported_page = None
    _notices = NoticeService()
    _tour_marked = None

    def welcome(self) -> None:
        """Called once the window is on screen after sign-in: the staff notice first if it has
        not been accepted, then what is new, if anything."""
        self._save_for_offline()
        QTimer.singleShot(800, lambda: run_async(self._notices.pending, self._after_notice, lambda _e: self.show_tour()))

    def _save_for_offline(self):
        """Fetch stock and buyers once, so they can be looked up if the connection drops
        before anyone has opened those screens."""
        from services.customer_service import CustomerService
        from services.inventory_service import InventoryService

        for allowed, fetch in (("items:item:read", InventoryService().get_items), ("sales:customer:read", CustomerService().get_all)):
            if Session.can(allowed):
                run_async(fetch, on_error=lambda _e: None)

    def _after_notice(self, notice: dict | None):
        if notice is None:
            self.show_tour()
        elif NoticeDialog(self, notice).exec() != QDialog.DialogCode.Accepted:
            self._handle_logout()
        else:
            run_async(lambda: self._notices.accept(notice["version"]), lambda _r: self.show_tour(), lambda _e: self.show_tour())

    def show_tour(self, replay: bool = False):
        if self._tour is not None and self._tour.isVisible():
            if not replay:
                return self._tour
            self._tour.reject()  # What's new was asked for: it takes the place of what is open
        user = Session.get_user_id() or ""
        menu = {label for _, label, _ in self._get_allowed_nav_items()}
        steps = tours.latest(APP_VERSION, menu) if replay else tours.pending(tours.seen_by(user), APP_VERSION, menu)
        if not steps:
            return None
        self._tour = TourDialog(self, steps, self._tour_page, lambda: tours.mark_seen(user, APP_VERSION))
        self._tour.show()
        return self._tour

    def _guide_menu(self) -> QMenu:
        """How to use: choose everything, or one group of the menu."""
        menu = QMenu(self)
        menu.addAction("Everything").triggered.connect(lambda _=False: self.show_guide())
        menu.addSeparator()
        for group in guide.groups([label for _, label, _ in self._get_allowed_nav_items()], self.NAV_SECTIONS):
            menu.addAction(group).triggered.connect(lambda _=False, g=group: self.show_guide(g))
        return menu

    def show_guide(self, group: str | None = None):
        if self._tour is not None and self._tour.isVisible():
            self._tour.reject()
        steps = guide.steps([label for _, label, _ in self._get_allowed_nav_items()], self.NAV_SECTIONS, group)
        if not steps:
            return None
        # nothing to remember afterwards: What's new keeps its own record of what was seen
        self._tour = TourDialog(self, steps, self._tour_page, lambda: None, title="How to use")
        self._tour.show()
        return self._tour

    def _tour_page(self, label: str | None) -> None:
        """Open a menu entry and ring its button; None takes the ring off."""
        if self._tour_marked is not None:
            marked, self._tour_marked = self._tour_marked, None
            self._style_nav(marked, active=marked is self._nav_mapping.get(self.content_stack.currentIndex()))
        index = next((i for _, text, i in self.NAV_ITEMS if text == label), None)
        button = self._nav_mapping.get(index)
        if button is None:
            return
        group = self._page_group.get(index)
        if group in self._collapsed:
            self._toggle_group(group)
        self._switch_page(index)
        button.setStyleSheet(button.styleSheet() + f"QPushButton {{ border: 2px solid {Colors.SIDEBAR_ACCENT}; }}")
        self.nav_scroll.ensureWidgetVisible(button)
        self._tour_marked = button

    # ------------------------------------------------------------------
    # Public method for dashboard quick-action navigation
    # ------------------------------------------------------------------
    def navigate_to(self, page_name: str):
        mapping = {
            "new_bill": 1,
            "stock": 2,
            "buyers": 3,
            "machines": 19,
            "budgets": 20,
        }
        idx = mapping.get(page_name, 0)
        self._switch_page(idx)

    # ------------------------------------------------------------------
    # Logout
    # ------------------------------------------------------------------
    def _on_session_expired(self):
        """The server no longer accepts our login: say so once and go to sign-in.
        Bills saved offline stay in the outbox and are sent after the next sign-in."""
        if self._signing_out:
            return  # a 401 while handing over bills at sign-out: we are leaving anyway
        self._sync_timer.stop()
        self.notifier.stop()
        self.live.stop()
        Session.clear_token()
        self._close_open_dialogs()
        QMessageBox.information(
            self,
            "Signed out",
            "Your sign-in has expired, so you have been signed out.\n\n"
            "Sign in again to continue. Bills saved offline are kept on this "
            "computer and are sent after you sign in.",
        )
        from ui.login_window import LoginWindow

        self._login_window = LoginWindow()
        self._login_window.show()
        self.close()

    def _close_open_dialogs(self):
        """Nothing may stay on screen once the user is signed out or the program is closed: not a form
        left open, and not a window of its own (a viewer, a preview) that would keep showing the
        shop's data after the main window has gone."""
        for w in QApplication.topLevelWidgets():
            if w is self or w is getattr(self, "_login_window", None) or not w.isVisible():
                continue
            if isinstance(w, QDialog):
                w.reject()
            else:
                w.close()

    def closeEvent(self, event):
        """Closing the program closes everything it opened, so nothing keeps running or showing."""
        self._assistant_timer.stop()
        self.live.stop()
        self._close_open_dialogs()
        super().closeEvent(event)

    def _flush_outbox(self):
        """Best effort: hand queued bills to the server under this user's own login
        before it is cleared, so they do not wait for this user's next sign-in."""
        if self._sync_running:
            return  # a cycle on the background thread is already sending them
        try:
            if self._sync_service.is_online():
                self._sync_service.push_sync()
        except Exception:
            logger.exception("Could not send queued bills at sign-out")

    def _handle_logout(self):
        self._signing_out = True
        self._sync_timer.stop()
        self.notifier.stop()
        self.live.stop()
        self._flush_outbox()
        activity_service.report("sign_out", wait=True)  # while the sign-in still works

        from services.auth_service import AuthService

        AuthService().logout()
        from services.inventory_service import InventoryService

        InventoryService.clear_cache()  # the next person to sign in must not start from this one's stock list
        from services.customer_service import CustomerService

        CustomerService.clear_cache()
        self._close_open_dialogs()
        from ui.login_window import LoginWindow

        self._login_window = LoginWindow()
        self._login_window.show()
        self.close()
