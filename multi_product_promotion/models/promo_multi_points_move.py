from odoo import api, fields, models


class PromoMultiPointsMove(models.Model):
    _name = 'promo.multi.points.move'
    _description = 'Loyalty Points Move'
    _order = 'id desc'

    partner_id = fields.Many2one('res.partner', string="Customer", required=True, index=True)
    program_id = fields.Many2one(
        'promo.multi.program', string="Program", required=True, index=True,
        ondelete='restrict', domain=[('program_type', '=', 'loyalty')],
    )
    order_id = fields.Many2one('sale.order', string="Sales Order", ondelete='set null', index=True)
    move_type = fields.Selection(
        [
            ('earn', 'Earned'),
            ('redeem', 'Redeemed'),
            ('reversal', 'Reversal'),
            ('adjust', 'Manual Adjustment'),
        ],
        required=True, default='adjust',
    )
    points = fields.Float(required=True, help="Positive adds points, negative removes them.")
    date = fields.Datetime(default=fields.Datetime.now, required=True)
    note = fields.Char()
    company_id = fields.Many2one(related='program_id.company_id', store=True)

    @api.model_create_multi
    def create(self, vals_list):
        # Points belong to the commercial entity, so contacts share one balance.
        for vals in vals_list:
            if vals.get('partner_id'):
                partner = self.env['res.partner'].browse(vals['partner_id'])
                vals['partner_id'] = partner.commercial_partner_id.id
        return super().create(vals_list)