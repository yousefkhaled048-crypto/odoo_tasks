from odoo import api, fields, models, _
from odoo.exceptions import ValidationError


class PromoMultiRule(models.Model):
    _name = 'promo.multi.rule'
    _description = 'Multi Product Promotion Rule'
    _order = 'program_id, sequence, id'

    program_id = fields.Many2one(
        'promo.multi.program', required=True, ondelete='cascade', index=True,
    )
    company_id = fields.Many2one(related='program_id.company_id', store=True)
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
    product_id = fields.Many2one(
        'product.product', string="Product", required=True,
        domain=[('sale_ok', '=', True)],
    )
    buy_qty = fields.Float(string="Buy Quantity", required=True, default=1.0)
    free_qty = fields.Float(string="Free Quantity", required=True, default=1.0)

    @api.constrains('buy_qty', 'free_qty')
    def _check_quantities(self):
        for rule in self:
            if rule.buy_qty <= 0 or rule.free_qty <= 0:
                raise ValidationError(
                    _("Buy Quantity and Free Quantity must be greater than zero.")
                )

    @api.constrains('product_id', 'program_id', 'active')
    def _check_unique_product(self):
        for rule in self.filtered('active'):
            duplicate = self.search_count([
                ('id', '!=', rule.id),
                ('program_id', '=', rule.program_id.id),
                ('product_id', '=', rule.product_id.id),
                ('active', '=', True),
            ])
            if duplicate:
                raise ValidationError(_(
                    "Product %(product)s already has an active rule in this promotion.",
                    product=rule.product_id.display_name,
                ))