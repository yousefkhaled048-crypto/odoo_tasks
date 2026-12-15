import math
from collections import defaultdict

from odoo import Command, _, api, fields, models
from odoo.exceptions import ValidationError
from odoo.tools import float_compare, float_is_zero


class SaleOrder(models.Model):
    _inherit = 'sale.order'

    promo_points_program_id = fields.Many2one(
        'promo.multi.program', string="Loyalty Program", copy=False,
        domain=[('program_type', '=', 'loyalty')],
    )
    promo_points_to_redeem = fields.Float(string="Points to Redeem", copy=False)
    promo_points_balance = fields.Float(
        string="Available Points", compute='_compute_promo_points_balance',
    )
    promo_points_posted = fields.Boolean(copy=False, readonly=True)

    # ------------------------------------------------------------------
    # Fields
    # ------------------------------------------------------------------
    @api.depends('partner_id', 'promo_points_program_id')
    def _compute_promo_points_balance(self):
        for order in self:
            program = order.promo_points_program_id
            order.promo_points_balance = (
                program._get_points_balance(order.partner_id)
                if program and order.partner_id else 0.0
            )

    @api.onchange('promo_points_program_id')
    def _onchange_promo_points_program_id(self):
        self.promo_points_to_redeem = 0.0

    @api.constrains('promo_points_to_redeem')
    def _check_promo_points_to_redeem(self):
        for order in self:
            if order.promo_points_to_redeem < 0:
                raise ValidationError(_("Points to Redeem cannot be negative."))

    # ------------------------------------------------------------------
    # Earning
    # ------------------------------------------------------------------
    def _get_promo_loyalty_programs(self):
        self.ensure_one()
        order_date = (self.date_order or fields.Datetime.now()).date()
        programs = self.env['promo.multi.program'].sudo().search([
            ('company_id', '=', self.company_id.id),
            ('program_type', '=', 'loyalty'),
        ])
        return programs.filtered(
            lambda p: p._is_valid_on(order_date) and p._is_applicable_to_order(self)
        )

    def _get_points_base_amount(self, program):
        """Untaxed amount paid for the allowed products, after every discount
        and after the points redeemed on this order."""
        self.ensure_one()
        paid = self._get_promo_paid_lines().filtered(
            lambda l: program._is_product_allowed(l.product_id)
        )
        negatives = self.order_line.filtered(
            lambda l: l.is_promo_discount_line or l.is_promo_points_line
        )
        return max(sum(paid.mapped('price_subtotal')) + sum(negatives.mapped('price_subtotal')), 0.0)

    def _get_points_to_earn(self, program):
        self.ensure_one()
        base = self._get_points_base_amount(program)
        steps = math.floor(base / program.earn_amount_step + 1e-9)
        return steps * program.earn_points

    # ------------------------------------------------------------------
    # Redemption (discount lines)
    # ------------------------------------------------------------------
    def _get_points_redemption_amounts(self, program, points):
        """Return {tax_ids_key: (taxes, amount)} splitting the redemption value
        across the tax groups of the order, proportionally to their net amount."""
        self.ensure_one()
        order_date = (self.date_order or fields.Datetime.now()).date()
        if (program.program_type != 'loyalty'
                or not program._is_valid_on(order_date)
                or not program._is_applicable_to_order(self)):
            raise ValidationError(_(
                "The loyalty program %(program)s cannot be used on this order.",
                program=program.display_name,
            ))
        balance = program._get_points_balance(self.partner_id)
        if float_compare(points, balance, precision_digits=4) > 0:
            raise ValidationError(_(
                "Not enough points: %(points)s requested, %(balance)s available.",
                points=f"{points:g}", balance=f"{balance:g}",
            ))

        currency = self.currency_id
        amount = currency.round(points * program.point_value)

        lines = self._get_promo_paid_lines().filtered(
            lambda l: program._is_product_allowed(l.product_id)
        ) | self.order_line.filtered('is_promo_discount_line')
        nets = defaultdict(float)
        taxes_by_key = {}
        for line in lines:
            taxes = line.tax_ids
            included = bool(taxes) and all(taxes.mapped('price_include'))
            key = tuple(sorted(taxes.ids))
            nets[key] += line.price_total if included else line.price_subtotal
            taxes_by_key[key] = taxes
        positive = {key: value for key, value in nets.items() if value > 0}
        total = sum(positive.values())
        if currency.compare_amounts(amount, total) > 0:
            raise ValidationError(_(
                "The points redeemed are worth more than the order amount. "
                "Reduce the points to redeem.",
            ))

        result = {}
        allocated = 0.0
        keys = list(positive)
        for index, key in enumerate(keys):
            if index == len(keys) - 1:
                share = currency.round(amount - allocated)
            else:
                share = currency.round(amount * positive[key] / total)
            allocated += share
            if share > 0:
                result[key] = (taxes_by_key[key], share)
        return result

    def _get_points_line_name(self, points):
        return _("Loyalty points redeemed: %(points)s pts", points=f"{points:g}")

    def _apply_points_redemption(self):
        discount_product = self.env.ref(
            'multi_product_promotion.product_promotion_discount', raise_if_not_found=False,
        )
        if not discount_product:
            return
        for order in self.filtered(lambda o: o.state in ('draft', 'sent')):
            program = order.promo_points_program_id
            points = order.promo_points_to_redeem
            wanted = {}
            if program and points > 0:
                wanted = order._get_points_redemption_amounts(program, points)
            name = order._get_points_line_name(points)

            commands = []
            seen = set()
            for line in order.order_line.filtered('is_promo_points_line'):
                key = tuple(sorted(line.tax_ids.ids))
                if key in wanted and key not in seen:
                    seen.add(key)
                    amount = wanted[key][1]
                    if float_compare(line.price_unit, -amount, precision_digits=4) or line.name != name:
                        commands.append(Command.update(line.id, {
                            'price_unit': -amount, 'name': name,
                        }))
                else:
                    commands.append(Command.delete(line.id))
            for key, (taxes, amount) in wanted.items():
                if key not in seen:
                    commands.append(Command.create({
                        'product_id': discount_product.id,
                        'product_uom_qty': 1.0,
                        'product_uom_id': discount_product.uom_id.id,
                        'price_unit': -amount,
                        'tax_ids': [Command.set(taxes.ids)],
                        'name': name,
                        'is_promo_points_line': True,
                        'sequence': max(order.order_line.mapped('sequence'), default=10) + 1,
                    }))

            if commands:
                order.with_context(skip_multi_promotion=True).write({'order_line': commands})

    # ------------------------------------------------------------------
    # Ledger moves
    # ------------------------------------------------------------------
    def _create_points_moves(self):
        """On confirmation: spend the redeemed points and earn the new ones."""
        Move = self.env['promo.multi.points.move'].sudo()
        for order in self.filtered(lambda o: not o.promo_points_posted):
            partner = order.partner_id.commercial_partner_id
            vals_list = []
            program = order.promo_points_program_id
            if program and order.promo_points_to_redeem > 0:
                vals_list.append({
                    'partner_id': partner.id,
                    'program_id': program.id,
                    'order_id': order.id,
                    'move_type': 'redeem',
                    'points': -order.promo_points_to_redeem,
                })
            for earn_program in order._get_promo_loyalty_programs():
                earned = order._get_points_to_earn(earn_program)
                if earned > 0:
                    vals_list.append({
                        'partner_id': partner.id,
                        'program_id': earn_program.id,
                        'order_id': order.id,
                        'move_type': 'earn',
                        'points': earned,
                    })
            if vals_list:
                Move.create(vals_list)
            order.promo_points_posted = True

    def _reverse_points_moves(self):
        """On cancellation: cancel out every move made by the order."""
        Move = self.env['promo.multi.points.move'].sudo()
        for order in self.filtered('promo_points_posted'):
            totals = defaultdict(float)
            for move in Move.search([('order_id', '=', order.id)]):
                totals[(move.partner_id.id, move.program_id.id)] += move.points
            vals_list = [
                {
                    'partner_id': partner_id,
                    'program_id': program_id,
                    'order_id': order.id,
                    'move_type': 'reversal',
                    'points': -total,
                }
                for (partner_id, program_id), total in totals.items()
                if not float_is_zero(total, precision_digits=4)
            ]
            if vals_list:
                Move.create(vals_list)
            order.promo_points_posted = False

    def _action_cancel(self):
        res = super()._action_cancel()
        self._reverse_points_moves()
        return res