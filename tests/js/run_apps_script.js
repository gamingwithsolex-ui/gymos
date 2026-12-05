// Runs google/apps-script/Code.gs against mocked Google services and prints what it would send. No network.
// usage: node run_apps_script.js <Code.gs> <scenario.json>
const fs = require('fs');
const vm = require('vm');
const [codePath, scenarioPath] = process.argv.slice(2);
const sc = JSON.parse(fs.readFileSync(scenarioPath, 'utf8'));
const sent = [], logs = [], mails = [];
const props = sc.properties || {};
const responses = (sc.http_responses || [{ code: 201, body: '{"status":"created","member_code":"X-0001"}' }]).slice();
const sandbox = {
  console, Logger: { log: (m) => logs.push(String(m)) },
  Utilities: { sleep: () => {} },
  PropertiesService: { getScriptProperties: () => ({ getProperty: (k) => (k in props ? props[k] : null) }) },
  UrlFetchApp: { fetch: (url, opt) => {
    sent.push({ url, headers: opt.headers, payload: JSON.parse(opt.payload) });
    const r = responses.length > 1 ? responses.shift() : responses[0];
    return { getResponseCode: () => r.code, getContentText: () => r.body };
  } },
  MailApp: { sendEmail: (to, subject, body) => mails.push({ to, subject }) },
  SpreadsheetApp: { getActiveSpreadsheet: () => ({ getSheetByName: () => ({ appendRow: (r) => logs.push('ROW ' + JSON.stringify(r.slice(1))) }), insertSheet: () => ({ appendRow: () => {} }) }), getUi: () => { throw new Error('no ui'); } },
  FormApp: {},
};
vm.createContext(sandbox);
vm.runInContext(fs.readFileSync(codePath, 'utf8'), sandbox);
const item = (title, value) => ({ getItem: () => ({ getTitle: () => title }), getResponse: () => value });
const e = { response: { getId: () => sc.response_id, getTimestamp: () => new Date('2026-03-10T05:00:00Z'), getItemResponses: () => sc.answers.map(([t, v]) => item(t, v)) } };
if (sc.call === 'test') vm.runInContext('testConnection()', sandbox); else sandbox.onFormSubmit(e);
console.log(JSON.stringify({ sent, mails, logs }));
