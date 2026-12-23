# -*- coding: utf-8 -*-
import re

from odoo import fields, models
from odoo.http import request

SITE_ID_RE = re.compile(r"^site_[a-z0-9]{8}$")


def is_site_id(value):
    """BonPopup website IDs look like site_ab12cd34."""
    return isinstance(value, str) and bool(SITE_ID_RE.match(value))


class Website(models.Model):
    _inherit = "website"

    # Public by nature: the site ID is printed in every page's script tag.
    bonpopup_site_id = fields.Char("BonPopup Site ID", copy=False)
    bonpopup_enabled = fields.Boolean("Show BonPopup popups", default=True)
    bonpopup_hide_internal = fields.Boolean(
        "Hide popups for logged-in employees",
        help="Visitors and portal users still see popups.",
    )

    def bonpopup_server_url(self):
        url = self.env["ir.config_parameter"].sudo().get_param("bonpopup.server_url") or "https://bonpopup.com"
        return url.rstrip("/")

    def bonpopup_script_site_id(self):
        """Site ID to print on this request, or False (used by the frontend template)."""
        self.ensure_one()
        if not self.bonpopup_enabled or not is_site_id(self.bonpopup_site_id):
            return False
        if self.bonpopup_hide_internal and request and request.env.user._is_internal():
            return False
        return self.bonpopup_site_id
