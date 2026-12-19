// SPDX-License-Identifier: LGPL-3.0-or-later
(() => {
    'use strict';
    const route = '/layi/workbench/layout';
    const revision = value => Number.isSafeInteger(value) && value >= 0;
    const validIds = ids => Array.isArray(ids) && ids.length > 0 && new Set(ids).size === ids.length &&
        ids.every(id => typeof id === 'string' && /^[a-z][a-z0-9_]*$/.test(id));
    const version = item => revision(item?.revision) && (item.widgets === null || validIds(item.widgets));
    const layout = item => version(item) && Array.isArray(item.history) && item.history.every(version);

    function element(tag, text, className) {
        const node = document.createElement(tag);
        if (text) node.textContent = text;
        if (className) node.className = className;
        return node;
    }

    function button(text, click, label) {
        const node = element('button', text);
        node.type = 'button';
        node.onclick = click;
        if (label) node.setAttribute('aria-label', label);
        return node;
    }

    function ask(widget) {
        document.dispatchEvent(new CustomEvent('layi:ask', {detail: {widget}}));
    }

    async function mount() {
        const root = document.getElementById('layi-dashboard');
        const editor = document.getElementById('layi-editor');
        const container = document.getElementById('layi-widgets');
        if (!root || !editor || !container) return;
        const {binding, service, csrf} = root.dataset;
        if (!binding || !service || !csrf) return;
        const controls = element('fieldset', '', 'layi-layout');
        controls.setAttribute('aria-label', 'Dashboard layout');
        const status = element('div');
        status.setAttribute('role', 'status');
        editor.append(controls, status);
        const widgets = new Map();
        let state, scope, order, selected, dragging, conflict = false;

        async function request(body) {
            // GET is session-scoped and rejects query parameters. Verify the binding on readback.
            const response = await fetch(route, {method: body ? 'POST' : 'GET', body,
                mode: 'same-origin', redirect: 'error', cache: 'no-store'});
            if (response.status === 409 || response.status === 412) conflict = true;
            if (!response.ok) throw new Error();
            const result = await response.json();
            if (result?.binding !== binding || result.service !== service ||
                typeof result.canPublish !== 'boolean' || !layout(result.personal) || !layout(result.team)) throw new Error();
            return result;
        }

        try {
            state = await request();
        } catch {
            status.textContent = 'Dashboard layout unavailable. Refresh to try again.';
            return;
        }
        for (const node of document.querySelectorAll('[data-widget]')) {
            const id = node.dataset.widget;
            widgets.set(id, node);
            node.append(button('Ask worker', () => ask(id), `Ask worker about ${label(id)}`));
        }
        const defaults = [...widgets.keys()];
        const ids = new Set(defaults);
        // The server may omit empty cards. Keep their IDs in the editor, not just the DOM order.
        function includeSavedIds() {
            for (const current of [state.personal, state.team]) {
                for (const entry of [current, ...current.history]) {
                    for (const id of entry.widgets ?? []) ids.add(id);
                }
            }
        }
        function label(id) {
            return widgets.get(id)?.dataset.label || id.replaceAll('_', ' ').replace(/^./, c => c.toUpperCase());
        }
        function effective(target) {
            const team = state.team.widgets ?? defaults;
            return target === 'team' ? team : state.personal.widgets ?? team;
        }
        function arrange(visible) {
            selected = new Set(visible);
            order = [...visible, ...[...ids].filter(id => !selected.has(id))];
        }
        function display() {
            for (const id of order) {
                const node = widgets.get(id);
                if (node) {
                    node.hidden = !selected.has(id);
                    container.append(node);
                }
            }
        }
        function show(message = '') {
            scope = null;
            includeSavedIds();
            arrange(effective('personal'));
            display();
            const source = state.personal.widgets !== null ? 'Personal' : state.team.widgets !== null ? 'Team' : 'Default';
            controls.replaceChildren(element('span', `${source} view · Personal revision ${state.personal.revision} · Team revision ${state.team.revision}`),
                button('Edit personal', () => edit('personal')));
            if (state.canPublish) controls.append(button('Edit team', () => edit('team')));
            controls.append(button('Ask worker to design', () => ask('layout')));
            status.textContent = message;
        }

        async function write(action, restoreRevision) {
            if (!scope || controls.disabled || conflict || (scope === 'team' && !state.canPublish)) return;
            const body = new URLSearchParams({binding, csrf_token: csrf, scope, action, revision: state[scope].revision});
            if (action === 'save') body.set('widgets', JSON.stringify(order.filter(id => selected.has(id))));
            if (action === 'restore') body.set('restore_revision', restoreRevision);
            controls.disabled = true;
            status.textContent = 'Updating layout…';
            try {
                const next = await request(body);
                if (next[scope].revision <= state[scope].revision) {
                    conflict = true;
                    throw new Error();
                }
                state = next;
                show(`${scope === 'team' ? 'Team' : 'Personal'} layout updated to revision ${state[scope].revision}.`);
            } catch {
                status.textContent = conflict ? 'Revision conflict. Refresh to review the latest layout before saving again.' :
                    'Could not confirm the layout update. Refresh to check the saved revision.';
            } finally {
                // A stale revision cannot safely be reused, even for reset or restore.
                controls.disabled = conflict;
                if (conflict) status.append(' ', button('Refresh dashboard', () => location.reload()));
            }
        }

        const list = element('ol');
        const save = button('Save personal', () => write('save'));
        function preview() {
            display();
            save.disabled = !selected.size || conflict;
            list.replaceChildren();
            order.forEach((id, index) => {
                const row = element('li');
                row.draggable = true;
                const check = element('input');
                check.type = 'checkbox';
                check.checked = selected.has(id);
                const name = element('label');
                name.append(check, ` ${label(id)} (${id})${widgets.has(id) ? '' : ' · unavailable'}`);
                check.onchange = () => {
                    if (check.checked) selected.add(id);
                    else selected.delete(id);
                    display();
                    save.disabled = !selected.size || conflict;
                    status.textContent = selected.size ? 'Preview only.' : 'Select at least one widget.';
                };
                function move(from, to, direction) {
                    if (controls.disabled || from === to) return;
                    const [moved] = order.splice(from, 1);
                    order.splice(to, 0, moved);
                    preview();
                    const target = list.children[to];
                    const focus = target.querySelector(`.${direction}`);
                    (focus && !focus.disabled ? focus : target.querySelector('input')).focus();
                    status.textContent = `${label(moved)} moved to position ${to + 1}. Preview only.`;
                }
                row.ondragstart = event => {
                    dragging = id;
                    event.dataTransfer.setData('text/plain', id);
                    event.dataTransfer.effectAllowed = 'move';
                };
                row.ondragend = () => { dragging = null; };
                row.ondragover = event => { if (dragging) event.preventDefault(); };
                row.ondrop = event => {
                    if (!dragging) return;
                    event.preventDefault();
                    move(order.indexOf(dragging), index, 'drop');
                    dragging = null;
                };
                row.append(name);
                for (const [direction, offset, icon] of [['up', -1, '↑'], ['down', 1, '↓']]) {
                    const control = button(icon, () => move(index, index + offset, direction), `Move ${label(id)} ${direction}`);
                    control.className = direction;
                    control.disabled = !order[index + offset];
                    row.append(control);
                }
                list.append(row);
            });
        }

        function propose(value) {
            if (controls.disabled) return;
            if (!validIds(value) || !value.every(id => ids.has(id))) {
                status.textContent = 'Use a non-empty JSON array of unique widget IDs from this dashboard.';
                return;
            }
            if (!scope) edit('personal');
            arrange(value);
            preview();
            status.textContent = 'Worker layout preview only. Review the selection before saving.';
        }
        function edit(target) {
            scope = target;
            arrange(effective(scope));
            const team = scope === 'team';
            const current = state[scope];
            const input = element('textarea');
            input.rows = 2;
            input.placeholder = JSON.stringify(effective(scope));
            const prompt = element('label', 'Worker JSON · ordered list of visible widget IDs');
            prompt.append(input);
            save.textContent = team ? 'Publish team' : 'Save personal';
            const heading = element('legend', `${team ? 'Team' : 'Personal'} preview · revision ${current.revision}`);
            controls.replaceChildren(heading, element('p', 'Drag or use the arrows to reorder. Check widgets to show them.'), list,
                save, button('Cancel', () => show()), button('Ask worker to design', () => ask('layout')), prompt,
                button('Preview JSON', () => {
                    let value;
                    try { value = JSON.parse(input.value); } catch { value = null; }
                    propose(value);
                }));
            const versions = element('details');
            versions.append(element('summary', team ? 'Team history and reset' : 'Personal history and reset'),
                button(team ? 'Reset to default' : 'Reset to team', () => write('reset')));
            for (const entry of current.history) {
                const item = element('div');
                item.append(button(`Restore revision ${entry.revision}`, () => write('restore', entry.revision)),
                    ` ${entry.widgets?.map(label).join(', ') ?? (team ? 'Default' : 'Inherit team')}`);
                versions.append(item);
            }
            controls.append(versions);
            status.textContent = team ? 'Publishing, restoring or resetting changes the team layout.' : 'Only your personal layout will change.';
            preview();
            list.querySelector('input')?.focus();
        }
        document.addEventListener('layi:proposal', event => propose(event.detail?.widgets));
        show();
    }
    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', mount, {once: true});
    else mount();
})();
