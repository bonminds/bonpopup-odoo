/** @odoo-module **/
/* BonPopup in the Odoo backend.

   Not connected: a welcome screen with "Connect to BonPopup" (one click, no
   code to paste) and, for those who prefer, a field for a Site ID.
   Connected: the BonPopup screen (the same one the WordPress plugin shows),
   framed from BonPopup with a short-lived signed token. It asks this page,
   through postMessage, to sync the store, disconnect, open settings or
   reload; we only listen to BonPopup's own origin. */

import { Component, onMounted, onWillStart, onWillUnmount, useRef, useState } from "@odoo/owl";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { _t } from "@web/core/l10n/translation";

const MODEL = "bonpopup.connection";

function readParam(name) {
    const href = window.location.href;
    const match = new RegExp("[?#&]" + name + "=([^&#]*)").exec(href);
    return match ? decodeURIComponent(match[1].replace(/\+/g, " ")) : "";
}

export class BonPopupApp extends Component {
    static template = "bonpopup.App";
    static props = ["*"];

    setup() {
        this.orm = useService("orm");
        this.notification = useService("notification");
        this.frame = useRef("frame");
        this.state = useState({
            loading: true,
            data: null,
            busy: "",
            settings: false,
            siteId: "",
            error: "",
        });
        this.onMessage = (ev) => this.handleMessage(ev);

        onWillStart(async () => {
            await this.load();
            const notice = readParam("bonpopup_notice");
            const error = readParam("bonpopup_error");
            if (notice === "connected") this.notification.add(_t("Connected to BonPopup. Your popups now show on this website."), { type: "success" });
            if (error) this.notification.add(error, { type: "danger", sticky: true });
        });
        onMounted(() => window.addEventListener("message", this.onMessage));
        onWillUnmount(() => window.removeEventListener("message", this.onMessage));
    }

    get data() {
        return this.state.data;
    }

    async load(websiteId) {
        try {
            const data = await this.orm.call(MODEL, "get_screen_state", [websiteId || (this.data && this.data.website_id) || false]);
            this.state.data = data;
            this.state.siteId = data.site_id || "";
            this.state.error = "";
        } catch (error) {
            this.state.error = (error && error.data && error.data.message) || _t("Could not load BonPopup.");
        } finally {
            this.state.loading = false;
        }
    }

    async changeWebsite(ev) {
        this.state.loading = true;
        this.state.settings = false;
        await this.load(parseInt(ev.target.value, 10));
    }

    async connect() {
        this.state.busy = "connect";
        try {
            const url = await this.orm.call(MODEL, "start_connect", [this.data.website_id]);
            window.location.assign(url);
        } catch (error) {
            this.state.busy = "";
            throw error;
        }
    }

    async sync() {
        this.state.busy = "sync";
        try {
            const result = await this.orm.call(MODEL, "action_sync", [this.data.website_id]);
            this.notification.add(result.ok ? _t("Store data sent to BonPopup.") : result.message || _t("Could not reach BonPopup."), {
                type: result.ok ? "success" : "danger",
            });
            await this.load();
            return result;
        } finally {
            this.state.busy = "";
        }
    }

    async disconnect() {
        this.state.busy = "disconnect";
        try {
            await this.orm.call(MODEL, "action_disconnect", [this.data.website_id]);
            this.notification.add(_t("Disconnected. Popups keep showing until you switch them off in Settings."), { type: "info" });
            this.state.settings = false;
            await this.load();
        } finally {
            this.state.busy = "";
        }
    }

    async saveSettings(values) {
        this.state.busy = "settings";
        try {
            await this.orm.call(MODEL, "save_settings", [this.data.website_id, values]);
            await this.load();
            this.notification.add(_t("Saved."), { type: "success" });
        } finally {
            this.state.busy = "";
        }
    }

    toggle(field) {
        return this.saveSettings({ [field]: !this.data[field] });
    }

    saveSiteId() {
        return this.saveSettings({ site_id: (this.state.siteId || "").trim() });
    }

    openSettings() {
        this.state.settings = true;
    }

    closeSettings() {
        this.state.settings = false;
    }

    tellScreen(message) {
        const frame = this.frame.el;
        if (frame && frame.contentWindow && this.data) {
            frame.contentWindow.postMessage(Object.assign({ source: "bonpopup-odoo" }, message), this.data.server_origin);
        }
    }

    async handleMessage(ev) {
        const data = this.data;
        if (!data || ev.origin !== data.server_origin || !ev.data || ev.data.source !== "bonpopup-app") return;
        const type = ev.data.type;
        if (type === "sync") {
            const result = await this.orm.call(MODEL, "action_sync", [data.website_id]).catch(() => ({ ok: false, message: "" }));
            this.tellScreen({ type: "synced", ok: !!result.ok, message: result.message || "" });
        } else if (type === "disconnect") {
            await this.disconnect();
        } else if (type === "settings") {
            this.openSettings();
        } else if (type === "reload") {
            this.state.loading = true;
            await this.load();
        }
    }

    formatDate(value) {
        if (!value) return "";
        const date = new Date(value.replace(" ", "T") + "Z");
        return isNaN(date) ? value : date.toLocaleString();
    }
}

registry.category("actions").add("bonpopup.app", BonPopupApp);
