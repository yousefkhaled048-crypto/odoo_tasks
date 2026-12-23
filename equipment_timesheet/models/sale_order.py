from odoo import Command, api, fields, models
from odoo.exceptions import UserError


class SaleOrder(models.Model):
    _inherit = "sale.order"

    attention_to = fields.Char(string="Attention To")
    include_position_designation = fields.Boolean(
        string="Include Position / Designation"
    )
    contract_number = fields.Char(string="Contract Number")
    project_id = fields.Many2one(
        comodel_name="project.project",
        string="Project",
        tracking=True,
    )

    supplier_po_number = fields.Char(
        string="Supplier PO Number",
        compute="_compute_supplier_po_number",
        store=True,
        readonly=True,
    )

    rental_stage = fields.Selection(
        selection=[
            ("quotation", "Quotation"),
            ("rental_confirmed", "Rental Confirmed"),
            ("equipment_reservation", "Equipment Reservation"),
            ("delivery", "Delivery"),
            ("on_hire", "On Hire"),
            ("invoiced", "Order Invoice"),
            ("cancel", "Cancelled"),
        ],
        string="Rental Stage",
        default="quotation",
        tracking=True,
        copy=False,
    )

    timesheet_ids = fields.One2many(
        comodel_name="equipment.timesheet",
        inverse_name="order_id",
        string="Equipment Timesheets",
    )

    timesheet_progress = fields.Char(
        string="Number of Timesheets",
        compute="_compute_timesheet_progress",
    )
    has_all_timesheets = fields.Boolean(
        compute="_compute_timesheet_progress",
    )

    purchase_order_count = fields.Integer(
        string="Purchase Orders",
        compute="_compute_purchase_order_ids",
    )
    purchase_order_ids = fields.Many2many(
        comodel_name="purchase.order",
        compute="_compute_purchase_order_ids",
        string="Related Purchase Orders",
    )
    supplier_report_month = fields.Date(string="Supplier Report Month", copy=False)

    def _get_equipment_lines(self):
        return self.order_line.filtered(
            lambda l: l.product_id and not l.display_type
        )

    @api.depends(
        "order_line.product_id",
        "order_line.total_timesheet_hours",
        "timesheet_ids.total_hours",
    )
    def _compute_timesheet_progress(self):
        for order in self:
            equipment_lines = order._get_equipment_lines()
            total_count = len(equipment_lines)
            completed_count = len(
                equipment_lines.filtered(lambda l: l.total_timesheet_hours > 0)
            )
            order.timesheet_progress = f"{completed_count}/{total_count}"
            order.has_all_timesheets = total_count > 0 and completed_count == total_count

    @api.depends("order_line.purchase_order_id", "order_line.purchase_order_id.name")
    def _compute_supplier_po_number(self):
        for order in self:
            order.supplier_po_number = ", ".join(
                order.order_line.purchase_order_id.mapped("name")
            )

    @api.depends("order_line.purchase_order_id")
    def _compute_purchase_order_ids(self):
        for order in self:
            pos = order.order_line.purchase_order_id
            order.purchase_order_ids = pos
            order.purchase_order_count = len(pos)

    def action_view_purchase_orders(self):
        self.ensure_one()
        action = self.env["ir.actions.actions"]._for_xml_id(
            "purchase.purchase_form_action"
        )
        pos = self.purchase_order_ids
        action["domain"] = [("id", "in", pos.ids)]
        action["context"] = {"create": False}
        if len(pos) == 1:
            action["views"] = [(False, "form")]
            action["res_id"] = pos.id
        return action

    def _check_timesheets_before_invoice(self):
        for order in self:
            missing_lines = order._get_equipment_lines().filtered(
                lambda l: l.total_timesheet_hours <= 0
            )
            if missing_lines:
                names = ", ".join(missing_lines.mapped("product_id.display_name"))
                raise UserError(
                    f"Cannot create Order Invoice before uploading timesheets for all equipment. Missing: {names}"
                )

    def _create_invoices(self, grouped=False, final=False, date=None):
        moves = self.env["account.move"]
        for order in self:
            moves |= order._create_monthly_invoice(date)
        return moves

    def _create_monthly_invoice(self, date=None):
        self.ensure_one()
        if self.state != "sale":
            raise UserError("Confirm the order before creating an invoice.")
        self._check_timesheets_before_invoice()

        # الساعات اللي لسه متفوترتش أو فاتورتها اتلغت
        TimesheetLine = self.env["equipment.timesheet.line"].sudo()
        entries = TimesheetLine.search(
            [
                ("order_id", "=", self.id),
                ("timesheet_id.state", "=", "approved"),
                "|",
                ("invoice_line_id", "=", False),
                ("invoice_line_id.parent_state", "=", "cancel"),
            ],
            order="date",
        )
        if not entries:
            raise UserError("There are no approved, uninvoiced timesheet hours.")

        month_start = entries[0].date.replace(day=1)
        month_end = fields.Date.end_of(month_start, "month")
        if TimesheetLine.search_count(
            [
                ("order_id", "=", self.id),
                ("timesheet_id.state", "=", "draft"),
                ("date", "<=", month_end),
            ]
        ):
            raise UserError(
                f"Approve all timesheets up to {month_start.strftime('%B %Y')} first."
            )
        entries = entries.filtered(lambda e: e.date <= month_end)

        commands = []
        for line in self._get_equipment_lines():
            hours = sum(
                entries.filtered(lambda e: e.order_line_id == line).mapped("total_hours")
            )
            if not hours:
                continue
            vals = line._prepare_invoice_line(quantity=hours)
            vals["name"] = (
                f"{line.name} - {month_start.strftime('%B %Y')} ({hours:g} hrs)"
            )
            commands.append(Command.create(vals))

        if not commands:
            raise UserError("No equipment lines to invoice for this month.")

        invoice_vals = self._prepare_invoice()
        invoice_vals["invoice_line_ids"] = commands
        if date:
            invoice_vals["invoice_date"] = date
        move = self.env["account.move"].sudo().create(invoice_vals)

        for invoice_line in move.invoice_line_ids:
            entries.filtered(
                lambda e: e.order_line_id in invoice_line.sale_line_ids
            ).invoice_line_id = invoice_line

        self.rental_stage = "invoiced"
        return move

    # دوال أزرار الانتقال لكل مرحلة في الهيدر
    def _validate_rental_transition(self, target_stage, allowed_from):
        for order in self:
            if order.rental_stage == target_stage:
                continue
            if order.rental_stage not in allowed_from:
                raise UserError(
                    f"Cannot move order {order.name} from '{order.rental_stage}' to '{target_stage}'."
                )

    def action_set_quotation(self):
        self._validate_rental_transition("quotation", ("cancel",))
        for order in self:
            if order.state == "cancel":
                order.action_draft()
            order.rental_stage = "quotation"

    def action_confirm_rental(self):
        self._validate_rental_transition("rental_confirmed", ("quotation",))
        for order in self:
            if not order._get_equipment_lines():
                raise UserError("Add at least one equipment line before confirming rental.")
            if order.state in ("draft", "sent"):
                order.action_confirm()
            order.rental_stage = (
                "equipment_reservation" if order.picking_ids else "rental_confirmed"
            )

    def action_reserve_equipment(self):
        self._validate_rental_transition(
            "equipment_reservation", ("rental_confirmed",)
        )
        for order in self:
            if not order.picking_ids:
                raise UserError("No delivery picking found to reserve equipment.")
            order.rental_stage = "equipment_reservation"

    def action_mark_delivery(self):
        self._validate_rental_transition(
            "delivery", ("equipment_reservation", "rental_confirmed")
        )
        self.write({"rental_stage": "delivery"})

    def action_start_on_hire(self):
        self._validate_rental_transition("on_hire", ("delivery", "equipment_reservation"))
        for order in self:
            outgoing = order.picking_ids.filtered(
                lambda p: p.picking_type_code == "outgoing" and p.state != "cancel"
            )
            if any(p.state != "done" for p in outgoing):
                raise UserError(
                    "Validate the outgoing delivery before marking the order as On Hire."
                )
            order.rental_stage = "on_hire"

    def action_mark_invoiced(self):
        self._validate_rental_transition("invoiced", ("on_hire",))
        self._create_invoices()

    def action_cancel(self):
        for order in self:
            if order.invoice_ids.filtered(lambda m: m.state == "posted"):
                raise UserError("Cannot cancel an order that has posted invoices.")
        res = super().action_cancel()
        self.write({"rental_stage": "cancel"})
        return res

    # supplier timesheet
    def action_print_supplier_timesheet(self):
        self.ensure_one()
        if not self._get_supplier_purchase_orders():
            raise UserError("No equipment line is linked to a Purchase Order.")
        return {
            "name": "Print Supplier Time Sheet",
            "type": "ir.actions.act_window",
            "res_model": "supplier.timesheet.print.wizard",
            "views": [(False, "form")],
            "target": "new",
            "context": {"default_order_id": self.id},
        }

    def _get_supplier_purchase_orders(self):
        self.ensure_one()
        return self._get_equipment_lines().purchase_order_id

    def _get_supplier_timesheet_data(self, po):
        self.ensure_one()
        today = fields.Date.context_today(self)
        TimesheetLine = self.env["equipment.timesheet.line"]
        po_sale_lines = self._get_equipment_lines().filtered(
            lambda l: l.purchase_order_id == po
        )
        domain = [("order_line_id", "in", po_sale_lines.ids)]

        month_start = (self.supplier_report_month or today).replace(day=1)
        month_end = fields.Date.end_of(month_start, "month")
        entries = TimesheetLine.search(
            domain + [("date", ">=", month_start), ("date", "<=", month_end)]
        )

        supplier = po.partner_id
        lines_data = []
        grand_hours = 0.0
        grand_subtotal = 0.0
        grand_vat = 0.0

        for idx, line in enumerate(po_sale_lines, start=1):
            po_line = po.order_line.filtered(
                lambda pl: pl.product_id == line.product_id
            )[:1]
            rate = po_line.price_unit if po_line else line.price_unit

            day_hours = [0.0] * 31
            for entry in entries.filtered(lambda e: e.order_line_id == line):
                day_hours[entry.date.day - 1] += entry.total_hours
            hours = sum(day_hours)
            subtotal = hours * rate

            taxes = po_line.tax_ids or line.tax_ids
            if taxes:
                tax_res = taxes.compute_all(
                    rate,
                    currency=self.currency_id,
                    quantity=hours,
                    product=line.product_id,
                    partner=supplier,
                )
                vat = tax_res["total_included"] - tax_res["total_excluded"]
            else:
                vat = subtotal * 0.15

            grand_hours += hours
            grand_subtotal += subtotal
            grand_vat += vat

            lines_data.append(
                {
                    "s_no": idx,
                    "description": line.name or line.product_id.display_name,
                    "day_codes": [f"{h:g}" if h else "" for h in day_hours],
                    "hours": hours,
                    "rate": rate,
                    "subtotal": subtotal,
                }
            )

        vat_rate = (grand_vat / grand_subtotal * 100.0) if grand_subtotal else 15.0
        return {
            "supplier_name": supplier.display_name,
            "po_number": po.name,
            "billing_month": month_start.strftime("%B-%Y"),
            "prepare_date": today.strftime("%d-%b-%y"),
            "project_name": self.project_id.name or "",
            "timesheet_no": f"{self.name} / {po.name}",
            "lines": lines_data,
            "grand_hours": grand_hours,
            "grand_subtotal": grand_subtotal,
            "vat_rate": vat_rate,
            "grand_vat": grand_vat,
            "net_total": grand_subtotal + grand_vat,
        }

