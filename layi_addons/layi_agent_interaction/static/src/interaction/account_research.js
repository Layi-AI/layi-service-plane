/** @odoo-module */
import { Component, onWillUnmount, proxy, t, useProps, useRef } from "@odoo/owl";
import { browser } from "@web/core/browser/browser";
import { rpc } from "@web/core/network/rpc";
import { registry } from "@web/core/registry";
import { standardActionServiceProps } from "@web/webclient/actions/action_plugin";

const CURRENT = "/layi/agent-interaction/current";
const POLL_MS = 3000;
const MAX_TICKS = 40;
const STATES = new Set(["pending", "active", "pending_close", "cancelled", "error", "pending_ui_adaptation"]);
const MODELS = new Set(["crm.lead", "res.partner"]);
const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/;
const EMPTY = { title: "Sales Account Research", memberLabel: "Checking authorization…", worker_name: "", worker_user_label: null, needsInput: false };
const WORKER_FIELDS = ["worker_id", "worker_name", "worker_user_label", "agent_uid", "needs_input", "has_interaction_history"];

export class LayiAccountResearch extends Component {
    static template = "layi_agent_interaction.AccountResearch";
    static props = useProps({ ...standardActionServiceProps, action: t.object(), actionId: t.number().optional() });

    setup() {
        const { active_model: model, active_id: id } = this.props.action.context;
        if (!MODELS.has(model) || !Number.isInteger(id) || id < 1) {
            throw new Error("Sales Account Research requires one saved contact or lead.");
        }
        this.recording = Object.freeze({ model, id });
        this.searchInput = useRef("workerInput");
        this.state = proxy({
            conversationId: null, agentUid: null, status: "loading", prompt: "", messages: [],
            labels: { ...EMPTY }, busy: false, nextSeq: 0, workers: [],
            workerQuery: "", showWorkers: false, activeIndex: 0, selectedWorker: null, composing: false,
            summary: "", activities: [], parentTask: null, recentIds: [],
        });
        this.disposed = false;
        this.timer = null;
        this.listeners = [];
        this.pollsLeft = MAX_TICKS;
        const visibility = () => {
            if (browser.document.hidden) this.clearTimer();
            else this.schedulePoll();
        };
        this.listeners.push(visibility);
        browser.document.addEventListener("visibilitychange", visibility);
        onWillUnmount(() => {
            this.disposed = true;
            this.clearTimer();
            for (const listener of this.listeners) browser.document.removeEventListener("visibilitychange", listener);
        });
        this.loadCatalog();
    }

