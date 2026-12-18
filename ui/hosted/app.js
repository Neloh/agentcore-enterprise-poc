// Wayfarer hosted UI. Plain JavaScript, no libraries.
// Sign-in: Cognito managed login, authorization code flow with PKCE and a state check.
// Tokens live in sessionStorage (cleared when the tab closes). All text is inserted with
// textContent, never innerHTML.
"use strict";
const $ = (id) => document.getElementById(id);
const store = window.sessionStorage;
let cfg;

const b64url = (bytes) => btoa(String.fromCharCode(...new Uint8Array(bytes))).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
const randomString = (n) => b64url(crypto.getRandomValues(new Uint8Array(n)));
async function sha256(s) { return crypto.subtle.digest("SHA-256", new TextEncoder().encode(s)); }

function claims(jwt) {  // display only; the API Gateway authorizer is what verifies the token
  try { return JSON.parse(atob(jwt.split(".")[1].replace(/-/g, "+").replace(/_/g, "/"))); } catch { return {}; }
}
function token() {
  const t = store.getItem("id_token"), exp = Number(store.getItem("expires_at") || 0);
  return t && Date.now() < exp - 30000 ? t : null;
}

async function signIn() {
  const verifier = randomString(48), state = randomString(16);
  store.setItem("pkce_verifier", verifier);
  store.setItem("oauth_state", state);
  const q = new URLSearchParams({
    response_type: "code", client_id: cfg.clientId, redirect_uri: cfg.redirectUri, scope: "openid email",
    code_challenge_method: "S256", code_challenge: b64url(await sha256(verifier)), state,
  });
  window.location.assign(`${cfg.cognitoDomain}/oauth2/authorize?${q}`);
}

async function finishSignIn(params) {
  const expected = store.getItem("oauth_state"), verifier = store.getItem("pkce_verifier");
  store.removeItem("oauth_state"); store.removeItem("pkce_verifier");
  history.replaceState(null, "", cfg.redirectUri);  // drop ?code from the address bar
  if (!expected || params.get("state") !== expected || !verifier) throw new Error("Sign-in could not be verified. Please try again.");
  const r = await fetch(`${cfg.cognitoDomain}/oauth2/token`, {
    method: "POST",
    headers: { "Content-Type": "application/x-www-form-urlencoded" },
    body: new URLSearchParams({ grant_type: "authorization_code", client_id: cfg.clientId, code: params.get("code"),
                                redirect_uri: cfg.redirectUri, code_verifier: verifier }),
  });
  if (!r.ok) throw new Error("Sign-in failed. Please try again.");
  const t = await r.json();
  store.setItem("id_token", t.id_token);
  store.setItem("expires_at", String(Date.now() + t.expires_in * 1000));
}

function signOut() {
  store.clear();
  const q = new URLSearchParams({ client_id: cfg.clientId, logout_uri: cfg.redirectUri });
  window.location.assign(`${cfg.cognitoDomain}/logout?${q}`);
}

function add(text, cls) {
  const div = document.createElement("div");
  div.className = `msg ${cls}`;
  div.textContent = String(text).trim();
  $("log").appendChild(div);
  $("log").scrollTop = $("log").scrollHeight;
}

const sessionId = store.getItem("chat_session") || (() => { const s = randomString(12).replace(/[^A-Za-z0-9_-]/g, ""); store.setItem("chat_session", s); return s; })();

async function send(text) {
  const t = token();
  if (!t) { add("Your sign-in has expired. Please sign in again.", "err"); setTimeout(signIn, 1500); return; }
  add(text, "user");
  $("msg").value = ""; $("send").disabled = true;
  const key = crypto.randomUUID();  // one key per message; a retry reuses it, so the turn cannot run twice
  try {
    for (let attempt = 0; attempt < 3; attempt++) {
      let r;
      try {
        r = await fetch(`${cfg.apiUrl}/v1/chat`, {
          method: "POST",
          headers: { "Content-Type": "application/json", Authorization: t, "Idempotency-Key": key },
          body: JSON.stringify({ message: text, session_id: sessionId }),
        });
      } catch { if (attempt < 2) { await new Promise((ok) => setTimeout(ok, 1000 * (attempt + 1))); continue; } throw new Error("Network problem. Please try again."); }
      if ([409, 429, 503].includes(r.status) && attempt < 2) {
        await new Promise((ok) => setTimeout(ok, 1000 * Number(r.headers.get("Retry-After") || attempt + 1)));
        continue;
      }
      const data = await r.json().catch(() => ({}));
      if (r.status === 401) { add("Your sign-in has expired. Please sign in again.", "err"); setTimeout(signIn, 1500); return; }
      if (!r.ok) throw new Error((data.error && data.error.message) || data.message || "Something went wrong. Please try again.");
      add(data.reply, "bot");
      return;
    }
    throw new Error("The assistant is busy. Please try again in a moment.");
  } catch (e) {
    add(e.message, "err");
  } finally {
    $("send").disabled = false;
  }
}

async function init() {
  cfg = await (await fetch("config.json", { cache: "no-store" })).json();
  $("env").textContent = cfg.envLabel;
  $("signin").addEventListener("click", signIn);
  $("signout").addEventListener("click", signOut);
  $("form").addEventListener("submit", (e) => { e.preventDefault(); if ($("msg").value.trim()) send($("msg").value); });
  const params = new URLSearchParams(window.location.search);
  try {
    if (params.get("code")) await finishSignIn(params);
  } catch (e) { add(e.message, "err"); }
  const t = token();
  $("signedout").hidden = !!t; $("chat").hidden = !t; $("signout").hidden = !t;
  if (t) {
    $("who").textContent = claims(t).email || "";
    add("Hello! I can help you find flights and resorts, compare options and prepare a booking. What are you planning?", "bot");
  }
}
init();
