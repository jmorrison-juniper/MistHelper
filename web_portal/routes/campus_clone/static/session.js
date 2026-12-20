// Never restore a private preview until the server verifies the original login.
(() => {
  "use strict";
  const panel = document.getElementById("campus-private");
  const notice = document.querySelector('[data-testid="campus-expired"]');
  const binding = panel.querySelector('[name="campus_binding"]').value;
  let pending;
  let timer;

  function suspend() {
    panel.hidden = true;
    clearTimeout(timer);
    pending?.abort();
    pending = undefined;
  }

  function expire() {
    suspend();
    panel.replaceChildren();
    panel.remove();
    notice.hidden = false;
  }

  async function verify() {
    if (document.hidden || !panel.isConnected) return;
    clearTimeout(timer);
    pending?.abort();
    const check = new AbortController();
    pending = check;
    const deadline = setTimeout(() => check.abort(), 5000);
    try {
      const response = await fetch(panel.dataset.sessionUrl, {
        headers: {"X-Campus-Binding": binding},
        cache: "no-store", credentials: "same-origin", mode: "same-origin",
        redirect: "error", signal: check.signal
      });
      if (pending !== check) return; // A newer focus or page change invalidates this reply.
      if (response.status !== 204) return expire();
      panel.hidden = false;
      timer = setTimeout(verify, 15000);
    } catch {
      if (pending === check) expire();
    } finally {
      clearTimeout(deadline);
      if (pending === check) pending = undefined;
    }
  }

  window.addEventListener("pagehide", suspend);
  window.addEventListener("pageshow", verify);
  window.addEventListener("focus", verify);
  document.addEventListener("visibilitychange", () => document.hidden ? suspend() : verify());
  document.addEventListener("misthelper:operator-session-ended", expire);
})();
