/**
 * GYM OS – Google Form / Google Sheet companion script (one copy per gym).
 *
 * What it does
 *   1. setupSpreadsheet()   creates the 5 mirror tabs with the exact header rows GYM OS writes (never touches data rows).
 *   2. onFormSubmit(e)      forwards each Google Form response to GYM OS (via the n8n "New Member Registration" webhook,
 *                           or straight to GYM OS if no webhook is configured). GYM OS validates, creates the member,
 *                           generates the member ID, computes the expiry and queues the welcome message.
 *                           Re-delivery of the same response is harmless: GYM OS de-duplicates on the response id.
 *   3. refreshPlanChoices() keeps the form's "Membership plan" dropdown equal to your active plans.
 *   4. installTrigger()     installs the form-submit trigger (run once).
 *
 * Secrets live ONLY in Project Settings -> Script properties. Nothing sensitive is written in this file:
 *   GYMOS_INTAKE_KEY         the per-gym intake key shown once in GYM OS -> Settings -> Integrations
 *   GYMOS_WEBHOOK_URL        n8n production webhook URL ending in /webhook/gymos/intake   (preferred)
 *   GYMOS_WEBHOOK_HEADER     header name configured in the n8n "GYM OS Webhook Secret" credential (e.g. X-GymOS-Webhook-Secret)
 *   GYMOS_WEBHOOK_SECRET     value of that credential
 *   GYMOS_BASE_URL           only if you skip n8n: https://your-gymos-host   (then the intake endpoint is called directly)
 *   FORM_ID                  optional: id of the form to keep in sync (defaults to the form this script is bound to)
 */

var SHEETS = {
  'Members': ['Member Code', 'Name', 'Phone', 'Plan', 'Joining Date', 'Start Date', 'Expiry Date', 'Status', 'Days Left',
              'Total Fee', 'Paid', 'Balance', 'Payment Status', 'WhatsApp Opt-in', 'Source', 'Registered At'],
  'Payments': ['Payment ID', 'Date', 'Member Code', 'Member', 'Amount', 'Method', 'Purpose', 'Reference', 'Voided', 'Recorded At'],
  'Membership Plans': ['Plan', 'Duration', 'Price', 'Active', 'Description'],
  'Automation Logs': ['ID', 'Created At', 'Kind', 'Member Code', 'Recipient', 'Status', 'Mode', 'Provider Status', 'Attempts', 'Error'],
  'Configuration': ['Setting', 'Value']
};
var INTAKE_LOG = 'Form Intake Log';       // local to this spreadsheet, not overwritten by the mirror
var TEXT_COLUMNS = { 'Members': ['Phone'], 'Automation Logs': ['Recipient'] };
var QUESTION = {                           // form question titles (rename here if you rename them in the form)
  name: 'Full name', phone: 'WhatsApp number', plan: 'Membership plan',
  joining: 'Joining date', paid: 'Amount paid', optin: 'WhatsApp reminders'
};
var MAX_TRIES = 4;

/** Run once from the editor. Safe to re-run: existing tabs keep their data; only the header row is (re)written. */
function setupSpreadsheet() {
  var ss = SpreadsheetApp.getActiveSpreadsheet();
  Object.keys(SHEETS).forEach(function (name) {
    var sh = ss.getSheetByName(name) || ss.insertSheet(name);
    var headers = SHEETS[name];
    sh.getRange(1, 1, 1, headers.length).setValues([headers]).setFontWeight('bold').setBackground('#e6f2ef');
    sh.setFrozenRows(1);
    (TEXT_COLUMNS[name] || []).forEach(function (h) {
      sh.getRange(2, headers.indexOf(h) + 1, Math.max(sh.getMaxRows() - 1, 1), 1).setNumberFormat('@');
    });
  });
  var log = ss.getSheetByName(INTAKE_LOG) || ss.insertSheet(INTAKE_LOG);
  log.getRange(1, 1, 1, 5).setValues([['Time', 'Response ID', 'Result', 'Member Code', 'Detail']]).setFontWeight('bold');
  log.setFrozenRows(1);
  var blank = ss.getSheetByName('Sheet1');
  if (blank && blank.getLastRow() === 0 && ss.getSheets().length > 1) ss.deleteSheet(blank);
  SpreadsheetApp.getUi && safeAlert_('GYM OS tabs are ready. Next: run installTrigger().');
}

/** Run once after setting the script properties. */
function installTrigger() {
  var form = getForm_();
  ScriptApp.getProjectTriggers().forEach(function (t) {
    if (t.getHandlerFunction() === 'onFormSubmit') ScriptApp.deleteTrigger(t);
  });
  ScriptApp.newTrigger('onFormSubmit').forForm(form).onFormSubmit().create();
  Logger.log('Trigger installed for form: ' + form.getTitle());
}

/** Checks the configuration without creating a member. Run after setting the script properties. */
function testConnection() {
  var res = post_({ ping: true });
  Logger.log('HTTP ' + res.code + ' ' + res.body);
  safeAlert_(res.code >= 200 && res.code < 300 ? 'Connection OK (' + res.code + ').' : 'Connection failed (' + res.code + '): ' + res.body.slice(0, 200));
}

function onFormSubmit(e) {
  var response = e && e.response;
  if (!response) { logIntake_('', 'error', '', 'No form response in the event (run installTrigger and submit the real form).'); return; }
  var payload = buildPayload_(response);
  var attempt = 0, res;
  while (attempt < MAX_TRIES) {
    attempt++;
    res = post_(payload);
    if (res.code >= 200 && res.code < 300) break;
    if (res.code >= 400 && res.code < 500 && res.code !== 408 && res.code !== 429) break;   // permanent: do not retry
    Utilities.sleep(1000 * Math.pow(2, attempt));                                           // 2s, 4s, 8s
  }
  var data = parse_(res.body);
  if (res.code >= 200 && res.code < 300) {
    logIntake_(payload.response_id, data.status || 'ok', data.member_code || '', data.status === 'duplicate' ? 'Already registered (not created twice).' : '');
  } else {
    logIntake_(payload.response_id, 'failed (' + res.code + ')', '', (data.error && data.error.message) || data.error || res.body.slice(0, 300));
    notifyOwner_(payload, res);
  }
}

