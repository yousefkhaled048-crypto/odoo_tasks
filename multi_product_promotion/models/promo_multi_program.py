from odoo import api, fields, models


class PromoMultiProgram(models.Model):
    _name = 'promo.multi.program'
    _description = 'Multi Product Promotion'
    _order = 'sequence, id'

    name = fields.Char(required=True)
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
    program_type = fields.Selection(
        [('buy_x_get_y', 'Buy X Get Y Free'), ('discount', 'Discount')],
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

    @api.depends('rule_ids', 'discount_rule_ids', 'program_type')
    def _compute_rule_count(self):
        for program in self:
            program.rule_count = (
                len(program.discount_rule_ids)
                if program.program_type == 'discount'
                else len(program.rule_ids)
            )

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