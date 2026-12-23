from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError

class EquipmentTimesheet(models.Model):
    """Monthly timesheet header for one equipment line on a sale order."""

    _name = "equipment.timesheet"
    _description = "Equipment Monthly Timesheet"
    _rec_name = "equipment_id"
    _order = "month_date desc, id desc"

    order_id = fields.Many2one(
        comodel_name="sale.order",
        string="Sale Order",
        required=True,
        ondelete="cascade",
        index=True,
    )
    order_line_id = fields.Many2one(
        comodel_name="sale.order.line",
        string="Order Line",
        required=True,
        ondelete="cascade",
        index=True,
    )
    equipment_id = fields.Many2one(
        comodel_name="product.product",
        string="Equipment",
        required=True,
    )
    month_date = fields.Date(
        string="Month",
        required=True,
        default=lambda self: fields.Date.context_today(self).replace(day=1),
    )
    line_ids = fields.One2many(
        comodel_name="equipment.timesheet.line",
        inverse_name="timesheet_id",
        string="Daily Entries",
    )
    total_hours = fields.Float(
        string="Total Hours",
        compute="_compute_total_hours",
        store=True,
    )

    invoice_line_id = fields.Many2one(
        comodel_name="account.move.line",
        string="Invoice Line",
        ondelete="set null",
        readonly=True,
        copy=False,
    )
    state = fields.Selection(
        [("draft", "Draft"), ("approved", "Approved")],
        string="Status",
        default="draft",
        required=True,
        copy=False,
    )

    @api.depends("line_ids.total_hours")
    def _compute_total_hours(self):
        for sheet in self:
            sheet.total_hours = sum(sheet.line_ids.mapped("total_hours"))

    def write(self, vals):
        if "state" in vals and not (
                self.env.su or self.env.user.has_group("sales_team.group_sale_manager")
        ):
            raise UserError("Only a Sales Administrator can approve or reset timesheets.")
        return super().write(vals)

    def action_approve(self):
        if any(not sheet.line_ids for sheet in self):
            raise UserError("You cannot approve an empty timesheet.")
        self.write({"state": "approved"})

    def action_reset_to_draft(self):
        invoiced = self.line_ids.sudo().filtered(
            lambda l: l.invoice_line_id and l.invoice_line_id.parent_state != "cancel"
        )
        if invoiced:
            raise UserError("This timesheet is already invoiced. Cancel the invoice first.")
        self.write({"state": "draft"})

    @api.ondelete(at_uninstall=False)
    def _unlink_only_draft(self):
        if any(sheet.state == "approved" for sheet in self):
            raise UserError("You cannot delete an approved timesheet.")


