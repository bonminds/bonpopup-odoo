# -*- coding: utf-8 -*-
{
    "name": "BonPopup Website Popups",
    "version": "18.0.1.2.1",
    "category": "Website/Website",
    "summary": "Show popups on your Odoo website: email capture, promo codes, exit intent, spin to win. Needs a BonPopup account.",
    "description": """
BonPopup for Odoo
=================

Connect your Odoo website to your BonPopup account and manage popups from
inside your Odoo backend. BonPopup (bonpopup.com) is an external online service:
an account is needed, and popups are loaded from its servers.

* One click connect: no code to paste, popups show on every page of the website.
* Manage popups, pages, publishing and your plan from the BonPopup menu.
* Odoo eCommerce: after you connect, published products, categories and active
  promo codes are sent to BonPopup daily, so AI popups use your real products
  and codes. Your Odoo contacts, customers and orders are not sent.
* Website visitors: popup views, clicks, closes and signups, with a visitor or session ID,
  page path, device type, browser and traffic type, and what they type into a popup form,
  are sent to BonPopup. Nothing is sent until an administrator connects the website or
  enters a Site ID. Privacy policy: bonpopup.com/privacy
* Works with several websites in one database.
""",
    "author": "BonMinds",
    "website": "https://bonpopup.com",
    "support": "support@bonpopup.com",
    "license": "LGPL-3",
    "depends": ["website"],
    "data": [
        "security/ir.model.access.csv",
        "views/bonpopup_templates.xml",
        "views/bonpopup_menus.xml",
    ],
    "assets": {
        "web.assets_backend": [
            "bonpopup/static/src/bonpopup_app.scss",
            "bonpopup/static/src/bonpopup_app.js",
            "bonpopup/static/src/bonpopup_app.xml",
        ],
    },
    "images": ["static/description/banner.png"],
    "post_init_hook": "post_init_hook",
    "uninstall_hook": "uninstall_hook",
    "application": True,
    "installable": True,
}
