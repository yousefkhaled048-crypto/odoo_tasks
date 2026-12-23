{
    "name": "Sale Order Custom Fields & Equipment Timesheet",
    "version": "19.0.1.2.0",
    "category": "Sales",
    "summary": "Custom rental fields, PO tracking, stages, invoice guard, and list-based equipment timesheets",
    "depends": ["sale_management", "sale_stock", "project", "purchase", "stock"],
    "data": [
        "security/ir.model.access.csv",
        "views/sale_order_views.xml",
        "views/equipment_timesheet_views.xml",
        "report/supplier_timesheet_report.xml",
        "report/supplier_timesheet_report_template.xml",
    ],
    "installable": True,
    "application": False,
    "license": "LGPL-3",
}