function buildPayload_(response) {
  var by = {};
  response.getItemResponses().forEach(function (ir) { by[ir.getItem().getTitle().trim()] = ir.getResponse(); });
  var optin = by[QUESTION.optin];
  var payload = {
    response_id: response.getId(),
    submitted_at: response.getTimestamp().toISOString(),
    full_name: String(by[QUESTION.name] || '').trim(),
    phone: String(by[QUESTION.phone] || '').trim(),
    plan: String(by[QUESTION.plan] || '').trim()
  };
  if (by[QUESTION.joining]) payload.joining_date = String(by[QUESTION.joining]).trim();       // form date questions answer as yyyy-MM-dd
  if (by[QUESTION.paid] !== undefined && String(by[QUESTION.paid]).trim() !== '') payload.amount_paid = String(by[QUESTION.paid]).trim();
  if (optin !== undefined) payload.whatsapp_opt_in = !(Array.isArray(optin) ? optin.length === 0 : /^no/i.test(String(optin)));
  return payload;
}

function post_(payload) {
  var p = PropertiesService.getScriptProperties();
  var key = p.getProperty('GYMOS_INTAKE_KEY');
  if (!key) throw new Error('Script property GYMOS_INTAKE_KEY is not set.');
  var webhook = p.getProperty('GYMOS_WEBHOOK_URL');
  var headers = { 'X-Gym-Intake-Key': key };
  var url;
  if (webhook) {
    url = webhook;
    if (p.getProperty('GYMOS_WEBHOOK_HEADER') && p.getProperty('GYMOS_WEBHOOK_SECRET')) headers[p.getProperty('GYMOS_WEBHOOK_HEADER')] = p.getProperty('GYMOS_WEBHOOK_SECRET');
  } else if (p.getProperty('GYMOS_BASE_URL')) {
    url = p.getProperty('GYMOS_BASE_URL').replace(/\/+$/, '') + (payload.ping ? '/api/intake/ping' : '/api/intake/form');
  } else {
    throw new Error('Set GYMOS_WEBHOOK_URL (n8n) or GYMOS_BASE_URL (direct) in Script properties.');
  }
  var r = UrlFetchApp.fetch(url, { method: 'post', contentType: 'application/json', payload: JSON.stringify(payload), headers: headers, muteHttpExceptions: true });
  return { code: r.getResponseCode(), body: r.getContentText() };
}

function refreshPlanChoices() {
  var ss = SpreadsheetApp.getActiveSpreadsheet();
  var sh = ss.getSheetByName('Membership Plans');
  if (!sh || sh.getLastRow() < 2) throw new Error('Membership Plans tab is empty. Let the GYM OS Sheets mirror run first.');
  var rows = sh.getRange(2, 1, sh.getLastRow() - 1, 5).getValues();
  var names = rows.filter(function (r) { return String(r[3]).toLowerCase() === 'yes' && r[0]; }).map(function (r) { return String(r[0]); });
  if (!names.length) throw new Error('No active plans found.');
  var form = getForm_();
  var item = form.getItems(FormApp.ItemType.LIST).concat(form.getItems(FormApp.ItemType.MULTIPLE_CHOICE))
    .filter(function (i) { return i.getTitle().trim() === QUESTION.plan; })[0];
  if (!item) throw new Error('No dropdown / multiple-choice question titled "' + QUESTION.plan + '" in the form.');
  if (item.getType() === FormApp.ItemType.LIST) item.asListItem().setChoiceValues(names); else item.asMultipleChoiceItem().setChoiceValues(names);
  Logger.log('Plan choices updated: ' + names.join(', '));
}

// ---- helpers --------------------------------------------------------------------------------------------------
function getForm_() {
  var id = PropertiesService.getScriptProperties().getProperty('FORM_ID');
  if (id) return FormApp.openById(id);
  var f = FormApp.getActiveForm();
  if (!f) throw new Error('Open this script from the Google Form (Extensions -> Apps Script) or set FORM_ID.');
  return f;
}
function parse_(text) { try { return JSON.parse(text) || {}; } catch (x) { return {}; } }
function safeAlert_(msg) { try { SpreadsheetApp.getUi().alert(msg); } catch (x) { try { FormApp.getUi().alert(msg); } catch (y) { Logger.log(msg); } } }
function logIntake_(rid, result, code, detail) {
  try {
    var ss = SpreadsheetApp.getActiveSpreadsheet() || SpreadsheetApp.openById(PropertiesService.getScriptProperties().getProperty('SPREADSHEET_ID'));
    var sh = ss.getSheetByName(INTAKE_LOG) || ss.insertSheet(INTAKE_LOG);
    sh.appendRow([new Date(), rid, result, code, detail]);
  } catch (x) { Logger.log('log failed: ' + x); }
}
function notifyOwner_(payload, res) {
  var to = PropertiesService.getScriptProperties().getProperty('OWNER_EMAIL');
  if (!to) return;
  MailApp.sendEmail(to, 'GYM OS: a registration could not be saved',
    'A form response was not accepted (HTTP ' + res.code + '). The member was NOT created. Open the "' + INTAKE_LOG + '" tab for details, ' +
    'fix the problem and add the member from GYM OS -> Add member.\n\nResponse id: ' + payload.response_id);
}
