"""
services/builtin_roles.py

What the 7 built-in roles may do, as backend actions. Used only when the server is
too old to answer GET /iam/me (or cannot be reached right after a restart), so the
app behaves as it did when roles were a fixed list. A copy of the built-in roles in
the backend's app/iam/defaults.py: when a module moves over there, add it here too.
"""

# fmt: off
_PAYMASTER = (
    "payroll:summary:read", "payroll:entry:write", "payroll:advance:write",
    "payroll:payment:create", "payroll:records:read_all",
)
_ATTENDANCE_DESK = ("attendance:record:write", "attendance:record:read_all")
_ATTENDANCE_BOSS = _ATTENDANCE_DESK + ("attendance:record:edit", "attendance:presence:mark")
_SALES_DESK = (
    "pos:till:open",
    "sales:sale:create", "sales:sale:read", "sales:order:create", "sales:order:read",
    "sales:order:payment_add", "sales:order:invoice", "sales:invoice:read",
    "sales:customer:read", "sales:customer:write", "purchases:purchase:read",
    "sales:payment:add", "sales:credit_note:read",
)
_SALES_BOSS = _SALES_DESK + (
    "pos:till:cash_move", "pos:till:manage",
    "sales:sale:edit", "sales:order:update", "sales:order:delete", "sales:customer:delete",
    "purchases:purchase:create", "purchases:purchase:confirm", "purchases:purchase:cancel",
    "sales:payment:void", "sales:sale:return",
)
_TIMBER_VIEW = ("timber:lot:read",)
_TIMBER_BOSS = _TIMBER_VIEW + (
    "timber:lot:receive", "timber:lot:move", "timber:lot:issue", "timber:master:write",
)
_STATUTORY_BOSS = ("statutory:payroll:read", "statutory:structure:write")
_SAFETY_BOSS = ("safety:incident:read", "safety:incident:write")
_LABOUR_BOSS = ("labour:casual:read", "labour:casual:mark", "labour:casual:write", "labour:casual:pay")
_FLOOR_VIEW = ("items:item:read", "attendance:record:read_own")
_PRODUCTION_BOSS = (
    "production:job:create", "production:job:read", "production:job:assign", "production:job:run",
    "production:job:cancel",
    "bom:entry:read", "items:item:read", "attendance:record:read_own", "items:cost:read",
    "items:item:write", "items:stock:adjust", "inventory:raw_material:read",
    "inventory:raw_material:write", "inventory:raw_material:adjust",
    "inventory:stock_location:view", "inventory:stock_location:transfer",
    "inventory:master:read", "inventory:master:write", "machines:machine:read",
    "machines:machine:write", "machines:tool:view", "machines:tool:manage",
)
_ACHARI = (
    "production:job:read", "bom:entry:read", "bom:entry:write", "lab:part:read",
    "items:item:read", "attendance:record:read_own", "machines:tool:view",
)
_LAB_BOSS = (
    "lab:part:read", "lab:part:edit", "scans:job:work", "scans:job:process",
    "expenses:expense:write", "assets:file:read", "assets:file:read_all", "assets:file:write",
)
_ARTISAN = ("lab:part:read", "restoration:project:access", "scans:job:work", "assets:file:read")
_DOCS_DESK = ("letters:quotation:issue", "letters:order_confirmation:issue")
_DOCS_BOSS = _DOCS_DESK + (
    "letters:terms:write", "letters:purchase_receipt:issue", "letters:purchase_order:issue", "letters:payslip:issue", "budgets:budget:read", "reports:report:read",
    "reports:dashboard:read",
)
_TASKS = ("tasks:task:work",)  # everyone but the accountant
_PEOPLE_DESK = ("people:user:read",)
_PEOPLE_BOSS = _PEOPLE_DESK + (
    "people:user:read_pay", "people:user:id_card", "people:signature:write", "comments:comment:review", "site:content:manage", "site:stats:read", "site:journal:write",
)

# an outside accountant or CA: looks at everything about money, changes none of it
_ACCOUNTANT_VIEW = (
    "finance:ledger:read", "finance:balance_sheet:read", "reports:report:read", "reports:dashboard:read",
    "budgets:budget:read", "sales:sale:read", "sales:order:read", "sales:invoice:read", "sales:credit_note:read",
    "sales:customer:read", "sales:estimate:read", "purchases:purchase:read", "inventory:master:read",
    "items:item:read", "items:cost:read", "expenses:expense:read", "payroll:summary:read",
    "payroll:records:read_all", "statutory:payroll:read", "demolition:building:read", "labour:casual:read",
)

BUILTIN_ACTIONS: dict[str, tuple[str, ...]] = {
    "owner": ("*",),
    "manager": (
        ("finance:ledger:read", "sales:estimate:read", "sales:estimate:write", "iam:role:read", "iam:role:write", "iam:user_role:assign")
        + _PAYMASTER + _ATTENDANCE_BOSS + _SALES_BOSS + _PRODUCTION_BOSS
        + _LAB_BOSS + _DOCS_BOSS + _PEOPLE_BOSS + _TIMBER_BOSS + _STATUTORY_BOSS + _LABOUR_BOSS + _SAFETY_BOSS + ("leave:request:create", "leave:request:approve", "leave:request:read_all") + _TASKS
    ),
    "accountant": _ACCOUNTANT_VIEW,
    "sales": (
        _ATTENDANCE_DESK + _SALES_DESK + _FLOOR_VIEW
        + ("inventory:stock_location:view",) + _DOCS_DESK + _PEOPLE_DESK + _TASKS
    ),
    "achari": _ACHARI + _TIMBER_VIEW + _TASKS,
    "worker": _FLOOR_VIEW + ("lab:part:read",) + _TASKS,
    "artisan": _FLOOR_VIEW + _ARTISAN + _TASKS,
}
# fmt: on
