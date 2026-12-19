// SPDX-License-Identifier: LGPL-3.0-or-later
const test = require('node:test');
const assert = require('node:assert/strict');
const {chromium} = require(require.resolve('@playwright/test', {paths: [`${__dirname}/../../../../paperclip`]}));
const { randomUUID } = require('node:crypto');
const binding = randomUUID(), taskId = randomUUID(), goalId = randomUUID(), workerId = randomUUID();

test('a new app reuses both scripts, watches a recent task and does not dispatch on read', async t => {
    const browser = await chromium.launch({channel: 'chrome'});
    t.after(() => browser.close());
    const page = await browser.newPage();
    page.setDefaultTimeout(4000);
    await page.clock.install();
    const calls = [];
    await page.route('**/*', route => {
        const req = route.request();
        if (req.isNavigationRequest()) return route.fulfill({contentType: 'text/html', body: `
          <aside id="layi-manager" data-csrf="test" data-binding="${binding}" data-base="https://desk.test/SPA"></aside>
          <aside id="layi-dashboard" data-csrf="test" data-binding="${binding}" data-service="example">
            <div id="layi-editor"></div><div id="layi-widgets"><div data-widget="activity" data-label="Activity"><div id="layi-recent"></div></div></div>
          </aside><section data-widget="new_metric" data-label="New metric">42</section>`});
        if (req.url().endsWith('/layout')) {
            assert.equal(req.method(), 'GET');
            const initial = {revision: 0, widgets:null, history:[]};
            return route.fulfill({json:{personal:initial,team:initial,canPublish:false,binding,service:'example'}});
        }
        const data = Object.fromEntries(new URLSearchParams(req.postData()));
        calls.push(data.action);
        if (data.action === 'roster') return route.fulfill({json:{workers:[{id:workerId,name:'Unavailable',manager:true,canAsk:false}],
            recent:[{taskId,status:'in_progress',title:'Weekly report'}],goals:[{id:goalId,title:'Bookings'}]}});
        assert.equal(data.taskId,taskId);
        const done = calls.filter(action=>action==='progress').length > 1;
        return route.fulfill({json:{taskId,status:done?'done':'in_progress',reply:done?'["new_metric"]':null}});
    });
    await page.goto('https://app.test/');
    for (const script of ['manager','layout']) await page.addScriptTag({path:`${__dirname}/../static/src/${script}.js`});
    await page.getByRole('button',{name:'Ask worker about New metric'}).click();
    await page.getByText('You need permission to create and assign tasks.').waitFor();
    assert.ok(await page.getByRole('button',{name:'Send question'}).isDisabled());
    await page.locator('#layi-recent button').click();
    await page.getByText('No worker reply yet.').waitFor();
    await page.clock.fastForward(11000);
    await page.getByRole('button',{name:'Preview layout'}).click();
    await page.getByText('Worker layout preview only.', {exact:false}).waitFor();
    assert.ok(await page.locator('[data-widget=activity]').isHidden());
    assert.deepEqual(calls,['roster','progress','progress']);
});

test('clicks only preview; explicit ask is retry-safe; progress never saves a proposal', async t => {
    const browser = await chromium.launch({channel: 'chrome'});
    t.after(() => browser.close());
    const page = await browser.newPage();
    page.setDefaultTimeout(4000);
    const calls = [];
    await page.route('**/*', route => {
        const req = route.request();
        if (req.isNavigationRequest()) return route.fulfill({contentType: 'text/html', body: `<div id="layi-manager" data-csrf="test" data-binding="${binding}" data-base="https://desk.test/SPA"></div><div id="layi-editor"></div><section data-widget="goals" data-label="Company goals"></section>`});
        assert.equal(new URL(req.url()).pathname, '/layi/workbench/manager');
        const form = Object.fromEntries(new URLSearchParams(req.postData()));
        assert.equal(form.binding, binding);
        calls.push(form);
        if (form.action === 'roster') return route.fulfill({json: {workers: [{id: workerId, name: 'Manager', manager: true, canAsk: true}], goals: [{id: goalId, title: 'Bookings'}]}});
        if (form.action === 'ask') {
            if (calls.filter(c => c.action === 'ask').length === 1) return route.abort();
            return route.fulfill({json: {taskId, status:'todo'}});
        }
        return route.fulfill({json: {taskId, status:'done', reply:'["goals"]'}});
    });
    await page.goto('https://app.test/');
    await page.evaluate(() => document.addEventListener('layi:proposal', e => window.proposal = e.detail.widgets));
    await page.addScriptTag({path: `${__dirname}/../static/src/manager.js`});
    await page.evaluate(() => document.dispatchEvent(new CustomEvent('layi:ask', {detail:{widget:'layout'}})));
    await page.locator('#layi-manager select[name=goalId]').selectOption(goalId);
    await page.locator('#layi-manager textarea').fill('Focus on goals');
    assert.deepEqual(calls.map(c=>c.action), ['roster']);
    await page.getByRole('button',{name:'Send question'}).click();
    await page.getByRole('button',{name:'Retry same question'}).click();
    await page.getByRole('button',{name:'Preview layout'}).waitFor();
    assert.deepEqual(calls[1], calls[2]);
    assert.equal(calls[1].workerId, workerId);
    assert.equal(calls[1].widget, 'layout');
    assert.equal(await page.evaluate(() => window.proposal), undefined);
    await page.getByRole('button',{name:'Preview layout'}).click();
    assert.deepEqual(await page.evaluate(() => window.proposal), ['goals']);
    assert.deepEqual(calls.map(c=>c.action), ['roster','ask','ask','progress']);
});
