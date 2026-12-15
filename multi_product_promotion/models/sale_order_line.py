from odoo import fields, models


class SaleOrderLine(models.Model):
    _inherit = 'sale.order.line'

    is_promo_free_line = fields.Boolean(
        string="Promotion Free Line", copy=False, readonly=True,
    )
    promo_rule_id = fields.Many2one(
        'promo.multi.rule', string="Promotion Rule",
        copy=False, readonly=True, ondelete='set null',
    )
    is_promo_discount_line = fields.Boolean(
        string="Promotion Discount Line", copy=False, readonly=True,
    )
    promo_discount_rule_id = fields.Many2one(
        'promo.multi.discount.rule', string="Promotion Discount Rule",
        copy=False, readonly=True, ondelete='set null',
    )
    is_promo_points_line = fields.Boolean(
        string="Loyalty Points Redemption Line", copy=False, readonly=True,
    )

    def _compute_discount(self):
        free_lines = self.filtered('is_promo_free_line')
        return super(SaleOrderLine, self - free_lines)._compute_discount()