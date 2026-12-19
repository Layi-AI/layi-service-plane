// SPDX-License-Identifier: LGPL-3.0-or-later
const test = require('node:test');
const assert = require('node:assert/strict');
const vm = require('node:vm');
const fs = require('node:fs');
const script = fs.readFileSync(`${__dirname}/../static/src/sales_panel.js`, 'utf8');

async function load(responses) {
    const nodes = {}, events = {}, requests = [], timers = new Set();
    const get = key => nodes[key] ??= { value: '', add() {}, hidden: true };
    const form = { action: '/layi/sales/7/worker', querySelector: get,
        addEventListener: (event, handler) => { events[event] = handler; } };
    get('[name=csrf_token]').value = 'fixture';
    vm.runInNewContext(script, {
        document: { getElementById: () => form }, URLSearchParams, TextEncoder, Option: class {},
        setTimeout: callback => { timers.add(callback); return callback; }, clearTimeout: callback => timers.delete(callback),
        fetch: async (url, {body}) => {
            requests.push([url, Object.fromEntries(body)]);
            return {ok: Boolean(responses[0]), json: async () => responses.shift()};
        },
    });
    await new Promise(resolve => setImmediate(resolve));
    return {get, requests, timers, submit: () => events.submit({preventDefault() {}})};
}

const ref = {agent_uid: 'worker', conversation_id: 'conversation'};
const state = {...ref, labels: {worker_name: 'Research'}, messages: [], activities: [], state: 'pending', execution_state: 'running'};

test('asks once, reloads owned history, replies only to observed input, renders text', async () => {
    const waiting = {...state, execution_state: 'waiting_on_user', pending_input: {id: 'question', generation: 2}};
    const {get, requests, submit} = await load([{workers: [{agent_uid: 'worker', worker_name: 'Research'}]},
        state, {...state, messages: [{content: '<b>Question</b>'}]}, waiting, state]);
    get('select').value = 'worker';
    get('textarea').value = 'Research this';
    await submit();
    assert.equal(requests[1][0], '/layi/sales/7/worker');
    assert.deepEqual(requests[1][1], {csrf_token: 'fixture', intent: 'open', agent_uid: 'worker', prompt: 'Research this'});
    await get('[type=button]').onclick();
    assert.match(get('#sales-history').textContent, /<b>Question<\/b>/);
    assert.equal(get('fieldset').hidden, false);
    get('textarea').value = 'Next week';
    await submit();
    assert.deepEqual(requests.at(-1)[1], {...ref, intent: 'send', csrf_token: 'fixture', input_id: 'question', generation: '2', prompt: 'Next week'});
    assert.equal(get('fieldset').hidden, true);
});

test('watches running work without dispatching and stops on a decision', async () => {
    const waiting = {...state, execution_state: 'waiting_on_user', pending_input: {id: 'decision', generation: 4}};
    const {timers, requests, get} = await load([{existing: ref}, state, state, state, waiting]);
    assert.equal(timers.size, 1);
    await [...timers][0]();
    assert.equal(timers.size, 0);
    assert.equal(get('fieldset').hidden, false);
    assert.deepEqual(requests.map(([, body]) => body.intent), ['catalog', 'history', 'current', 'history', 'current']);
});

test('empty worker catalog never enables the composer', async () => {
    const {get, requests} = await load([{workers: []}]);
    assert.equal(requests.length, 1);
    assert.equal(get('fieldset').hidden, true);
    assert.match(get('[role=status]').textContent, /unavailable/i);
});

test('existing thread never opens a new task, unavailable status hides reply', async () => {
    const {get, requests} = await load([{existing: ref}, state, null]);
    assert.deepEqual(requests.map(([, body]) => body.intent), ['catalog', 'history', 'current']);
    assert.match(get('[role=status]').textContent, /unavailable/i);
    assert.equal(get('fieldset').hidden, true);
});
