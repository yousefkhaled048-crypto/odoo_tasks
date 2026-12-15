from odoo import _, api, fields, models
from odoo.exceptions import ValidationError


class PromoMultiProgram(models.Model):
    _name = 'promo.multi.program'
    _description = 'Multi Product Promotion'
    _order = 'sequence, id'

    name = fields.Char(required=True)
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
    program_type = fields.Selection(
        [
            ('buy_x_get_y', 'Buy X Get Y Free'),
            ('discount', 'Discount'),
            ('loyalty', 'Loyalty Points'),
        ],
        string="Type", required=True, default='buy_x_get_y',
    )
    company_id = fields.Many2one(
        'res.company', required=True, default=lambda self: self.env.company,
    )
    date_from = fields.Date(string="Valid From")
    date_to = fields.Date(string="Valid Until")
    rule_ids = fields.One2many(
        'promo.multi.rule', 'program_id', string="Product Rules", copy=True,
    )
    discount_rule_ids = fields.One2many(
        'promo.multi.discount.rule', 'program_id', string="Discount Rules", copy=True,
    )
    rule_count = fields.Integer(compute='_compute_rule_count')

    # ---- General conditions (shared by every type) ----------------------
    partner_ids = fields.Many2many(
        'res.partner', 'promo_multi_program_partner_rel', 'program_id', 'partner_id',
        string="Customers",
    )
    partner_category_ids = fields.Many2many(
        'res.partner.category', 'promo_multi_program_partner_categ_rel',
        'program_id', 'category_id', string="Customer Tags",
    )
    pricelist_ids = fields.Many2many(
        'product.pricelist', 'promo_multi_program_pricelist_rel',
        'program_id', 'pricelist_id', string="Pricelists",
    )
    product_category_ids = fields.Many2many(
        'product.category', 'promo_multi_program_prod_categ_rel',
        'program_id', 'category_id', string="Product Categories",
    )
    min_order_amount = fields.Float(string="Minimum Order Amount")

    # ---- Loyalty points settings ------------------------------------------
    earn_amount_step = fields.Float(string="Spend Amount", default=100.0)
    earn_points = fields.Float(string="Points Earned", default=1.0)
    point_value = fields.Float(string="Value of One Point", default=1.0)

    @api.depends('rule_ids', 'discount_rule_ids', 'program_type')
    def _compute_rule_count(self):
        for program in self:
            if program.program_type == 'discount':
                program.rule_count = len(program.discount_rule_ids)
            elif program.program_type == 'buy_x_get_y':
                program.rule_count = len(program.rule_ids)
            else:
                program.rule_count = 0

    @api.constrains('program_type', 'earn_amount_step', 'earn_points', 'point_value')
    def _check_loyalty_values(self):
        for program in self.filtered(lambda p: p.program_type == 'loyalty'):
            if (program.earn_amount_step <= 0 or program.earn_points <= 0
                    or program.point_value <= 0):
                raise ValidationError(_(
                    "Spend Amount, Points Earned and Value of One Point must be greater than zero."
                ))

    # ---- Checks ----------------------------------------------------------
    def _is_valid_on(self, date):
        """True if the program is active and `date` is inside its validity window."""
        self.ensure_one()
        if not self.active:
            return False
        if self.date_from and date < self.date_from:
            return False
        if self.date_to and date > self.date_to:
            return False
        return True

    def _is_product_allowed(self, product):
        """True if the product is in the allowed categories (children included)."""
        self.ensure_one()
        if not self.product_category_ids:
            return True
        path = product.categ_id.parent_path or ''
        return any(
            path.startswith(categ.parent_path or ' ')
            for categ in self.product_category_ids
        )

    def _is_applicable_to_order(self, order):
        """Customer / pricelist / minimum amount conditions for this order."""
        self.ensure_one()
        if self.partner_ids or self.partner_category_ids:
            partners = order.partner_id | order.partner_id.commercial_partner_id
            matches = (
                bool(partners & self.partner_ids)
                or bool(partners.category_id & self.partner_category_ids)
            )
            if not matches:
                return False
        if self.pricelist_ids and order.pricelist_id not in self.pricelist_ids:
            return False
        if self.min_order_amount:
            lines = order._get_promo_paid_lines().filtered(
                lambda l: self._is_product_allowed(l.product_id)
            )
            if sum(lines.mapped('price_subtotal')) < self.min_order_amount:
                return False
        return True

    # ---- Points ----------------------------------------------------------
    def _get_points_balance(self, partner):
        """Points balance of the partner's commercial entity in this program."""
        self.ensure_one()
        moves = self.env['promo.multi.points.move'].sudo().search([
            ('partner_id', '=', partner.commercial_partner_id.id),
            ('program_id', '=', self.id),
        ])
        return sum(moves.mapped('points'))