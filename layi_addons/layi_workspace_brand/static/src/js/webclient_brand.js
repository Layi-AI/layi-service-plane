
import { patch } from "@web/core/utils/patch";
import { ClientErrorDialog, NetworkErrorDialog, ErrorDialog, RPCErrorDialog, WarningDialog, RedirectWarningDialog } from "@web/core/errors/error_dialogs";
import { session } from "@web/session";
import { _t } from "@web/core/l10n/translation";

const displayName = () => session.layi_workspace_brand?.display_name || "Layi";

ClientErrorDialog.title = _t("%s Client Error", displayName());
NetworkErrorDialog.title = _t("%s Network Error", displayName());
ErrorDialog.title = _t("%s Error", displayName());
patch(RPCErrorDialog.prototype, "Layi branding", {
    inferTitle() {
        super.inferTitle(...arguments);
        this.title = this.title?.replace(/Odoo/g, displayName());
    },
});
patch(WarningDialog.prototype, "Layi branding", {
    inferTitle() {
        return super.inferTitle(...arguments)?.toString().replace(/Odoo/g, displayName());
    },
});
patch(RedirectWarningDialog.prototype, {
    setup() {
        super.setup(...arguments);
        this.title = this.title && this.title !== "Odoo Warning" ? this.title : `${displayName()} Warning`;
    },
});
