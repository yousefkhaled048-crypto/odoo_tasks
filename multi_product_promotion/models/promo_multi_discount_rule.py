from odoo import _, api, fields, models
from odoo.exceptions import ValidationError


class PromoMultiDiscountRule(models.Model):
    _name = 'promo.multi.discount.rule'
    _description = 'Multi Product Promotion Discount Rule'
    _order = 'program_id, sequence, id'

    program_id = fields.Many2one(
        'promo.multi.program', required=True, ondelete='cascade', index=True,
    )
    company_id = fields.Many2one(related='program_id.company_id', store=True)
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
    scope = fields.Selection(
        [('product', 'Specific Product'), ('order', 'Whole Order')],
        required=True, default='product',
    )
    product_id = fields.Many2one(
        'product.product', string="Product", domain=[('sale_ok', '=', True)],
    )
    condition_type = fields.Selection(
        [('min_qty', 'Minimum Quantity'), ('min_amount', 'Minimum Amount')],
        required=True, default='min_qty',
    )
    condition_value = fields.Float(string="Minimum", required=True, default=1.0)
    discount_percent = fields.Float(string="Discount %", required=True, default=10.0)

    @api.onchange('scope')
    def _onchange_scope(self):
        if self.scope == 'order':
            self.product_id = False

    @api.constrains('scope', 'product_id', 'condition_value', 'discount_percent')
    def _check_rule(self):
        for rule in self:
            if rule.scope == 'product' and not rule.product_id:
                raise ValidationError(_("Choose a product for a 'Specific Product' rule."))
            if rule.condition_value <= 0:
                raise ValidationError(_("The minimum must be greater than zero."))
            if not 0 < rule.discount_percent <= 100:
                raise ValidationError(_("Discount % must be between 0 and 100."))