/* Operator sign-in form, sign-out button, and the fixed sentence table for the licensing pages. */
(() => {
  "use strict";
  // Fixed sentences from design/contracts/ui-states.md. They reach the page only through textContent.
  const SENTENCES = Object.freeze({
    login_rejected: "The work email or password is wrong. Check both, then try again.",  // S1
    mfa_required: "This account needs a second-factor code. Enter the current code.",  // S2
    code_not_confirmed: "The code could not be confirmed. Enter the code again, or start sign-in again.",  // S3
    second_factor_limited: "Too many wrong codes. Wait 15 minutes, then start the sign-in again.",  // S4
    rate_limited: "Too many sign-in attempts. Wait 15 minutes, then try again.",  // S5
    cloud_rejected: "Mist did not accept the selected cloud. Choose the cloud for your organization, then try again.",  // S6
    csrf_expired: "The sign-in form expired. Reload the page, then sign in again.",  // S7
    transport_insecure: "Sign-in needs HTTPS. Open the portal over HTTPS, or from this computer at localhost.",  // S8
    session_expired: "Your session ended. Sign in again to continue.",  // S9
    session_not_found: "Your session ended. Sign in again to continue.",  // S9
    browser_identity_missing: "Sign-in needs a browser identity. Wait a moment, then try again.",  // Re-runs the handshake.
    browser_identity_conflict: "This browser holds a different sign-in identity. Close other copies of this portal, or clear this site's data, then reload the page.",  // Fail closed.
    identity_unavailable: "Sign-in is not available in this browser. Allow site storage, reload the page, then try again.",  // Storage failure.
    worker_unavailable: "Sign-in is not available right now. Wait one minute, then try again.",  // S10
    busy: "Sign-in is not available right now. Wait one minute, then try again.",  // S10
    timeout: "Sign-in is not available right now. Wait one minute, then try again.",  // S10
    worker_limit_exceeded: "Too many operator sessions are in use on this server. Wait a few minutes, then try again.",  // Capacity refusal, not an operator error.
    already_signed_in: "This browser already has a signed-in account. Sign out before signing in to another account.",  // Sign-out required; the first session is kept.
    cleanup_failed: "The server could not finish cleaning up, so no sign-in was completed. Wait one minute, then try again. If the problem continues, ask the portal administrator to check the server.",  // Sign-in cleanup refusal.
    sign_out_incomplete: "You are signed out in this browser, but the server could not finish cleaning up your session. If the problem continues, ask the portal administrator to check the server.",  // UI-only key for a logout cleanup failure.
    not_verified: "Mist could not confirm this account. Check the email, the password, and the cloud. If the problem continues, ask your Mist administrator.",  // S11
    grant_list_refused: "Mist refused the list of managed organizations for this account. Ask your Mist administrator to confirm the MSP grant, then reload the page.",  // S12
    profile_refused: "Mist refused the account profile. Sign in again. If the problem continues, ask your Mist administrator.",  // S13
    no_managed_organizations: "No managed organizations are granted to this account. Ask your Mist administrator for an MSP grant. (This is not an error.)",  // S14
    organization_not_granted: "One selected organization is not in this account's list. Reload the page and select again.",  // S16
    export_limit: "The export exceeds the server's data limit. No organization or license record was removed from the export.",  // S17 canonical text
    export_incomplete: "The export did not finish for every selected organization, so no file was written. Select fewer organizations, then export again.",  // S18
    handoff_too_large: "The result exceeds the server's transfer limit. No partial result is available. Ask the portal administrator for help.",
    upstream_error: "The export did not finish for every selected organization, so no file was written. Select fewer organizations, then export again.",  // S18
    discovery_required: "The organization list is not loaded. Reload the page.",  // S19
    file_unavailable: "This export file is not available in this browser. Export again.",  // S20
    shared_environment_unavailable: "The shared environment session is not set up on this server. Ask the portal administrator to check the environment settings.",  // S21
    logged_out: "You are signed out. Sign in again to see the organizations for your account.",  // S22
    job_in_progress: "An export is still running for your session. Wait for it to finish, then download the files.",  // S23
    job_deadline_exceeded: "The export took longer than 15 minutes, so it was stopped and no file was written. Select fewer organizations, then export again.",  // S24
    job_cancelled: "Your session ended. Sign in again to continue.",  // S9 for a cancelled job
  });
  const GENERIC_SENTENCE = "The request could not be completed. Wait one minute, then try again.";  // Used for every reason the table does not hold.
  const GENERIC_REASON = "unknown";  // Any value that is not a table key maps here.
  const SESSION_ENDED_EVENT = "misthelper:operator-session-ended";  // Pages dispatch this after a 401 from Mist-backed routes.
  const LOGIN_PATH = "/operator/login";  // Form-encoded sign-in endpoint.
  const LOGOUT_PATH = "/operator/logout";  // Sign-out endpoint.
  const SIGN_IN_PATH = "/operator/sign-in";  // Sign-in page that a sign-out opens.
  const HISTORY_PATH = "/license-history";  // Page that a successful sign-in opens.
  const ALLOWED_STATUS = Object.freeze({ transport_insecure: 403, csrf_expired: 400, worker_limit_exceeded: 503, cleanup_failed: 500, already_signed_in: 409, browser_identity_conflict: 409 });  // Reasons that map only with one HTTP status.
  const SIGN_OUT_INCOMPLETE = "sign_out_incomplete";  // UI-only key for a logout whose server cleanup failed.

  // Read the CSRF token that the portal places in the page head.
  function csrfToken() {
    return document.querySelector('meta[name="csrf-token"]')?.content ?? "";  // Empty when the meta tag is absent.
  }

  // Return the fixed sentence for a reason, or the generic sentence for any other value.
  function sentenceFor(reason) {
    return typeof reason === "string" && Object.hasOwn(SENTENCES, reason) ? SENTENCES[reason] : GENERIC_SENTENCE;  // Never echo server text.
  }

  // Parse a JSON body, and return null for an HTML page or an empty body.
  async function readJson(response) {
    try {
      return await response.json();  // A JSON reply carries a fixed reason.
    } catch (error) {
      return null;  // A non-JSON reply has no reason to show.
    }
  }

  // Find the account panel that the server rendered on the page.
  function accountPanel() {
    return document.querySelector('[data-testid="operator-account-panel"]');  // Single source of account state.
  }

  // Tell whether this page may read Mist now, from the state that the server rendered.
  function mayReadMist() {
    const panel = accountPanel();  // The panel holds mode and state.
    if (!panel) {
      return false;  // Without the panel, the page cannot prove that a session exists.
    }
    if (panel.dataset.mode === "shared_environment") {
      return panel.dataset.state === "shared";  // Shared mode reads through the server session.
    }
    return panel.dataset.state === "signed_in";  // Operator mode reads only after a sign-in.
  }

  // Show one fixed sentence in the panel, and move focus to it when the page needs an answer.
  function showSentence(reason, tone, moveFocus) {
    const element = document.getElementById("operator-sentence");  // The one sentence element.
    if (!element) {
      return;  // Without the element, the panel has no place for the text.
    }
    element.textContent = sentenceFor(reason);  // Text only, so no markup reaches the page.
    element.dataset.reason = reason;  // Keep the key for tests and for the first paint.
    element.dataset.tone = tone;  // Tone is error or info.
    element.setAttribute("role", tone === "error" ? "alert" : "status");  // Errors interrupt, information waits.
    element.hidden = false;  // Show the sentence.
    if (moveFocus) {
      element.focus();  // Put the focus on the sentence after a failure.
    }
  }

  // Hide the sentence element and clear its text.
  function hideSentence() {
    const element = document.getElementById("operator-sentence");  // The one sentence element.
    if (element) {
      element.textContent = "";  // Remove the old text.
      element.hidden = true;  // Hide the empty element.
    }
  }

  // Show the signed-in controls or the sign-in form, based on the panel state.
  function setPanelState(state) {
    const panel = accountPanel();  // The panel carries the state attribute.
    if (panel) {
      panel.dataset.state = state;  // Record the new state for the other page scripts.
    }
    document.querySelectorAll("[data-signed-in-only]").forEach((element) => {
      element.hidden = state !== "signed_in";  // Show the account line only when signed in.
    });
    const form = document.getElementById("operator-sign-in-form");  // The sign-in form, when rendered.
    if (form) {
      form.hidden = state === "signed_in";  // Hide the form while a session exists.
    }
    const challenge = state === "mfa_pending";
    document.querySelectorAll("[data-password-stage]").forEach((element) => {
      element.hidden = challenge;
    });
    const password = document.getElementById("operator-password");
    const code = document.getElementById("operator-two-factor");
    const codeField = document.getElementById("operator-code-field");
    if (password) {
      password.required = !challenge;
    }
    if (code && codeField) {
      code.required = challenge;
      codeField.hidden = !challenge;
    }
    const exportButton = document.querySelector('[data-testid="history-export-button"]');  // Mist-backed export control.
    if (exportButton && state !== "signed_in") {
      exportButton.disabled = true;  // No Mist-backed export without a session. The history script still checks mayReadMist.
    }
  }

  // Remove the password and the one-time code from the page.
  function clearSecrets() {
    const password = document.getElementById("operator-password");  // The password field.
    if (password) {
      password.value = "";  // Clear the secret so it does not stay in the DOM.
    }
    const code = document.getElementById("operator-two-factor");  // The optional second-factor field.
    if (code) {
      code.value = "";  // Clear the code so it does not stay in the DOM.
    }
  }

  // Disable the controls while a request runs, so a double click cannot send two requests.
  function setBusy(busy) {
    const submit = document.getElementById("operator-sign-in-submit");  // The submit button.
    if (submit) {
      submit.disabled = busy;  // Block a second submit while the request runs.
    }
    const signOut = document.getElementById("operator-sign-out-button");  // The sign-out button.
    if (signOut) {
      signOut.disabled = busy;  // Block sign-out while the request runs.
    }
  }

  // Build the form-encoded body, so secret fields never enter a URL.
  function buildLoginBody(form) {
    const data = new FormData(form);  // Read every field once, at submit time.
    const body = new URLSearchParams();  // Form-encoded body, as the server expects.
    const challenge = accountPanel()?.dataset.state === "mfa_pending";  // Ignore password-manager refills during a challenge.
    body.set("email", String(data.get("email") ?? "").trim());  // The work email.
    body.set("password", challenge ? "" : String(data.get("password") ?? ""));  // Send the password only in the first step.
    body.set("cloud", String(data.get("cloud") ?? ""));  // The selected Mist cloud host.
    const code = String(data.get("two_factor") ?? "").trim();  // The optional code, trimmed.
    if (code && challenge) {
      body.set("two_factor", code);  // A code is sent only for a pending challenge.
    }
    return body;  // Return the body to the caller.
  }

  // Map one HTTP reply to a fixed reason, and refuse any reason that does not fit its status.
  function classifyReply(status, payload) {
    if (payload === null) {
      return status === 400 ? "csrf_expired" : GENERIC_REASON;  // An HTML 400 comes from the CSRF check.
    }
    if (status === 200 && payload.ok === true) {
      return "ok";  // Authenticated.
    }
    const reason = payload.reason ?? payload.code;  // The portal CSRF middleware uses code.
    if (!Object.hasOwn(SENTENCES, reason)) {
      return GENERIC_REASON;  // Unknown reasons never reach the page.
    }
    const requiredStatus = ALLOWED_STATUS[reason];  // Only these two reasons need a status.
    if (requiredStatus !== undefined && requiredStatus !== status) {
      return GENERIC_REASON;  // A mismatched status is not the reason it claims.
    }
    return reason;  // The reason is fixed and fits its status.
  }

  // Send the sign-in body and return the classified reason, or the generic reason on a network failure.
  async function postLogin(body) {
    try {
      const response = await fetch(LOGIN_PATH, {
        method: "POST",
        credentials: "same-origin",  // Send cookies to this origin only.
        cache: "no-store",  // Never cache a sign-in reply.
        headers: {
          "Content-Type": "application/x-www-form-urlencoded",
          Accept: "application/json",
          "X-CSRFToken": csrfToken(),  // CSRF token from the page head.
        },
        body,
      });  // The request carries the secret fields in the body only.
      const payload = await readJson(response);  // Parse the reply without rendering it.
      return classifyReply(response.status, payload);  // Map the reply to a fixed reason.
    } catch (error) {
      return GENERIC_REASON;  // A network failure has no server reason.
    }
  }

  // Act on the classified sign-in reply.
  function handleOutcome(outcome) {
    if (outcome === "browser_identity_missing") {  // The cookie vanished after load, so the handshake runs again
      identityReady = false;  // Sign-in is disabled until the handshake succeeds
      initializeIdentity();  // Re-bind this browser to the shared identity
      showSentence(outcome, "error", true);  // Explain the wait, without asking for a reload
      return;
    }
    if (outcome === "ok") {
      window.location.assign(HISTORY_PATH);  // Open the history page with the new session.
      return;
    }
    if (outcome === "mfa_required" ||     outcome === "code_not_confirmed") {
      setPanelState("mfa_pending");  // The page asks for a code without a second password.
      showSentence(outcome, "error", true);  // Explain the second-factor step.
      return;
    }
    if (outcome === "busy" && accountPanel()?.dataset.state === "mfa_pending") {
      showSentence(outcome, "error", true);  // A concurrent request does not discard the challenge.
      return;
    }
    if (outcome === "already_signed_in") {
      showSentence(outcome, "error", true);  // This browser keeps its session, so the panel state stays as it is.
      return;
    }
    const sessionReasons = ["session_expired", "session_not_found"];  // Reasons that mean the session ended.
    setPanelState(sessionReasons.includes(outcome) ? "session_ended" : "signed_out");  // Show the matching state.
    showSentence(outcome, "error", true);  // Explain the failure and move focus to it.
  }

  // Shared identity state: sign-in stays disabled until the handshake succeeds. Sign-out never depends on it.
  let identityReady = false;  // True only after the server accepted this browser's identity
  const IDENTITY_DB_NAME = "misthelper-operator-identity";  // Origin-scoped IndexedDB database
  const IDENTITY_STORE = "identity";  // One object store in that database
  const IDENTITY_KEY = "browser-identity";  // The single record that all tabs of this origin share
  const IDENTITY_PATH = "/operator/identity";  // Handshake route that issues the HttpOnly identity cookie
  const IDENTITY_LOCK_NAME = "misthelper-operator-identity-handshake";  // Web Lock that runs one handshake at a time

  // Build a random identity from 32 bytes of the platform random source, as URL-safe text.
  function newIdentity() {
    const bytes = new Uint8Array(32);  // 32 random bytes, enough to be unguessable
    crypto.getRandomValues(bytes);  // Platform random source, never Math.random
    let text = "";  // Accumulates the characters
    bytes.forEach((byte) => { text += String.fromCharCode(byte); });  // One character per byte
    return btoa(text).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");  // URL-safe base64, no padding
  }

  // Open the origin-scoped identity database. The first open creates the single store that holds the identity.
  function openIdentityDatabase() {
    return new Promise((resolve, reject) => {
      const request = indexedDB.open(IDENTITY_DB_NAME, 1);  // Open or create the origin database
      request.onupgradeneeded = () => request.result.createObjectStore(IDENTITY_STORE);  // First use creates the store
      request.onerror = () => reject(new Error("identity store unavailable"));  // Storage failure, no fallback
      request.onblocked = () => reject(new Error("identity store blocked"));  // Another version holds the database
      request.onsuccess = () => resolve(request.result);  // Open connection to the origin database
    });
  }

  // Read the shared identity, or create it, inside one read-write transaction, so the get and the put stay together.
  async function readOrCreateIdentity() {
    const database = await openIdentityDatabase();  // Open the origin database before the transaction
    return new Promise((resolve, reject) => {
      const transaction = database.transaction(IDENTITY_STORE, "readwrite");  // One transaction for get and put
      const store = transaction.objectStore(IDENTITY_STORE);  // The single object store
      let value = null;  // Identity read or written by this transaction
      const read = store.get(IDENTITY_KEY);  // Read inside the transaction, so no other write interleaves
      read.onsuccess = () => {
        value = typeof read.result === "string" ? read.result : newIdentity();  // Keep the shared value, or make one
        if (value !== read.result) {
          store.put(value, IDENTITY_KEY);  // Write the new value in the same transaction
        }
      };
      transaction.oncomplete = () => { database.close(); resolve(value); };  // Commit done, the value is shared
      transaction.onerror = () => { database.close(); reject(new Error("identity transaction failed")); };
      transaction.onabort = () => { database.close(); reject(new Error("identity transaction aborted")); };
    });
  }

  // Store the identity that the server issued, so the shared record matches the identity cookie.
  async function writeSharedIdentity(value) {
    const database = await openIdentityDatabase();  // Open the same origin database
    return new Promise((resolve, reject) => {
      const transaction = database.transaction(IDENTITY_STORE, "readwrite");  // One write transaction
      transaction.objectStore(IDENTITY_STORE).put(value, IDENTITY_KEY);  // Replace the shared record
      transaction.oncomplete = () => { database.close(); resolve(); };  // Commit done, the record is shared
      transaction.onerror = () => { database.close(); reject(new Error("identity write failed")); };
      transaction.onabort = () => { database.close(); reject(new Error("identity write aborted")); };
    });
  }

  // Send this tab's identity to the server. Returns the fixed reason and the identity that the server issued, if any.
  async function postIdentity(identity) {
    try {
      const response = await fetch(IDENTITY_PATH, {
        method: "POST",
        credentials: "same-origin",  // Same-origin cookies only
        cache: "no-store",  // Never cache the handshake
        headers: {
          "Content-Type": "application/x-www-form-urlencoded",
          Accept: "application/json",
          "X-CSRFToken": csrfToken(),  // CSRF token from the page head, required by the portal
        },
        body: new URLSearchParams({ identity }),  // The identity is form data, never a URL
      });
      const payload = await readJson(response);  // Parse the reply without rendering it
      const issued = typeof payload?.identity === "string" ? payload.identity : null;  // Present only when the server issued one
      return { reason: classifyReply(response.status, payload), identity: issued };  // Same fixed-reason rules as the other routes
    } catch (error) {
      return { reason: GENERIC_REASON, identity: null };  // A network failure leaves sign-in disabled
    }
  }

  // Serialize the handshake across the tabs of this origin. Without Web Locks, this tab runs the task alone.
  function withIdentityLock(task) {
    if (!navigator.locks) {  // Insecure contexts have no Web Locks API
      return task();  // Run the handshake without cross-tab serialization
    }
    return navigator.locks.request(IDENTITY_LOCK_NAME, task);  // Waits for the previous tab, then runs the task
  }

  // Read the shared identity, bind it on the server, and store any identity that the server issues. Returns a reason.
  async function runIdentityHandshake() {
    let identity = null;  // The shared value, or null when storage failed
    try {
      identity = await readOrCreateIdentity();  // One transaction for every tab of this origin
    } catch (error) {
      return "identity_unavailable";  // Storage failure, sign-in stays disabled and sign-out does not use this value
    }
    const { reason, identity: issued } = await postIdentity(identity);  // The server answers with the identity it holds
    if (reason !== "ok" || issued === null) {  // Nothing new to store, so the reason decides the outcome
      return reason;  // The browser already held the identity that the server accepted
    }
    try {
      await writeSharedIdentity(issued);  // Store the issued value before sign-in is enabled
    } catch (error) {
      return "identity_unavailable";  // Cookie and storage now differ, so sign-in stays disabled
    }
    return reason;  // The server issued the identity, and the shared record now holds it
  }

  // Enable sign-in only after the handshake succeeds. Any other outcome keeps the form disabled.
  async function initializeIdentity() {
    const submit = document.getElementById("operator-sign-in-submit");  // The sign-in submit button
    if (submit) {
      submit.disabled = true;  // Disabled until the server accepts the identity
    }
    const outcome = await withIdentityLock(runIdentityHandshake);  // One handshake at a time for every tab
    if (outcome === "ok") {  // The server accepted the identity, and classifyReply reports a 200 with ok true as "ok"
      identityReady = true;  // The form may post now
      if (submit) {
        submit.disabled = false;  // Enable sign-in
      }
      return;  // Ready
    }
    showSentence(outcome === "browser_identity_conflict" ? outcome : "identity_unavailable", "error", false);
  }

  async function handleSubmit(event) {
    event.preventDefault();  // The page never posts the form natively.
    if (!identityReady) {  // Sign-in waits for the handshake, so no password is sent without an identity
      showSentence("identity_unavailable", "error", true);  // Say why sign-in is not available yet
      return;  // Nothing is posted
    }
    if (document.getElementById("operator-sign-in-submit")?.disabled) {
      return;  // A request is already running.
    }
    hideSentence();  // Remove the previous sentence before the new request.
    const body = buildLoginBody(event.currentTarget);  // Read the fields once.
    clearSecrets();  // Clear the password and the code before the request starts.
    setBusy(true);  // Disable submit while the request runs.
    const outcome = await postLogin(body);  // Send the request and classify the reply.
    clearSecrets();  // Clear again, in case the browser refilled a field during the request.
    setBusy(false);  // Enable the controls again.
    handleOutcome(outcome);  // Show the result.
  }

  // Send the sign-out request and classify its reply as logged_out, cleanup_failed, or the generic reason.
  async function signOutRequest() {
    try {
      const response = await fetch(LOGOUT_PATH, {
        method: "POST",
        credentials: "same-origin",  // Send cookies to this origin only.
        cache: "no-store",  // Never cache the sign-out reply.
        headers: { Accept: "application/json", "X-CSRFToken": csrfToken() },  // CSRF token from the page head.
      });
      const payload = await readJson(response);  // Parse the reply without rendering it.
      const outcome = classifyReply(response.status, payload);  // Same fixed-reason rules as sign-in.
      return outcome === "ok" || outcome === "logged_out" ? "logged_out" : outcome;  // Keep only known outcomes.
    } catch (error) {
      return GENERIC_REASON;  // A network failure leaves the session state unknown, so the page keeps it.
    }
  }

  // Sign out through the same-origin CSRF-checked route, then open the sign-in page or show the fixed reason.
  async function handleSignOut() {
    setBusy(true);  // Block a second sign-out.
    const outcome = await signOutRequest();  // The classified reply.
    if (outcome === "logged_out") {
      window.location.assign(SIGN_IN_PATH);  // A new page load clears the organization and download data.
      return;
    }
    setBusy(false);  // Enable the controls again for every failed outcome.
    if (outcome === "cleanup_failed") {
      reportSessionEnded();  // The server cleared the cookie, so other scripts clear their data now.
      setPanelState("signed_out");  // Show the sign-in form, because this browser no longer holds a session.
      showSentence(SIGN_OUT_INCOMPLETE, "error", true);  // Say that the server cleanup did not finish.
      return;
    }
    showSentence(GENERIC_REASON, "error", true);  // Unknown outcome: the session state is not changed.
  }

  // Set the panel to session ended after a Mist route returned 401.
  function handleSessionEnded() {
    setPanelState("session_ended");  // Show the sign-in form again.
    showSentence("session_expired", "error", true);  // Explain that the session ended.
  }

  // Tell the other page scripts that the session ended, so they clear their data.
  function reportSessionEnded() {
    document.dispatchEvent(new CustomEvent(SESSION_ENDED_EVENT));  // Carries no data.
  }

  // Show a reason that the server rendered on first paint, without moving focus.
  function restoreInitialSentence() {
    const reason = document.getElementById("operator-sentence")?.dataset.reason ?? "";  // Reason from the server.
    if (reason && Object.hasOwn(SENTENCES, reason)) {
      showSentence(reason, "error", false);  // Show the fixed text, and keep focus where it is.
    }
  }

  // Attach the form, the sign-out button, and the session-ended listener.
  function initialize() {
    document.getElementById("operator-sign-in-form")?.addEventListener("submit", handleSubmit);  // Form posts through script.
    document.getElementById("operator-sign-out-button")?.addEventListener("click", handleSignOut);  // Sign out on click.
    document.addEventListener(SESSION_ENDED_EVENT, handleSessionEnded);  // Other scripts report a 401 here.
    restoreInitialSentence();  // Show the first-paint reason through the same table.
    initializeIdentity();  // Bind this browser to its shared identity before sign-in is enabled
  }

  // Expose only the helpers that the license page scripts need. No secret is stored here.
  window.MistHelperOperatorAccount = Object.freeze({
    sentenceFor,  // Fixed sentence for a reason key.
    knowsReason: (reason) => typeof reason === "string" && Object.hasOwn(SENTENCES, reason),  // Whether the table holds the key.
    mayReadMist,  // Whether the page may read Mist now.
    readJson,  // Parse a JSON reply, or return null.
    reportSessionEnded,  // Dispatch the session-ended event.
    showSentence,  // Show a fixed sentence for a reason key.
    hideSentence,  // Clear the sentence element.
  });
  initialize();  // Start after the script loads.
})();
