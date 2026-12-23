// Never restore a private preview until the server verifies the original login.
(() => {
  "use strict";
  const panel = document.getElementById("campus-private");
  const notice = document.querySelector('[data-testid="campus-expired"]');
  const binding = panel.querySelector('[name="campus_binding"]').value;
  const progress = panel.querySelector('[data-testid="campus-progress"]');
  let pending;
  let timer;

  function describe(form, button) {
    if (button?.value === "apply" && form.elements.namedItem("answer")?.value !== "CONFIRM") {
      return form.querySelector('[value="cancel"]').dataset.progress;
    }
    if (button?.dataset.progress) return button.dataset.progress;
    switch (button?.value) {
      case "msps": return "Checking MSP access for this login.";
      case "organizations": return "Reading the available organizations.";
      case "sites": return "Checking both organizations and reading their sites.";
      case "devices": return "Reading both device inventories.";
      case "compare": return "Checking both inventories and comparing the selected components.";
      case "selected_site_review": return "Repeating the comparison and checking the new site and both templates.";
      case "profile_review": return "Checking the selected devices, lab addresses, and all three profile lists.";
      case "site_profiles_review": return "Checking the shared map, all profiles, both templates, and the new site name.";
      case "profile_result": return "Reading the saved device profile result without a submission.";
      case "selected_review": return "Repeating the comparison before the administrator review.";
      case "site_review": return "Checking the new site name and both templates. No creation request yet.";
      case "review":
      case "gateway_review":
      case "pair_review": return "Checking source templates, lab addresses, and name conflicts. No creation request yet.";
      case "result":
      case "site_result":
      case "gateway_result": return "Reading the saved result. An unknown result can require a lab comparison.";
      default: return "Checking the supplied address map and settings.";
    }
  }

  panel.addEventListener("submit", event => {
    if (event.defaultPrevented) return;
    if (!progress.hidden) {
      event.preventDefault();
      return;
    }
    progress.textContent = describe(event.target, event.submitter);
    progress.hidden = false;
    // Disabled submit buttons lose their name and value in the browser request.
    for (const form of panel.querySelectorAll("form")) form.inert = true;
  });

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
  window.addEventListener("pageshow", event => {
    if (event.persisted && !progress.hidden) {
      if (panel.querySelector('[name="reference"]')) return expire();
      progress.hidden = true;
      progress.textContent = "";
      for (const form of panel.querySelectorAll("form")) form.inert = false;
    }
    verify();
  });
  window.addEventListener("focus", verify);
  document.addEventListener("visibilitychange", () => document.hidden ? suspend() : verify());
  document.addEventListener("misthelper:operator-session-ended", expire);
})();