class SaleOrderLine(models.Model):
    _inherit = "sale.order.line"

    purchase_order_id = fields.Many2one(
        comodel_name="purchase.order",
        string="Purchase Order",
        copy=False,
        domain="[('order_line.product_id', '=', product_id), ('state', 'in', ['purchase', 'to approve'])]",
        help="Supplier Purchase Order for this equipment. Leave empty if it comes from your own stock.",
    )
    timesheet_ids = fields.One2many(
        comodel_name="equipment.timesheet",
        inverse_name="order_line_id",
        string="Timesheets",
    )
    total_timesheet_hours = fields.Float(
        string="Total Hours",
        compute="_compute_total_timesheet_hours",
        store=True,
        readonly=True,
    )

    @api.depends("timesheet_ids.total_hours")
    def _compute_total_timesheet_hours(self):
        for line in self:
            line.total_timesheet_hours = sum(line.timesheet_ids.mapped("total_hours"))

    @api.onchange("product_id")
    def _onchange_product_id_clear_purchase_order(self):
        for line in self:
            po = line.purchase_order_id
            if po and line.product_id not in po.order_line.product_id:
                line.purchase_order_id = False

    def action_open_timesheet_wizard(self):
        self.ensure_one()
        if not self.product_id:
            raise UserError("Please select an equipment/product on the order line first.")
        return {
            "name": "Select Timesheet Month",
            "type": "ir.actions.act_window",
            "res_model": "equipment.timesheet.month.wizard",
            "views": [(False, "form")],
            "target": "new",
            "context": {"default_order_line_id": self.id},
        }


class StockPicking(models.Model):
    _inherit = "stock.picking"

    def _action_done(self):
        res = super()._action_done()
        for picking in self:
            order = picking.sale_id
            if not order:
                continue
            if picking.picking_type_code == "outgoing" and order.rental_stage in (
                "quotation",
                "rental_confirmed",
                "equipment_reservation",
                "delivery",
            ):
                order.rental_stage = "on_hire"
        return res