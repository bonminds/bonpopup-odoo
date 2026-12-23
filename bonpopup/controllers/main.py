# -*- coding: utf-8 -*-
import re
from urllib.parse import quote

from odoo import http
from odoo.http import request

CODE_RE = re.compile(r"^[A-Za-z0-9_-]{20,128}$")
STATE_RE = re.compile(r"^[A-Za-z0-9_-]{16,64}$")


class BonPopupController(http.Controller):

    def _back(self, notice="", error=""):
        # /web#action=… works on Odoo 17 and redirects to /odoo/… on 18+.
        url = "/web#action=bonpopup.action_bonpopup_app"
        if notice:
            url += "&bonpopup_notice=" + quote(notice)
        if error:
            url += "&bonpopup_error=" + quote(error[:200])
        return request.redirect(url, local=True)

    @http.route("/bonpopup/callback", type="http", auth="user", methods=["GET"], sitemap=False)
    def callback(self, website_id=None, bonpopup_code=None, bonpopup_state=None, **kwargs):
        """Back from BonPopup's approval page with a one-time code."""
        if not request.env.user.has_group("base.group_system"):
            return request.redirect("/web", local=True)
        if not (bonpopup_code and CODE_RE.match(bonpopup_code) and bonpopup_state and STATE_RE.match(bonpopup_state)):
            return self._back(error="The connect link was not complete. Click Connect to BonPopup again.")
        try:
            website_id = int(website_id or 0)
        except ValueError:
            website_id = 0
        error = request.env["bonpopup.connection"].finish_connect(website_id, bonpopup_code, bonpopup_state)
        return self._back(error=error) if error else self._back(notice="connected")
