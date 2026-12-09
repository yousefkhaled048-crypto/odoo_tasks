from datetime import timedelta

from odoo import models, fields, api
from odoo.exceptions import UserError

class EstatePropertyOffer(models.Model):
    _name = "estate.property.offer"
    _description = "Property Offer"
    _order = "price desc"

    price = fields.Float(string="Price")

    status = fields.Selection(
        [
            ('accepted', 'Accepted'),
            ('refused', 'Refused'),
        ],
        string="Status",
        copy=False
    )

    partner_id = fields.Many2one(
        comodel_name="res.partner",
        string="Partner",
        required=True
    )
    property_id = fields.Many2one(
        comodel_name="estate.property",
        string="Property",
        required=True
    )
    property_type_id = fields.Many2one(
        related="property_id.property_type_id",
        store=True,
    )

    validity = fields.Integer(string="Validity (days)", default=7)
    date_deadline = fields.Date(
        string="Deadline",
        compute="_compute_date_deadline",
        inverse="_inverse_date_deadline",
    )

    @api.depends("create_date", "validity")
    def _compute_date_deadline(self):
        for offer in self:
            start = offer.create_date.date() if offer.create_date else fields.Date.today()
            offer.date_deadline = start + timedelta(days=offer.validity)

    def _inverse_date_deadline(self):
        for offer in self:
            start = offer.create_date.date() if offer.create_date else fields.Date.today()
            offer.validity = (offer.date_deadline - start).days

    def action_accept(self):
        for offer in self:
            if "accepted" in offer.property_id.offer_ids.mapped("status"):
                raise UserError("An offer has already been accepted for this property.")
            offer.status = "accepted"
            offer.property_id.buyer_id = offer.partner_id
            offer.property_id.selling_price = offer.price
            offer.property_id.state = "offer_accepted"
        return True

    def action_refuse(self):
        for offer in self:
            offer.status = "refused"
            offer.property_id.state = "offer_received"
        return True

    # Override CRUD
    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            property = self.env["estate.property"].browse(vals["property_id"])
            if property.offer_ids and vals["price"] < max(property.offer_ids.mapped("price")):
                raise UserError("The offer must be higher than the existing offers.")
            property.state = "offer_received"
        return super().create(vals_list)