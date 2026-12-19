// SPDX-License-Identifier: LGPL-3.0-or-later
(() => {
    const root = document.getElementById('layi-manager');
    if (!root || !root.dataset.binding || !root.dataset.csrf) return;
    const {binding, csrf, base} = root.dataset;
    const recent = document.getElementById('layi-recent');
    const empty = document.getElementById('layi-no-activity');
    const labels = new Map(Array.from(document.querySelectorAll('[data-widget]'), node => [node.dataset.widget, node.dataset.label]));
    const make = (tag, text = '') => {
        const node = document.createElement(tag);
        node.textContent = text;
        return node;
    };
    function button(text, click) {
        const node = make('button', text);
        node.type = 'button';
        node.onclick = click;
        return node;
    }
    const drawer = make('details');
    const heading = make('summary', 'Ask worker · App manager');
    const topic = make('strong');
    const status = make('p');
    status.setAttribute('role', 'status');
    const form = make('form');
    const controls = make('fieldset');
    const history = make('div');
    const answer = make('p');
    const result = make('div');
    const preview = button('Preview layout', () => {
        document.dispatchEvent(new CustomEvent('layi:proposal', {detail: {widgets: proposal}}));
        document.getElementById('layi-editor')?.scrollIntoView({block: 'nearest'});
    });
    preview.hidden = true;
    function input(tag, name, title) {
        const label = make('label', title);
        const node = make(tag);
        node.name = name;
        node.required = true;
        label.append(node);
        controls.append(label);
        return node;
    }
    const worker = input('select', 'workerId', 'Worker');
    const goal = input('select', 'goalId', 'Active company goal');
    const question = input('textarea', 'question', 'Question or dashboard instructions');
    question.maxLength = 2000;
    question.rows = 3;
    const send = make('button', 'Send question');
    send.type = 'submit';
    const refresh = button('Refresh response', () => observe(task));
    refresh.hidden = true;
    const reload = button('Refresh team and activity', () => roster());
    form.append(controls, make('p', 'Questions may use workforce budget. No publication, spending approval or dashboard change is granted.'), send);
    drawer.append(heading, topic, history, status, answer, result, preview, refresh, form, reload);
    root.append(drawer);
    let widget = 'activity', rosterReady = false, loading = false, sending = false, retry, task, proposal, timer, sequence = 0;
    controls.disabled = send.disabled = true;
    const request = async data => {
        const response = await fetch('/layi/workbench/manager', {method: 'POST', mode: 'same-origin', redirect: 'error',
            body: new URLSearchParams({binding, csrf_token: csrf, ...data}), cache: 'no-store'});
        if (!response.ok) throw new Error();
        return response.json();
    };
    function clearResult() {
        clearTimeout(timer);
        sequence++;
        answer.textContent = '';
        result.replaceChildren();
        preview.hidden = refresh.hidden = true;
        proposal = null;
    }
    async function observe(id) {
        if (!id || sending || retry) return;
        clearTimeout(timer);
        task = id;
        const current = ++sequence;
        try {
            const data = await request({action: 'progress', taskId: id});
            if (sequence !== current) return;
            if (data.taskId !== id || typeof data.status !== 'string') throw new Error();
            status.textContent = `Task · ${data.status.replaceAll('_', ' ')}`;
            answer.textContent = data.reply || 'No worker reply yet.';
            result.replaceChildren();
            if (base && /^[a-f0-9-]{36}$/.test(id)) {
                const link = make('a', 'Open task and reply');
                link.href = `${base}/issues/${id}`;
                link.target = '_blank';
                link.rel = 'noopener noreferrer';
                result.append(link);
            }
            proposal = null;
            if (data.reply && document.getElementById('layi-editor')) {
                try {
                    const parsed = JSON.parse(data.reply);
                    if (Array.isArray(parsed) && parsed.length && parsed.every(key => labels.has(key)) && new Set(parsed).size === parsed.length) proposal = parsed;
                } catch { /* Ordinary replies are plain text. */ }
            }
            preview.hidden = !proposal;
            refresh.hidden = false;
            if (!['done', 'cancelled', 'blocked', 'in_review'].includes(data.status)) {
                timer = setTimeout(() => { if (drawer.open && !document.hidden) observe(id); }, 10000);
            }
        } catch {
            if (sequence !== current) return;
            clearResult();
            status.textContent = 'Activity unavailable. Refresh to recheck current access.';
            refresh.hidden = false;
        }
    }
    async function roster() {
        if (loading || sending || retry) return;
        loading = true;
        rosterReady = false;
        send.disabled = controls.disabled = true;
        try {
            const data = await request({action: 'roster'});
            const previousWorker = worker.value, previousGoal = goal.value;
            worker.replaceChildren(new Option('Choose a worker', ''));
            goal.replaceChildren(new Option('Choose a goal', ''));
            const eligible = data.workers.filter(item => item.canAsk === true);
            for (const item of eligible) worker.add(new Option(`${item.name}${item.manager ? ' · Chief of Staff' : ''}`, item.id));
            for (const item of data.goals) goal.add(new Option(item.title, item.id));
            worker.value = previousWorker || eligible.find(item => item.manager)?.id || '';
            goal.value = previousGoal;
            history.replaceChildren();
            recent?.replaceChildren();
            if (empty) empty.hidden = Boolean(data.recent?.length);
            for (const item of data.recent ?? []) {
                const label = `${item.title} · ${item.status.replaceAll('_', ' ')}`;
                const show = () => {
                    if (retry || sending) return;
                    drawer.open = true;
                    clearResult();
                    observe(item.taskId);
                    heading.focus();
                };
                history.append(button(label, show));
                recent?.append(button(label, show));
            }
            rosterReady = true;
            controls.disabled = send.disabled = !eligible.length || !data.goals.length;
            if (!task) status.textContent = !data.workers.length ? 'No eligible workers assigned.' : !eligible.length ? 'You need permission to create and assign tasks.' : !data.goals.length ? 'An active company goal is required.' : '';
        } catch {
            history.replaceChildren();
            recent?.replaceChildren(make('p', 'Task updates are unavailable.'));
            if (empty) empty.hidden = true;
            worker.replaceChildren();
            goal.replaceChildren();
            clearResult();
            task = null;
            status.textContent = 'Worker access unavailable. Refresh to try again.';
        } finally { loading = false; }
    }
    function target(id) {
        if (sending || retry || (id !== widget && question.value.trim())) {
            status.textContent = 'Finish or clear your current question before switching topics.';
            return;
        }
        widget = id;
        topic.textContent = id === 'layout' ? 'Design a dashboard · preview only' : labels.get(id) || 'App question';
    }
    target(widget);
    if (recent) {
        roster();
        // Observing the activity card must not interrupt a draft or start work.
        setInterval(() => {
            if (!document.hidden && !drawer.open && !question.value && recent.getClientRects().length) roster();
        }, 30000);
    }
    document.addEventListener('layi:ask', event => {
        const id = event.detail?.widget;
        if (id !== 'layout' && !labels.has(id)) return;
        target(id);
        drawer.open = true;
        heading.focus();
        if (!rosterReady) roster();
    });
    drawer.ontoggle = () => {
        if (!drawer.open) clearTimeout(timer);
        else if (!rosterReady) roster();
        else if (task) observe(task);
    };
    document.addEventListener('visibilitychange', () => {
        if (document.hidden) clearTimeout(timer);
        else if (drawer.open && task) observe(task);
    });
    form.onsubmit = async event => {
        event.preventDefault();
        if (loading || sending || !rosterReady || (!retry && (!worker.value || !goal.value || !question.value.trim()))) return;
        sending = true;
        clearResult();
        task = null;
        retry ??= {action: 'ask', requestId: crypto.randomUUID(), widget, question: question.value.trim(), workerId: worker.value, goalId: goal.value};
        controls.disabled = send.disabled = true;
        status.textContent = 'Submitting question…';
        reload.disabled = true;
        try {
            const receipt = await request(retry);
            if (!receipt.taskId) throw new Error();
            task = receipt.taskId;
            retry = null;
            question.value = '';
            send.textContent = 'Send question';
            controls.disabled = reload.disabled = false;
        } catch {
            status.textContent = 'Submission unconfirmed. Retry only this same question.';
            send.textContent = 'Retry same question';
        } finally { sending = send.disabled = false; }
        if (task) observe(task);
    };
})();
