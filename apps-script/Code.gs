/**
 * IPO Pulse Sync: a Google Apps Script web app that lets the dashboard's Sync button
 * start the scraper workflow on GitHub, for the owner only. It starts at most one
 * scrape every 5 minutes and otherwise joins the run already going.
 *
 *   GET <exec url>?action=sync              -> { startedAt, joined }
 *   GET <exec url>?action=status&since=<ms> -> { found, status, conclusion }
 *
 * It authenticates as the private "IPO Pulse Sync" GitHub App, whose only permission
 * is Actions: write on Dilli9690/Ipo. The app id and key live in Script Properties
 * (APP_ID, PRIVATE_KEY in PKCS#8 PEM form), never in the web page.
 *
 * Deploy: Deploy > New deployment > Web app, Execute as: Me, Who has access: Only myself.
 * The dashboard opens ?action=sync in a small window (your Google sign-in rides along)
 * and watches the public GitHub run list itself, so only the owner can start a scrape.
 */
const REPO = 'Dilli9690/Ipo';
const WORKFLOW = 'update_ipo_data.yml';
const COOLDOWN_MS = 5 * 60 * 1000;

function doGet(e) {
  const p = (e && e.parameter) || {};
  let out;
  try {
    if (p.action === 'sync') out = startSync_();
    else if (p.action === 'status') out = runStatus_(Number(p.since) || 0);
    else out = { ok: true, service: 'IPO Pulse Sync' };
  } catch (err) {
    out = { error: String((err && err.message) || err) };
  }
  return ContentService.createTextOutput(JSON.stringify(out)).setMimeType(ContentService.MimeType.JSON);
}

// Start a scrape, or join the latest one if it is still running or began under 5 minutes ago.
function startSync_() {
  const lock = LockService.getScriptLock();
  lock.waitLock(20000);
  try {
    const latest = latestRun_();
    if (latest) {
      const created = Date.parse(latest.created_at);
      if (latest.status !== 'completed' || Date.now() - created < COOLDOWN_MS) {
        return { startedAt: created - 1000, joined: true };
      }
    }
    const startedAt = Date.now() - 5000; // allow for clock skew against GitHub
    github_('POST', '/repos/' + REPO + '/actions/workflows/' + WORKFLOW + '/dispatches', { ref: 'main' });
    return { startedAt: startedAt, joined: false };
  } finally {
    lock.releaseLock();
  }
}

function runStatus_(since) {
  const cache = CacheService.getScriptCache();
  const key = 'status:' + since;
  const hit = cache.get(key);
  if (hit) return JSON.parse(hit);
  const runs = github_('GET', '/repos/' + REPO + '/actions/workflows/' + WORKFLOW + '/runs?per_page=5').workflow_runs || [];
  const run = runs.filter(function (r) { return Date.parse(r.created_at) >= since; }).pop();
  const out = run ? { found: true, status: run.status, conclusion: run.conclusion } : { found: false };
  cache.put(key, JSON.stringify(out), 3);
  return out;
}

function latestRun_() {
  const runs = github_('GET', '/repos/' + REPO + '/actions/workflows/' + WORKFLOW + '/runs?per_page=1').workflow_runs || [];
  return runs[0] || null;
}

function github_(method, path, body, token) {
  const res = UrlFetchApp.fetch('https://api.github.com' + path, {
    method: method.toLowerCase(),
    headers: {
      Authorization: 'Bearer ' + (token || installationToken_()),
      Accept: 'application/vnd.github+json',
      'X-GitHub-Api-Version': '2022-11-28',
    },
    contentType: 'application/json',
    payload: body ? JSON.stringify(body) : undefined,
    muteHttpExceptions: true,
  });
  const code = res.getResponseCode();
  const text = res.getContentText();
  if (code >= 300) throw new Error('GitHub ' + code + ': ' + text.slice(0, 200));
  return text ? JSON.parse(text) : {};
}

// Installation tokens last an hour; keep one for 50 minutes.
function installationToken_() {
  const cache = CacheService.getScriptCache();
  const hit = cache.get('installation_token');
  if (hit) return hit;
  const jwt = appJwt_();
  const inst = github_('GET', '/repos/' + REPO + '/installation', null, jwt);
  const tok = github_('POST', '/app/installations/' + inst.id + '/access_tokens', {}, jwt).token;
  cache.put('installation_token', tok, 50 * 60);
  return tok;
}

function appJwt_() {
  const props = PropertiesService.getScriptProperties();
  const appId = props.getProperty('APP_ID');
  const pem = props.getProperty('PRIVATE_KEY');
  if (!appId || !pem) throw new Error('Sync server is not set up yet (APP_ID / PRIVATE_KEY missing)');
  const now = Math.floor(Date.now() / 1000);
  const enc = function (o) { return Utilities.base64EncodeWebSafe(JSON.stringify(o)).replace(/=+$/, ''); };
  const data = enc({ alg: 'RS256', typ: 'JWT' }) + '.' + enc({ iat: now - 60, exp: now + 540, iss: appId });
  const sig = Utilities.base64EncodeWebSafe(Utilities.computeRsaSha256Signature(data, pem)).replace(/=+$/, '');
  return data + '.' + sig;
}

/** One-time setup, run from the editor. Fill in the two values, run it, then clear them. */
function setup() {
  PropertiesService.getScriptProperties().setProperties({
    APP_ID: '__APP_ID__',
    PRIVATE_KEY: `__PRIVATE_KEY__`,
  });
  Logger.log('Saved. Test: ' + JSON.stringify(latestRun_() && { latest: 'ok' }));
}
