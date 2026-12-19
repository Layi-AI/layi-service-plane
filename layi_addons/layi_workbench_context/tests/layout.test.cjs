// SPDX-License-Identifier: LGPL-3.0-or-later
// node --test tests/layout.test.cjs (Playwright and Chrome; no live Odoo required)
const test = require('node:test');
const assert = require('node:assert/strict');
const { chromium } = require(require.resolve('@playwright/test', { paths: [__dirname, `${__dirname}/../../../../paperclip`] }));
const binding = '12345678-1234-4321-8321-123456789abc';
const snapshot = {
    binding, service: 'example', canPublish: true,
    personal: {revision: 2, widgets: null, history: [{revision: 1, widgets: ['goals']}]},
    team: {revision: 4, widgets: ['pipeline', 'budget', 'goals'], history: []},
};
let browser;
test.before(async () => { browser = await chromium.launch({channel: 'chrome'}); });
test.after(async () => browser?.close());

async function mount(t, data = snapshot, status = 200) {
    const page = await browser.newPage({viewport: {width: 375, height: 810}});
    t.after(() => page.close());
    page.setDefaultTimeout(3000);
    const calls = [];
    await page.route('**/*', async route => {
        const request = route.request();
        if (request.isNavigationRequest()) return route.fulfill({contentType: 'text/html', body: `
          <main id="layi-dashboard" data-service="example" data-binding="${binding}" data-csrf="token">
            <div id="layi-editor"></div><div id="layi-widgets"><p>Keep me</p>
            <section data-widget="goals" data-label="Goals">Goal</section></div></main>
          <aside><section data-widget="pipeline" data-label="Open deals">Deals</section>Other content</aside>`});
        const url = new URL(request.url());
        const form = Object.fromEntries(new URLSearchParams(request.postData()));
        calls.push([request.method(), url.pathname, url.searchParams.get('binding'), form]);
        if (request.method() === 'GET') return route.fulfill({json: data});
        const layout = data[form.scope];
        const widgets = form.action === 'restore' ? layout.history[0].widgets : JSON.parse(form.widgets || 'null');
        return route.fulfill({status, json: {...data, [form.scope]: {...layout, revision: layout.revision + 1, widgets}}});
    });
    await page.goto('https://workbench.test/');
    await page.evaluate(() => {
        window.asked = [];
        document.addEventListener('layi:ask', e => window.asked.push(e.detail));
    });
    await page.addStyleTag({path: `${__dirname}/../static/src/layout.css`});
    await page.addScriptTag({path: `${__dirname}/../static/src/layout.js`});
    const button = name => page.getByRole('button', {name, exact: true});
    const order = () => page.locator('#layi-widgets [data-widget]:visible').evaluateAll(nodes => nodes.map(n => n.dataset.widget));
    const propose = widgets => page.evaluate(widgets => document.dispatchEvent(new CustomEvent('layi:proposal', {detail: {widgets}})), widgets);
    return {page, calls, button, order, propose};
}

test('inherits team, gathers widgets without deleting content, saves keyboard edits including unavailable IDs', async t => {
    const {page, calls, button, order} = await mount(t);
    await button('Edit personal').click();
    assert.deepEqual(await order(), ['pipeline', 'goals']);
    assert.equal(await page.locator('aside').innerText(), 'Other content');
    assert.equal(await page.locator('#layi-widgets p').innerText(), 'Keep me');
    await button('Move Goals up').press('Enter');
    await button('Move Goals up').press('Enter');
    await page.getByRole('checkbox', {name: /Open deals/}).uncheck();
    assert.deepEqual(await order(), ['goals']);
    assert.deepEqual(calls, [['GET', '/layi/workbench/layout', null, {}]]);
    await button('Save personal').click();
    await page.getByText(/revision 3/i).first().waitFor();
    assert.deepEqual(calls[1][3], {binding, csrf_token: 'token', action: 'save', scope: 'personal', revision: '2', widgets: '["goals","budget"]'});
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true);
});

test('worker asks are explicit; proposals and pasted JSON only preview known, unique IDs', async t => {
    const {page, calls, button, propose, order} = await mount(t, {...snapshot, canPublish: false});
    await button('Ask worker to design').click();
    await page.locator('[data-widget="pipeline"] button').click();
    assert.deepEqual(await page.evaluate(() => window.asked), [{widget: 'layout'}, {widget: 'pipeline'}]);
    assert.equal(await button('Edit team').count(), 0);
    await propose(['goals']);
    assert.deepEqual(await order(), ['goals']);
    for (const value of ['bad', '{"widgets":[]}', '["goals","goals"]', '["delivery"]', '[["pipeline"]]']) {
        await page.locator('#layi-editor textarea').fill(value);
        await button('Preview JSON').click();
        assert.deepEqual(await order(), ['goals']);
    }
    await page.locator('#layi-editor textarea').fill('["pipeline"]');
    await button('Preview JSON').click();
    assert.deepEqual(await order(), ['pipeline']);
    await button('Cancel').click();
    assert.deepEqual(await order(), ['pipeline', 'goals']);
    assert.equal(calls.length, 1);
});

test('team drag previews until explicit publish; conflict retains draft without retry', async t => {
    const {page, calls, button, order} = await mount(t, snapshot, 409);
    await button('Edit team').click();
    const rows = page.locator('#layi-editor [draggable=true]');
    await rows.last().dragTo(rows.first());
    assert.deepEqual(await order(), ['goals', 'pipeline']);
    assert.equal(calls.length, 1);
    await button('Publish team').click();
    await page.getByText(/conflict/i).first().waitFor();
    assert.deepEqual(await order(), ['goals', 'pipeline']);
    assert.equal(calls.length, 2);
    assert.equal(calls[1][3].scope, 'team');
    assert.equal(calls[1][3].revision, '4');
});

for (const [name, action] of [['Restore revision 1', 'restore'], ['Reset to team', 'reset']]) {
    test(`${action} posts current personal revision only on request`, async t => {
        const {button, calls, page} = await mount(t, {...snapshot, personal: {...snapshot.personal, widgets: ['pipeline']}});
        await button('Edit personal').click();
        assert.equal(calls.length, 1);
        await page.getByText('Personal history and reset').click();
        await button(name).click();
        await page.getByText(/revision 3/i).first().waitFor();
        assert.equal(calls[1][3].action, action);
        assert.equal(calls[1][3].revision, '2');
        assert.equal(calls[1][3].restore_revision, action === 'restore' ? '1' : undefined);
    });
}

test('wrong service leaves server-rendered DOM intact', async t => {
    const {page, calls, order} = await mount(t, {...snapshot, service: 'other'});
    await page.getByText(/unavailable/i).waitFor();
    assert.deepEqual(await order(), ['goals']);
    assert.equal(await page.locator('aside [data-widget]').count(), 1);
    assert.equal(calls.length, 1);
});
