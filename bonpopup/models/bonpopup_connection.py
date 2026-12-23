# -*- coding: utf-8 -*-
"""Connection between one Odoo website and a BonPopup account.

"Connect to BonPopup" (same flow as the BonPopup WordPress plugin):

1. The admin clicks Connect; BonPopup asks them to sign in and approve.
2. BonPopup sends them back to /bonpopup/callback with a one-time code.
3. We swap the code for an API key (server to server) and store the Site ID
   on the website, so its popups load on every page.
4. With Odoo eCommerce we send a read-only snapshot (published products,
   public categories, active promo codes) on connect, daily and on "Sync now".
   No customer or order data is ever read.

The BonPopup screen is framed in the backend with a short-lived token signed
with sha256(API key), which is what BonPopup stores: disconnecting revokes it.
"""
import hashlib
import hmac
import logging
import re
import secrets
import time
from datetime import timedelta
from urllib.parse import urlencode, urlparse

import requests

from odoo import _, api, fields, models, release
from odoo.exceptions import AccessError, UserError
from odoo.http import request

from .website import is_site_id

_logger = logging.getLogger(__name__)

MODULE_VERSION = "1.2.1"  # same as __manifest__.py
TOKEN_TTL_S = 12 * 3600
STATE_TTL = timedelta(minutes=30)
TIMEOUT_S = 20


def _clip(value, size):
    return (value or "").strip()[:size] if isinstance(value, str) else ""


def _slugify(value):
    return re.sub(r"[^a-z0-9]+", "-", (value or "").lower()).strip("-")[:120]


def _website_url(website):
    """Public address of one website: its own domain when set (multi-website), else web.base.url."""
    domain = (website.domain or "").strip().rstrip("/")
    if domain:
        return domain if domain.startswith(("http://", "https://")) else "https://" + domain
    return (website.env["ir.config_parameter"].sudo().get_param("web.base.url") or "").rstrip("/")


def _origin(url):
    parts = urlparse(url or "")
    if parts.scheme not in ("http", "https") or not parts.netloc:
        return ""
    return "%s://%s" % (parts.scheme, parts.netloc)


