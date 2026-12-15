from collections import defaultdict

from odoo import Command, _, fields, models
from odoo.tools import float_compare


class SaleOrder(models.Model):
    _inherit = 'sale.order'

    def _get_promo_discount_rules(self):
        self.ensure_one()
        order_date = (self.date_order or fields.Datetime.now()).date()
        programs = self.env['promo.multi.program'].sudo().search([
            ('company_id', '=', self.company_id.id),
            ('program_type', '=', 'discount'),
        ])
        rules = self.env['promo.multi.discount.rule']
        for program in programs:
            if program._is_valid_on(order_date):
                rules |= program.discount_rule_ids.filtered('active')
        return rules

    def _get_promo_eligible_discount_rules(self, rules, paid_lines):
        """Rules whose condition is met by the paid lines."""
        qty_by_product = defaultdict(float)
        amount_by_product = defaultdict(float)
        for line in paid_lines:
            pid = line.product_id.id
            qty_by_product[pid] += line.product_uom_id._compute_quantity(
                line.product_uom_qty, line.product_id.uom_id,
            )
            amount_by_product[pid] += line.price_subtotal
        total_qty = sum(qty_by_product.values())
        total_amount = sum(amount_by_product.values())

        eligible = rules.browse()
        for rule in rules:
            if rule.scope == 'order':
                qty, amount = total_qty, total_amount
            else:
                qty = qty_by_product.get(rule.product_id.id, 0.0)
                amount = amount_by_product.get(rule.product_id.id, 0.0)
            value = qty if rule.condition_type == 'min_qty' else amount
            if float_compare(value, rule.condition_value, precision_digits=4) >= 0:
                eligible |= rule
        return eligible

    def _apply_discount_promotions(self):
        discount_product = self.env.ref(
            'multi_product_promotion.product_promotion_discount', raise_if_not_found=False,
        )
        if not discount_product:
            return
        for order in self.filtered(lambda o: o.state in ('draft', 'sent')):
            rules = order._get_promo_discount_rules()
            paid_lines = order._get_promo_paid_lines()
            eligible = order._get_promo_eligible_discount_rules(rules, paid_lines)

            # 1) Best (highest %) eligible rule per line - no stacking
            groups = defaultdict(lambda: order.order_line.browse())
            for line in paid_lines:
                best = None
                for rule in eligible:
                    if rule.scope == 'product' and rule.product_id != line.product_id:
                        continue
                    if best is None or rule.discount_percent > best.discount_percent:
                        best = rule
                if best:
                    groups[(best.id, tuple(sorted(line.tax_ids.ids)))] |= line

            # 2) Amount of each discount line (one per rule + tax set)
            wanted = {}
            for (rule_id, tax_ids), lines in groups.items():
                rule = eligible.browse(rule_id)
                taxes = lines[:1].tax_ids
                tax_included = bool(taxes) and all(taxes.mapped('price_include'))
                base = sum(lines.mapped('price_total' if tax_included else 'price_subtotal'))
                amount = order.currency_id.round(base * rule.discount_percent / 100.0)
                if amount > 0:
                    wanted[(rule_id, tax_ids)] = (rule, taxes, amount)

            # 3) Reconcile with the discount lines already on the order
            commands = []
            seen = set()
            for line in order.order_line.filtered('is_promo_discount_line'):
                key = (line.promo_discount_rule_id.id, tuple(sorted(line.tax_ids.ids)))
                if key in wanted and key not in seen:
                    seen.add(key)
                    rule, taxes, amount = wanted[key]
                    if float_compare(line.price_unit, -amount, precision_digits=4):
                        commands.append(Command.update(line.id, {
                            'price_unit': -amount,
                            'name': order._get_promo_discount_line_name(rule),
                        }))
                else:
                    commands.append(Command.delete(line.id))
            for key, (rule, taxes, amount) in wanted.items():
                if key not in seen:
                    commands.append(Command.create({
                        'product_id': discount_product.id,
                        'product_uom_qty': 1.0,
                        'product_uom_id': discount_product.uom_id.id,
                        'price_unit': -amount,
                        'tax_ids': [Command.set(taxes.ids)],
                        'name': order._get_promo_discount_line_name(rule),
                        'is_promo_discount_line': True,
                        'promo_discount_rule_id': rule.id,
                        'sequence': max(order.order_line.mapped('sequence'), default=10) + 1,
                    }))

            if commands:
                order.with_context(skip_multi_promotion=True).write({'order_line': commands})

    def _get_promo_discount_line_name(self, rule):
        target = (
            rule.product_id.display_name if rule.scope == 'product' else _("whole order")
        )
        return _(
            "Promotion: %(percent)s off %(target)s",
            percent=f"{rule.discount_percent:g}%", target=target,
        )