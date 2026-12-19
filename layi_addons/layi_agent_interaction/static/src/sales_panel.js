// SPDX-License-Identifier: LGPL-3.0-or-later
(() => {
    const form = document.getElementById('sales-worker');
    if (!form) return;
    const find = selector => form.querySelector(selector);
    const status = find('[role=status]');
    const history = find('#sales-history');
    const refresh = find('[type=button]');
    const composer = find('fieldset');
    const workers = find('select');
    const prompt = find('textarea');
    let thread, pending, timer, watching;

    function watch() {
        if (document.hidden) {
            timer = setTimeout(watch, 10000);
            return;
        }
        return run(load);
    }
    const events = new Map();

    async function call(intent, values = {}) {
        const body = new URLSearchParams({csrf_token: find('[name=csrf_token]').value, intent, ...values});
        const response = await fetch(form.action, {method: 'POST', body, mode: 'same-origin', redirect: 'error'});
        if (!response.ok) throw new Error();
        return response.json();
    }

    function observe(state) {
        if (!thread || !thread.conversation_id || state.conversation_id !== thread.conversation_id ||
            state.agent_uid !== thread.agent_uid) throw new Error();
        for (const item of state.activities) {
            events.set(`activity-${item.seq}`, [item.seq, `${item.label}: ${item.summary}`]);
        }
        for (const {seq, content} of state.messages) {
            const message = typeof content === 'string' ? content : JSON.stringify(content);
            events.set(`message-${seq}`, [seq, message]);
        }
        history.textContent = [...events.values()].sort(([a], [b]) => a - b).map(([, value]) => value).join('\n\n');
        const execution = state.execution_state?.replaceAll('_', ' ') || 'execution status unavailable';
        status.textContent = [state.labels.worker_name, state.state, execution, state.summary].filter(Boolean).join(' · ');
        pending = state.pending_input;
        watching = !pending && ['queued', 'running'].includes(state.execution_state);
        composer.hidden = !pending;
        workers.disabled = workers.hidden = find('[for=sales-agent]').hidden = true;
        find('[for=sales-prompt]').textContent = 'Reply to the worker’s request';
        find('[type=submit]').textContent = 'Send reply';
    }

    async function load() {
        if (!thread) {
            const result = await call('catalog');
            thread = result.existing;
            if (!thread) {
                if (!result.workers.length) throw new Error();
                workers.value = '';
                workers.length = 0;
                workers.add(new Option('Choose a worker', ''));
                for (const worker of result.workers) {
                    workers.add(new Option([worker.worker_name, worker.worker_user_label].filter(Boolean).join(' — '), worker.agent_uid));
                }
                status.textContent = 'Choose a worker to start account research for this opportunity.';
                composer.hidden = false;
                return;
            }
        }
        observe(await call('history', thread));
        observe(await call('current', thread));
    }

    async function run(action) {
        if (refresh.disabled) return;
        clearTimeout(timer);
        watching = false;
        refresh.disabled = composer.disabled = true;
        status.textContent = 'Checking worker interaction…';
        try {
            await action();
            if (watching) timer = setTimeout(watch, 10000);
        } catch {
            composer.hidden = true;
            history.textContent = '';
            events.clear();
            pending = thread = null;
            status.textContent = 'Worker interaction unavailable. Refresh to check status before sending again.';
        } finally {
            refresh.hidden = refresh.disabled = composer.disabled = false;
        }
    }

    form.addEventListener('submit', event => {
        event.preventDefault();
        if (composer.hidden || composer.disabled) return;
        const question = prompt.value.trim();
        if (!question || new TextEncoder().encode(question).length > 4096) {
            status.textContent = 'Enter a question or reply of up to 4096 bytes.';
            return;
        }
        return run(async () => {
            if (thread) {
                observe(await call('send', {...thread, prompt: question, input_id: pending.id, generation: pending.generation}));
            } else {
                const agent_uid = workers.value;
                const opened = await call('open', {agent_uid, prompt: question});
                thread = {conversation_id: opened.conversation_id, agent_uid};
                observe(opened);
            }
            prompt.value = '';
        });
    });
    refresh.onclick = () => run(load);
    run(load);
})();
