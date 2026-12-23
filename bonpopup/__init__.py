# -*- coding: utf-8 -*-
from . import controllers
from . import models


def post_init_hook(env):
    """Schedule the daily store sync.

    Created here rather than in XML because ir.cron fields differ between
    Odoo versions (numbercall exists up to 17 and defaults to a single run).
    """
    cron_model = env["ir.cron"].sudo()
    vals = {
        "name": "BonPopup: send store data",
        "model_id": env["ir.model"]._get_id("bonpopup.connection"),
        "state": "code",
        "code": "model._cron_sync_all()",
        "interval_number": 1,
        "interval_type": "days",
        "active": True,
    }
    if "numbercall" in cron_model._fields:
        vals["numbercall"] = -1
    cron = cron_model.create(vals)
    env["ir.model.data"].sudo().create({
        "module": "bonpopup",
        "name": "cron_bonpopup_sync",
        "model": "ir.cron",
        "res_id": cron.id,
        "noupdate": True,
    })


def uninstall_hook(env):
    """Tell BonPopup the module is gone: the API keys stop working there too."""
    env["bonpopup.connection"].sudo().search([])._bonpopup_disconnect_remote()