class EquipmentTimesheetLine(models.Model):
    """Daily rental equipment timesheet row (two shifts + OT + operators/foreman)."""

    _name = "equipment.timesheet.line"
    _description = "Equipment Timesheet Line"
    _order = "date asc, id asc"

    timesheet_id = fields.Many2one(
        comodel_name="equipment.timesheet",
        string="Timesheet",
        required=True,
        ondelete="cascade",
        index=True,
    )
    order_id = fields.Many2one(
        comodel_name="sale.order",
        related="timesheet_id.order_id",
        store=True,
        readonly=True,
    )
    order_line_id = fields.Many2one(
        comodel_name="sale.order.line",
        related="timesheet_id.order_line_id",
        store=True,
        readonly=True,
    )
    equipment_id = fields.Many2one(
        comodel_name="product.product",
        related="timesheet_id.equipment_id",
        store=True,
        readonly=True,
    )
    invoice_line_id = fields.Many2one(
        comodel_name="account.move.line",
        string="Invoice Line",
        readonly=True,
        copy=False,
    )

    date = fields.Date(
        string="Date",
        required=True,
        default=fields.Date.context_today,
    )

    # Shift 1
    start_hour_1 = fields.Float(string="From 1", default=5.0)
    end_hour_1 = fields.Float(string="To 1", default=12.0)
    hours_1 = fields.Float(string="Hrs 1", compute="_compute_hours", store=True)

    # Shift 2
    start_hour_2 = fields.Float(string="From 2", default=15.0)
    end_hour_2 = fields.Float(string="To 2", default=18.0)
    hours_2 = fields.Float(string="Hrs 2", compute="_compute_hours", store=True)

    overtime_hours = fields.Float(string="O.T", default=0.0)
    total_hours = fields.Float(
        string="Total Hours",
        compute="_compute_hours",
        store=True,
    )
    operator_name = fields.Char(string="Operators")
    foreman_name = fields.Char(string="Foreman")
    notes = fields.Char(string="Remarks")

    @api.depends(
        "start_hour_1",
        "end_hour_1",
        "start_hour_2",
        "end_hour_2",
        "overtime_hours",
    )
    def _compute_hours(self):
        for line in self:
            diff_1 = (
                (line.end_hour_1 - line.start_hour_1)
                if (line.end_hour_1 or line.start_hour_1)
                else 0.0
            )
            if diff_1 < 0:
                diff_1 += 24.0
            line.hours_1 = max(diff_1, 0.0)

            diff_2 = (
                (line.end_hour_2 - line.start_hour_2)
                if (line.end_hour_2 or line.start_hour_2)
                else 0.0
            )
            if diff_2 < 0:
                diff_2 += 24.0
            line.hours_2 = max(diff_2, 0.0)

            line.total_hours = (
                line.hours_1 + line.hours_2 + (line.overtime_hours or 0.0)
            )

    @api.constrains("start_hour_1", "end_hour_1", "start_hour_2", "end_hour_2", "total_hours")
    def _check_times(self):
        for line in self:
            for h in (line.start_hour_1, line.end_hour_1, line.start_hour_2, line.end_hour_2):
                if not (0.0 <= h <= 24.0):
                    raise ValidationError("Shift times must be between 00:00 and 24:00.")
            if line.total_hours <= 0:
                raise ValidationError("Each timesheet line must have total hours greater than zero.")

    @api.constrains("date", "timesheet_id")
    def _check_date_in_month(self):
        for line in self:
            month = line.timesheet_id.month_date
            if line.date.replace(day=1) != month.replace(day=1):
                raise ValidationError(
                    f"The date {line.date} is outside the timesheet month "
                    f"({month.strftime('%B %Y')})."
                )

    def _check_not_approved(self):
        if any(line.timesheet_id.state == "approved" for line in self):
            raise UserError("Approved timesheets are locked. Reset to Draft first.")

    @api.model_create_multi
    def create(self, vals_list):
        lines = super().create(vals_list)
        lines._check_not_approved()
        return lines

    def write(self, vals):
        if set(vals) - {"invoice_line_id"}:
            self._check_not_approved()
        return super().write(vals)

    @api.ondelete(at_uninstall=False)
    def _unlink_if_not_approved(self):
        self._check_not_approved()

class EquipmentTimesheetMonthWizard(models.TransientModel):
    _name = "equipment.timesheet.month.wizard"
    _description = "Select Timesheet Month"

    order_line_id = fields.Many2one(
        comodel_name="sale.order.line",
        string="Order Line",
        required=True,
        readonly=True,
    )
    month_date = fields.Date(
        string="Month",
        required=True,
        default=fields.Date.context_today,
    )

    def action_open_timesheet(self):
        self.ensure_one()
        line = self.order_line_id
        month_start = self.month_date.replace(day=1)
        Timesheet = self.env["equipment.timesheet"]
        sheet = Timesheet.search(
            [("order_line_id", "=", line.id), ("month_date", "=", month_start)],
            limit=1,
        )
        if not sheet:
            sheet = Timesheet.create(
                {
                    "order_id": line.order_id.id,
                    "order_line_id": line.id,
                    "equipment_id": line.product_id.id,
                    "month_date": month_start,
                }
            )

        return {
            "name": f"{line.product_id.display_name} - {month_start.strftime('%B %Y')}",
            "type": "ir.actions.act_window",
            "res_model": "equipment.timesheet.line",
            "views": [(False, "list")],
            "target": "current",
            "domain": [("timesheet_id", "=", sheet.id)],
            "context": {
                "default_timesheet_id": sheet.id,
                "default_date": fields.Date.to_string(self.month_date),
            },
        }

class SupplierTimesheetPrintWizard(models.TransientModel):
    _name = "supplier.timesheet.print.wizard"
    _description = "Print Supplier Time Sheet"

    order_id = fields.Many2one("sale.order", required=True, readonly=True)
    month_date = fields.Date(
        string="Month", required=True, default=fields.Date.context_today
    )

    def action_print(self):
        self.ensure_one()
        month_start = self.month_date.replace(day=1)
        month_end = fields.Date.end_of(month_start, "month")
        if not self.env["equipment.timesheet.line"].search_count(
            [
                ("order_id", "=", self.order_id.id),
                ("order_line_id.purchase_order_id", "!=", False),
                ("date", ">=", month_start),
                ("date", "<=", month_end),
            ]
        ):
            raise UserError("No supplier timesheet hours in this month.")
        self.order_id.supplier_report_month = month_start
        action = self.env.ref(
            "equipment_timesheet.action_report_sale_supplier_timesheet"
        ).report_action(self.order_id)
        action["close_on_report_download"] = True
        return action