    call(body) {
        // Fixed endpoint only, with one explicitly selected assigned worker ID.
        return rpc(CURRENT, { payload: body }, { silent: true });
    }
    async loadCatalog() {
        try {
            const response = await this.call({ intent: "catalog", recording: this.recording });
            if (this.disposed || !response || !Array.isArray(response.workers)) throw new Error("Invalid catalog");
            this.state.workers = response.workers.map(this.safeWorker);
            this.state.recentIds = this.state.workers.filter(w => w.has_interaction_history).slice(0, 3).map(w => w.agent_uid);
            this.state.status = "catalog";
            this.state.labels.memberLabel = "Choose an assigned worker. Listing is not readiness, hiring, or consent to execute.";
        } catch (_error) {
            this.state.status = "pending_ui_adaptation";
            this.state.busy = false;
            this.state.labels.memberLabel = "Private worker catalog is unavailable. No AI conversation has been created.";
        }
    }
    safeWorker(worker) {
        if (!worker || Object.keys(worker).some(key => !WORKER_FIELDS.includes(key))
            || !UUID.test(worker.agent_uid) || worker.worker_id !== worker.agent_uid
            || typeof worker.worker_name !== "string"
            || ![null, true].includes(worker.needs_input ?? null)
            || ![null, true].includes(worker.has_interaction_history ?? null)) {
            throw new Error("Invalid worker catalog projection");
        }
        return worker;
    }
    get visibleWorkers() {
        const query = this.state.workerQuery.trim().toLocaleLowerCase();
        const matches = w => [w.worker_name, w.worker_user_label].filter(Boolean)
            .some(value => value.toLocaleLowerCase().includes(query));
        const recent = this.state.workers.filter(w => this.state.recentIds.includes(w.agent_uid) && matches(w));
        return query ? this.state.workers.filter(matches) : [...recent, ...this.state.workers.filter(w => !this.state.recentIds.includes(w.agent_uid) && matches(w))];
    }
    optionLabel(worker) { return [worker.worker_name, worker.worker_user_label].filter(Boolean).join(" — ") + (worker.has_interaction_history ? " · Recent" : ""); }
    onWorkerInput(event) { this.state.workerQuery = event.target.value; this.state.showWorkers = true; this.state.activeIndex = 0; }
    onWorkerFocus() { this.state.showWorkers = true; }
    onWorkerBlur() { this.state.showWorkers = false; }
    onCompositionStart() { this.state.composing = true; }
    onCompositionEnd(event) { this.state.composing = false; this.onWorkerInput(event); }
    onWorkerKey(event) {
        if (event.isComposing || this.state.composing || event.keyCode === 229) return;
        const options = this.visibleWorkers;
        if (!options.length) return;
        if (["ArrowDown", "ArrowUp", "Home", "End"].includes(event.key)) {
            event.preventDefault();
            const offset = event.key === "ArrowDown" ? 1 : options.length - 1;
            this.state.activeIndex = event.key === "Home" ? 0 : event.key === "End" ? options.length - 1 : (this.state.activeIndex + offset) % options.length;
        } else if (event.key === "Enter") {
            event.preventDefault();
            this.selectWorker(this.state.activeIndex);
        } else if (event.key === "Escape") {
            this.state.showWorkers = false;
        }
    }
    keepWorkerFocus() { this.searchInput.el?.focus({ preventScroll: true }); }
    async selectWorker(index) {
        if (this.state.busy || this.state.conversationId) return;
        const worker = this.visibleWorkers[index];
        if (!worker) return;
        this.state.workerQuery = worker.worker_name;
        this.state.showWorkers = false;
        this.state.busy = true;
        try {
            const opened = await this.call({ intent: "open", recording: this.recording, prompt: "", agent_uid: worker.agent_uid });
            this.adopt(opened, worker.agent_uid);
        } catch (_error) { this.fail("The private worker interaction could not be opened."); }
    }
    adopt(response, expectedAgent) {
        if (this.disposed || !response || !STATES.has(response.state) || !Array.isArray(response.messages)) return;
        this.state.status = response.state;
        this.state.busy = false;
        if (response.state === "pending_ui_adaptation") {
            this.state.labels.memberLabel = "Private broker unavailable; no AI conversation has been created.";
            return;
        }
        if (response.agent_uid !== expectedAgent || response.recording?.model !== this.recording.model
            || response.recording?.id !== this.recording.id) return this.fail("The worker interaction binding could not be verified.");
        this.state.agentUid = expectedAgent;
        this.state.conversationId = response.conversation_id;
        this.state.selectedWorker = this.state.workers.find(w => w.agent_uid === expectedAgent) || { agent_uid: expectedAgent, worker_name: response.labels.worker_name, worker_user_label: response.labels.worker_user_label || null };
        this.state.workerQuery = this.state.selectedWorker.worker_name;
        this.state.labels = { ...EMPTY, ...(response.labels || {}) };
        this.state.summary = response.summary || "";
        this.state.activities = response.activities || [];
        this.state.parentTask = response.parent_task || null;
        for (const message of response.messages) {
            if (Number.isInteger(message.seq) && message.seq > this.state.nextSeq && message.role === "assistant") this.state.messages.push(message);
        }
        this.state.nextSeq = Math.max(this.state.nextSeq, response.next_seq || 0);
        this.schedulePoll();
    }
    get canSend() {
        return !this.state.busy && (this.state.status === "active" || (this.state.status === "pending" && this.state.labels.needsInput));
    }
    onPromptInput(event) { this.state.prompt = event.target.value; }
    onFormSubmit(event) { event.preventDefault(); this.onSend(); }
    async onSend() {
        if (!this.canSend || !this.state.prompt.trim() || !this.state.conversationId) return;
        const prompt = this.state.prompt.trim();
        this.state.busy = true;
        this.clearTimer();
        try {
            const response = await this.call({ intent: "send", recording: this.recording, conversation_id: this.state.conversationId, prompt, agent_uid: this.state.agentUid });
            this.state.prompt = "";
            this.adopt(response, this.state.agentUid);
        } catch (_error) { this.fail("The research request was not accepted by the broker."); }
    }
    async onCancel() {
        if (this.state.busy || !this.state.conversationId) return;
        this.state.busy = true;
        this.clearTimer();
        try {
            this.adopt(await this.call({ intent: "cancel", recording: this.recording, conversation_id: this.state.conversationId, prompt: "", agent_uid: this.state.agentUid }), this.state.agentUid);
        } catch (_error) { this.fail("Cancel was not confirmed by the broker."); }
    }
    handleFailure(message) { this.fail(message); }
    fail(message) {
        if (this.disposed) return;
        this.state.busy = false;
        this.state.status = "error";
        this.state.labels.memberLabel = message;
        this.clearTimer();
    }
    schedulePoll() {
        if (this.timer !== null || this.disposed || this.state.busy || !["pending", "pending_close"].includes(this.state.status)
            || !this.state.conversationId || this.pollsLeft <= 0 || browser.document.hidden) return;
        this.pollsLeft--;
        this.timer = browser.setTimeout(async () => {
            this.timer = null;
            if (this.disposed || this.state.busy) return;
            this.state.busy = true;
            try {
                const response = await this.call({ intent: "history", recording: this.recording, conversation_id: this.state.conversationId, since_seq: this.state.nextSeq, prompt: "", agent_uid: this.state.agentUid });
                this.adopt(response, this.state.agentUid);
            } catch (_error) { this.fail("Current worker state is unavailable."); }
        }, POLL_MS);
    }
    clearTimer() { if (this.timer !== null) { browser.clearTimeout(this.timer); this.timer = null; } }
    messageText(message) {
        const value = message.content;
        if (typeof value === "string") return { text: value, activity: false };
        if (Array.isArray(value)) return { text: value.map(item => item.text || item.title || item.name || "").filter(Boolean).join("\n"), activity: false };
        if (value && typeof value === "object") return { text: value.text || value.title || value.name || "", activity: true, label: value.name || value.type || "Activity", status: value.status || "" };
        return { text: "", activity: false };
    }
}
registry.category("actions").add("layi_agent_interaction.account_research", LayiAccountResearch);
