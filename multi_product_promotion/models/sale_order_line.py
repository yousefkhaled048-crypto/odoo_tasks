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

    def _compute_discount(self):
        # Keep the 100% discount of the free lines: the standard compute
        # would reset it to the pricelist discount whenever the qty changes.
        free_lines = self.filtered('is_promo_free_line')
        return super(SaleOrderLine, self - free_lines)._compute_discount()