class BonPopupConnection(models.Model):
    _name = "bonpopup.connection"
    _description = "BonPopup connection"
    _rec_name = "website_id"

    website_id = fields.Many2one("website", required=True, ondelete="cascade", index=True)
    api_key = fields.Char(groups="base.group_system", copy=False)
    site_id = fields.Char(copy=False)
    connected_at = fields.Datetime()
    synced_at = fields.Datetime()
    last_error = fields.Char()
    product_count = fields.Integer()
    category_count = fields.Integer()
    coupon_count = fields.Integer()
    connect_state = fields.Char(groups="base.group_system", copy=False)
    connect_state_exp = fields.Datetime(copy=False)

    # ------------------------------------------------------------------ helpers

    def _check_manager(self):
        if not self.env.user.has_group("base.group_system"):
            raise AccessError(_("Only administrators can manage BonPopup."))

    @api.model
    def _server_url(self):
        """BonPopup as the admin's browser and website visitors reach it."""
        return self.env["website"].bonpopup_server_url()

    @api.model
    def _api_url(self):
        """BonPopup as this Odoo server reaches it (key exchange, sync). Usually the same;
        set the system parameter bonpopup.api_url when the server must use another
        address, e.g. Odoo in Docker reaching BonPopup by an internal host name."""
        url = self.env["ir.config_parameter"].sudo().get_param("bonpopup.api_url")
        return url.rstrip("/") if url else self._server_url()

    @api.model
    def _for_website(self, website):
        conn = self.sudo().search([("website_id", "=", website.id)], limit=1)
        return conn or self.sudo().create({"website_id": website.id})

    @api.model
    def _website(self, website_id=None):
        Website = self.env["website"].sudo()
        website = Website.browse(int(website_id)) if website_id else Website.browse()
        if not website.exists():
            website = self.env["website"].get_current_website() or Website.search([], limit=1)
        if not website:
            raise UserError(_("Create a website first (Website app)."))
        return website.sudo()

    @api.model
    def _ecommerce_installed(self):
        return "product.template" in self.env and "website_published" in self.env["product.template"]._fields

    def _versions(self):
        return {
            "moduleVersion": MODULE_VERSION,
            "odooVersion": release.version,
            "ecommerce": self._ecommerce_installed(),
        }

    def _post(self, path, body, key=None):
        headers = {"Content-Type": "application/json", "Accept": "application/json"}
        if key:
            headers["Authorization"] = "Bearer %s" % key
        try:
            response = requests.post(self._api_url() + path, json=body, headers=headers, timeout=TIMEOUT_S)
        except requests.RequestException as error:
            return 0, {}, str(error)
        try:
            data = response.json()
        except ValueError:
            data = {}
        data = data if isinstance(data, dict) else {}
        return response.status_code, data, str(data.get("error") or "")

    # ------------------------------------------------------------ backend screen

    @api.model
    def get_screen_state(self, website_id=None):
        """Everything the BonPopup client action needs."""
        self._check_manager()
        website = self._website(website_id)
        conn = self._for_website(website)
        websites = self.env["website"].sudo().search([])
        connected = bool(conn.api_key and is_site_id(conn.site_id))
        return {
            "website_id": website.id,
            "websites": [{"id": w.id, "name": w.name, "url": _website_url(w)} for w in websites],
            "website_url": _website_url(website),
            "connected": connected,
            "site_id": website.bonpopup_site_id or "",
            "enabled": website.bonpopup_enabled,
            "hide_internal": website.bonpopup_hide_internal,
            "app_url": conn._app_url() if connected else "",
            "server_origin": _origin(self._server_url()),
            "online_setup_url": self._server_url() + "/odoo/connect",
            "synced_at": fields.Datetime.to_string(conn.synced_at) if conn.synced_at else "",
            "last_error": conn.last_error or "",
            "ecommerce": self._ecommerce_installed(),
            "counts": {"products": conn.product_count, "categories": conn.category_count, "coupons": conn.coupon_count},
        }

    def _admin_origin(self):
        if request:
            return _origin(request.httprequest.host_url)
        return _origin(self.env["ir.config_parameter"].sudo().get_param("web.base.url"))

    def _app_url(self):
        self.ensure_one()
        exp = int(time.time()) + TOKEN_TTL_S
        message = "v1.%s.%s" % (self.site_id, exp)
        key_hash = hashlib.sha256(self.api_key.encode()).hexdigest()
        signature = hmac.new(key_hash.encode(), message.encode(), hashlib.sha256).hexdigest()
        query = urlencode({"site": self.site_id, "parent": self._admin_origin()})
        return "%s/odoo/app?%s#t=%s.%s" % (self._server_url(), query, message, signature)

    @api.model
    def start_connect(self, website_id=None):
        """URL of the BonPopup approval page, with a fresh one-time state."""
        self._check_manager()
        website = self._website(website_id)
        conn = self._for_website(website)
        state = secrets.token_urlsafe(24)
        conn.write({"connect_state": state, "connect_state_exp": fields.Datetime.now() + STATE_TTL})
        admin = self._admin_origin()
        query = urlencode({
            "home": _website_url(website) + "/",
            "admin": admin,
            "return": "%s/bonpopup/callback?website_id=%s" % (admin, website.id),
            "state": state,
        })
        return "%s/odoo/connect?%s" % (self._server_url(), query)

    @api.model
    def finish_connect(self, website_id, code, state):
        """Back from BonPopup: swap the one-time code for the API key. Returns an error message or ''."""
        self._check_manager()
        website = self._website(website_id)
        conn = self._for_website(website)
        expected = conn.connect_state or ""
        fresh = conn.connect_state_exp and conn.connect_state_exp > fields.Datetime.now()
        conn.write({"connect_state": False, "connect_state_exp": False})
        if not expected or not fresh or not hmac.compare_digest(expected, state or ""):
            return _("This connect link expired. Click Connect to BonPopup again.")

        status, data, error = conn._post("/api/odoo/exchange", dict(conn._versions(), code=code))
        key = data.get("key") if isinstance(data.get("key"), str) else ""
        site = data.get("siteId") if isinstance(data.get("siteId"), str) else ""
        if status != 200 or not key or not is_site_id(site):
            return error or _("BonPopup did not answer. Try again.")

        conn.write({"api_key": key, "site_id": site, "connected_at": fields.Datetime.now(), "last_error": False})
        # The website's popups now load on every page: no code to paste.
        website.write({"bonpopup_site_id": site})
        conn._sync()
        return ""

    @api.model
    def action_sync(self, website_id=None):
        self._check_manager()
        conn = self._for_website(self._website(website_id))
        ok = conn._sync()
        return {"ok": ok, "message": conn.last_error or ""}

    @api.model
    def action_disconnect(self, website_id=None):
        self._check_manager()
        conn = self._for_website(self._website(website_id))
        conn._bonpopup_disconnect_remote()
        return True

    @api.model
    def save_settings(self, website_id, values):
        """Show popups / hide for employees / manual Site ID (when not connected)."""
        self._check_manager()
        website = self._website(website_id)
        vals = {}
        if "enabled" in values:
            vals["bonpopup_enabled"] = bool(values["enabled"])
        if "hide_internal" in values:
            vals["bonpopup_hide_internal"] = bool(values["hide_internal"])
        if "site_id" in values:
            site = _clip(values.get("site_id"), 20).lower()
            if site and not is_site_id(site):
                raise UserError(_("A Site ID looks like site_ab12cd34. Copy it from My Products on BonPopup."))
            vals["bonpopup_site_id"] = site or False
        if vals:
            website.write(vals)
        return True

    # --------------------------------------------------------------- sync

    def _bonpopup_disconnect_remote(self):
        for conn in self.sudo():
            if conn.api_key:
                conn._post("/api/odoo/disconnect", {}, conn.api_key)
            conn.write({
                "api_key": False,
                "synced_at": False,
                "last_error": False,
                "product_count": 0,
                "category_count": 0,
                "coupon_count": 0,
            })

    def _sync(self):
        """Send the store snapshot now. Without eCommerce we send none, which clears an old one."""
        self.ensure_one()
        conn = self.sudo()
        if not conn.api_key:
            return False
        try:
            store = conn._store_snapshot()
        except Exception:  # never let a catalogue quirk break the connection
            _logger.exception("BonPopup: could not build the store snapshot")
            store = None
        status, data, error = conn._post("/api/odoo/sync", dict(conn._versions(), store=store), conn.api_key)
        if status == 401:
            conn.write({"api_key": False, "last_error": _("BonPopup no longer recognises this website. Connect again.")})
            return False
        if status != 200:
            conn.write({"last_error": error or _("Could not reach BonPopup.")})
            return False
        conn.write({
            "synced_at": fields.Datetime.now(),
            "last_error": False,
            "product_count": int(data.get("products") or 0),
            "category_count": int(data.get("categories") or 0),
            "coupon_count": int(data.get("coupons") or 0),
        })
        return True

    @api.model
    def _cron_sync_all(self):
        for conn in self.sudo().search([("api_key", "!=", False)]):
            conn._sync()
            self.env.cr.commit()  # one failing site never rolls back the others

    # ---------------------------------------------------------- store snapshot

    def _store_snapshot(self):
        """Read-only snapshot of the website's shop, or None without eCommerce."""
        self.ensure_one()
        if not self._ecommerce_installed():
            return None
        website = self.website_id.sudo()
        base = _website_url(website)
        company = website.company_id
        currency = company.currency_id.name or ""
        website_domain = [("website_id", "in", [False, website.id])]

        Product = self.env["product.template"].sudo().with_context(website_id=website.id, active_test=True)
        product_domain = [("website_published", "=", True), ("sale_ok", "=", True)] + website_domain
        products = []
        for tmpl in Product.search(product_domain, limit=25, order="website_sequence, id desc"):
            prices = [p.lst_price for p in tmpl.product_variant_ids] or [tmpl.list_price]
            url = tmpl.website_url or ""
            compare = getattr(tmpl, "compare_list_price", 0) or 0  # "Compare to" price (website_sale)
            products.append({
                "title": _clip(tmpl.name, 120),
                "handle": _slugify(tmpl.name),
                "productType": _clip(tmpl.categ_id.name, 60),
                "vendor": "",
                "tags": [_clip(c.name, 40) for c in tmpl.public_categ_ids[:10]],
                "minPrice": "%.2f" % min(prices),
                "maxPrice": "%.2f" % max(prices),
                "currency": currency,
                "imageUrl": "%s/web/image/product.template/%s/image_512" % (base, tmpl.id) if tmpl.image_1920 else None,
                "url": base + url if url.startswith("/") else None,
                "inStock": self._in_stock(tmpl),
                # Target Popup: the price before a sale, and the variant to add to the cart.
                "compareAtPrice": "%.2f" % compare if compare and compare > min(prices) else None,
                "variantId": str(tmpl.product_variant_ids[:1].id) if tmpl.product_variant_ids else None,
            })

        collections = []
        if "product.public.category" in self.env:
            Category = self.env["product.public.category"].sudo()
            for categ in Category.search([] if "website_id" not in Category._fields else website_domain, limit=20):
                count = Product.search_count(product_domain + [("public_categ_ids", "child_of", categ.id)])
                collections.append({"title": _clip(categ.name, 120), "handle": "%s-%s" % (_slugify(categ.name), categ.id), "productsCount": count})

        brand = {
            "primary": getattr(company, "primary_color", False) or None,
            "secondary": getattr(company, "secondary_color", False) or None,
            "logoUrl": "%s/web/image/website/%s/logo" % (base, website.id),
        }
        return {
            "shopName": _clip(website.name or company.name, 120),
            "currency": currency,
            "description": "",
            "products": products,
            "collections": collections,
            "discounts": self._promo_codes(website, currency),
            "brand": brand,
            "paths": {"product": "/shop/*", "collection": "/shop/category/*", "cart": "/shop/cart"},
        }

    def _in_stock(self, tmpl):
        """Out of stock only for storable products with nothing on hand that can't be ordered anyway."""
        storable = getattr(tmpl, "is_storable", None)  # Odoo 18+
        if storable is None:
            storable = getattr(tmpl, "detailed_type", getattr(tmpl, "type", "")) == "product"  # Odoo 17
        if not storable or "qty_available" not in tmpl._fields:
            return True
        if getattr(tmpl, "allow_out_of_stock_order", False):
            return True
        return tmpl.qty_available > 0

    def _promo_codes(self, website, currency):
        """Active promo codes customers type at checkout (never personal coupon or gift card codes)."""
        if "loyalty.rule" not in self.env or "code" not in self.env["loyalty.rule"]._fields:
            return []
        today = fields.Date.context_today(self)
        rules = self.env["loyalty.rule"].sudo().search([("code", "!=", False), ("program_id.active", "=", True)], limit=50)
        discounts = []
        for rule in rules:
            program = rule.program_id
            if "website_id" in program._fields and program.website_id and program.website_id != website:
                continue
            if getattr(program, "program_type", "") in ("gift_card", "ewallet", "loyalty"):
                continue
            date_to = getattr(program, "date_to", False)
            if date_to and date_to < today:
                continue
            date_from = getattr(program, "date_from", False)
            if date_from and date_from > today:
                continue
            reward = program.reward_ids[:1]
            discount = {
                "title": _clip(program.name, 120),
                "type": "free_shipping" if reward and getattr(reward, "reward_type", "") == "shipping" else "amount_or_percentage",
                "codes": [_clip(rule.code, 60)],
                "value": _clip(getattr(reward, "description", "") or "", 120) or None,
                "endsAt": fields.Date.to_string(date_to) + "T23:59:59Z" if date_to else None,
            }
            discount.update(self._promo_details(rule, reward, date_from, currency))
            discounts.append(discount)
            if len(discounts) >= 25:
                break
        return discounts

    def _promo_details(self, rule, reward, date_from, currency):
        """What BonPopup's Target Popup needs to pick and price an offer. Fields that
        don't exist in this Odoo version are simply left out."""
        details = {
            "startsAt": fields.Date.to_string(date_from) + "T00:00:00Z" if date_from else None,
            # Promo codes typed at checkout are open to anyone who has the code.
            "public": True,
            # Narrowed below for a discount on specific products. Always sent, so BonPopup
            # can tell this module from an older one that sent no product details.
            "appliesTo": {"all": True, "products": [], "collections": []},
        }
        minimum = getattr(rule, "minimum_amount", 0) or 0
        details["minOrder"] = "%.2f" % minimum if minimum > 0 else None
        if reward and getattr(reward, "reward_type", "") == "discount":
            amount = getattr(reward, "discount", 0) or 0
            mode = getattr(reward, "discount_mode", "")
            if amount > 0 and mode == "percent":
                details["amount"] = {"kind": "percentage", "percent": amount}
            elif amount > 0 and mode == "per_order":
                details["amount"] = {"kind": "fixed", "amount": "%.2f" % amount, "currency": currency}
            if getattr(reward, "discount_applicability", "order") == "specific":
                products = getattr(reward, "discount_product_ids", None) or []
                category = getattr(reward, "discount_product_category_id", None)
                details["appliesTo"] = {
                    "all": False,
                    "products": [_slugify(p.name) for p in products[:20]],
                    # An internal product category, not a shop category: matched by name.
                    "collections": [_slugify(category.name)] if category else [],
                }
        return details
