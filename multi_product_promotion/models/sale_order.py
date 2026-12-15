import math
from collections import defaultdict

from odoo import Command, _, api, fields, models
from odoo.tools import float_compare


class SaleOrder(models.Model):
    _inherit = 'sale.order'

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------
    def _get_promo_rules_by_product(self):
        """Return {product_id: rule} from the valid Buy X Get Y programs whose
        general conditions are met. The first program (by sequence) wins."""
        self.ensure_one()
        order_date = (self.date_order or fields.Datetime.now()).date()
        programs = self.env['promo.multi.program'].sudo().search([
            ('company_id', '=', self.company_id.id),
            ('program_type', '=', 'buy_x_get_y'),
        ])
        rules = {}
        for program in programs:
            if not program._is_valid_on(order_date):
                continue
            if not program._is_applicable_to_order(self):
                continue
            for rule in program.rule_ids.filtered('active'):
                if program._is_product_allowed(rule.product_id):
                    rules.setdefault(rule.product_id.id, rule)
        return rules

    @api.model
    def _get_promo_free_qty(self, rule, bought_qty):
        """Free Qty = floor(Bought / Buy) * Free."""
        times = math.floor(bought_qty / rule.buy_qty + 1e-9)
        return times * rule.free_qty

    def _get_promo_paid_lines(self):
        self.ensure_one()
        return self.order_line.filtered(
            lambda l: l.product_id
            and not l.display_type
            and not l.is_promo_free_line
            and not l.is_promo_discount_line
            and not l.is_promo_points_line
            and not l.is_reward_line
            and not l.is_downpayment
        )

    def _prepare_promo_free_line_vals(self, rule, qty, paid_lines):
        self.ensure_one()
        product = rule.product_id
        product_lines = paid_lines.filtered(lambda l: l.product_id == product)
        return {
            'product_id': product.id,
            'product_uom_qty': qty,
            'product_uom_id': product.uom_id.id,
            'discount': 100.0,
            'name': _("%s (Free)", product.display_name),
            'is_promo_free_line': True,
            'promo_rule_id': rule.id,
            'sequence': max(product_lines.mapped('sequence'), default=10) + 1,
        }

    # ------------------------------------------------------------------
    # Core logic
    # ------------------------------------------------------------------
    def _apply_multi_promotions(self):
        """Dispatcher: runs every promotion type on the draft/sent orders.
        The order matters: points redemption uses the discounted amounts."""
        if self.env.context.get('skip_multi_promotion'):
            return
        orders = self.filtered(lambda o: o.state in ('draft', 'sent'))
        orders._apply_buy_x_get_y_promotions()
        orders._apply_discount_promotions()
        orders._apply_points_redemption()

    def _apply_buy_x_get_y_promotions(self):
        for order in self.filtered(lambda o: o.state in ('draft', 'sent')):
            rules = order._get_promo_rules_by_product()
            paid_lines = order._get_promo_paid_lines()

            # 1) Paid quantity per promoted product (in the product's UoM)
            bought = defaultdict(float)
            for line in paid_lines:
                if line.product_id.id in rules:
                    bought[line.product_id.id] += line.product_uom_id._compute_quantity(
                        line.product_uom_qty, line.product_id.uom_id,
                    )

            # 2) Free quantity we should have
            wanted = {}
            for product_id, qty in bought.items():
                free_qty = order._get_promo_free_qty(rules[product_id], qty)
                if free_qty > 0:
                    wanted[product_id] = free_qty

            # 3) Free lines we already have
            existing = defaultdict(lambda: order.order_line.browse())
            for line in order.order_line.filtered('is_promo_free_line'):
                existing[line.product_id.id] |= line

            # 4) Reconcile: update / delete / create (never add on top)
            commands = []
            for product_id, lines in existing.items():
                if product_id not in wanted:
                    commands += [Command.delete(l.id) for l in lines]
                    continue
                keep, extra = lines[:1], lines[1:]
                commands += [Command.delete(l.id) for l in extra]
                rule = rules[product_id]
                if (float_compare(keep.product_uom_qty, wanted[product_id], precision_digits=4)
                        or keep.promo_rule_id != rule):
                    commands.append(Command.update(keep.id, {
                        'product_uom_qty': wanted[product_id],
                        'promo_rule_id': rule.id,
                    }))
            for product_id, qty in wanted.items():
                if product_id not in existing:
                    commands.append(Command.create(
                        order._prepare_promo_free_line_vals(rules[product_id], qty, paid_lines)
                    ))

            if commands:
                order.with_context(skip_multi_promotion=True).write({'order_line': commands})

    # ------------------------------------------------------------------
    # Triggers
    # ------------------------------------------------------------------
    @api.model_create_multi
    def create(self, vals_list):
        orders = super().create(vals_list)
        orders._apply_multi_promotions()
        return orders

    def write(self, vals):
        res = super().write(vals)
        trigger_fields = {
            'order_line', 'partner_id', 'pricelist_id', 'date_order',
            'promo_points_program_id', 'promo_points_to_redeem',
        }
        if trigger_fields & set(vals):
            self._apply_multi_promotions()
        return res

    def action_confirm(self):
        self._apply_multi_promotions()
        res = super().action_confirm()
        self._create_points_moves()
        return res