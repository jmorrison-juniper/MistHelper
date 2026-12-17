(() => {
  "use strict";
  // Read the CSRF token that the portal places in the page head for every POST.
  const csrfToken = document.querySelector('meta[name="csrf-token"]')?.content ?? "";
  // Find the controls that the selector, the export, and the status messages use.
  const listElement = document.querySelector('[data-testid="history-organization-list"]');
  const countElement = document.querySelector('[data-testid="history-selected-count"]');
  const namesElement = document.querySelector('[data-testid="history-selected-names"]');
  const exportButton = document.querySelector('[data-testid="history-export-button"]');
  const selectAllButton = document.querySelector('[data-testid="history-select-all"]');
  const clearButton = document.querySelector('[data-testid="history-clear-all"]');
  const statusElement = document.querySelector('[data-testid="history-status"]');
  const discoveryErrorList = document.querySelector('[data-testid="history-discovery-errors"]');
  const downloadList = document.querySelector('[data-testid="history-download-list"]');
  // Read the sign-in helpers that operator_sign_in.js publishes before this script runs.
  const account = window.MistHelperOperatorAccount;
  const DISCOVERY_PATH = "/api/license-comparison/organizations";  // Existing discovery endpoint.
  const EXPORT_PATH = "/api/license-history/export";  // Starts an export in either mode.
  const JOB_STATUS_PATTERN = /^\/api\/license-history\/export-jobs\/[A-Za-z0-9_-]{1,128}$/;  // Only this portal's job route.
  const SESSION_ENDED_EVENT = "misthelper:operator-session-ended";  // Dispatched by operator_sign_in.js when the session ends.
  const DOWNLOAD_PATTERN = /^\/api\/license-history\/download\/[A-Za-z0-9._-]{1,255}$/;  // Only this portal's download route.
  const FORMATS = ["json", "yaml", "csv"];  // The three formats that an export writes.
  const POLL_START_MS = 1000;  // The first wait before a status read.
  const POLL_MAX_DELAY_MS = 10000;  // The longest wait between two status reads.
  const POLL_LIMIT_MS = 20 * 60 * 1000;  // Stop waiting after 20 minutes.
  const POLL_MAX_ATTEMPTS = 240;  // A second bound on the number of status reads.
  // Hold the organizations that discovery returned for this page.
  let organizations = [];
  // Track whether an export runs, so the button stays off until the run ends.
  let exportRunning = false;
  // Number each run, so a poll from an older run or a closed session stops.
  let runNumber = 0;

  // Show a status message as plain text with a tone that tests and assistive tools can read.
  function setStatus(message, tone = "info") {
    statusElement.textContent = message;  // Plain text keeps organization names and server text inert.
    statusElement.dataset.tone = tone;  // Tone is one of info, warning, or error.
  }

  // List each discovery or export problem as its own row, so partial failures stay visible.
  function showProblems(problems) {
    discoveryErrorList.replaceChildren();  // Remove problems from the previous request.
    problems.forEach((problem) => {
      const item = document.createElement("li");  // One row for each reported problem.
      const operation = typeof problem.operation === "string" ? problem.operation : "Mist request";
      const detail = typeof problem.error === "string" && problem.error ? problem.error : "Mist did not return data.";
      item.textContent = `${operation}: ${detail}`;  // Text only, so server text cannot inject markup.
      discoveryErrorList.appendChild(item);  // Add the row to the problem list.
    });
  }

  // Return the IDs of the organizations that the operator left checked.
  function selectedIds() {
    const boxes = listElement.querySelectorAll('[data-testid="history-org-checkbox"]:checked');  // Only checked boxes.
    return Array.from(boxes, (box) => box.dataset.orgId);  // Keep the ID from each checked box.
  }

  // Update the preview count, the preview names, and the export button.
  function updatePreview() {
    const ids = selectedIds();  // Current selection.
    countElement.textContent = String(ids.length);  // Show the count to the operator.
    namesElement.replaceChildren();  // Clear the old preview list.
    organizations
      .filter((org) => ids.includes(org.org_id))  // Preview only the organizations that remain.
      .forEach((org) => {
        const item = document.createElement("li");  // One item for each remaining organization.
        item.textContent = `${org.name} (${org.org_id})`;  // Text only, so names cannot inject markup.
        namesElement.appendChild(item);  // Add the item to the preview.
      });
    exportButton.disabled = exportRunning || ids.length === 0 || !account.mayReadMist();  // An empty selection, a running export, or no session blocks export.
  }

  // Build one checkbox row for each organization, all selected by default.
  function renderOrganizations() {
    listElement.replaceChildren();  // Remove any previous rows.
    organizations.forEach((org) => {
      const label = document.createElement("label");  // Wrap the checkbox and its name.
      const box = document.createElement("input");  // Checkbox for one organization.
      box.type = "checkbox";  // Native control, so keyboard use works.
      box.checked = true;  // Default: every listed organization is selected.
      box.dataset.orgId = org.org_id;  // Carry the identifier for the export request.
      box.dataset.testid = "history-org-checkbox";  // Stable test hook.
      box.addEventListener("change", updatePreview);  // Refresh the preview on each change.
      label.appendChild(box);  // Add the checkbox first.
      label.appendChild(document.createTextNode(` ${org.name} (${org.source})`));  // Name as text.
      listElement.appendChild(label);  // Add the row to the list.
    });
    selectAllButton.disabled = organizations.length === 0;  // Enable bulk controls only with rows.
    clearButton.disabled = organizations.length === 0;
    updatePreview();  // Show the initial selection.
  }

  // Remove every download link from an earlier export, so an old file never looks current.
  function clearDownloads() {
    downloadList.replaceChildren();  // Remove links from the previous run.
  }

  // Load the organizations through the discovery endpoint, but only when this page may read Mist.
  async function loadOrganizations() {
    if (!account.mayReadMist()) {  // No operator session, so no Mist call is made.
      organizations = [];  // No list is kept without a session.
      renderOrganizations();  // Remove rows from an earlier session.
      return;  // Stop before any discovery request.
    }
    setStatus("Loading organizations.");  // Show progress before the request.
    let response;
    let body;
    try {
      response = await fetch(DISCOVERY_PATH, { credentials: "same-origin", cache: "no-store" });  // Existing discovery endpoint.
      body = await account.readJson(response);  // Parse the discovery result or the error body.
    } catch (error) {  // A network failure cannot list organizations.
      organizations = [];
      renderOrganizations();
      setStatus("Organizations could not be loaded. Check the connection, then reload this page.", "error");
      return;
    }
    if (response.status === 401) {  // The session ended, so the list and the links must go.
      endSession();  // Clear the page and show the sign-in panel.
      return;
    }
    const problems = Array.isArray(body?.errors) ? body.errors : [];  // Discovery problems that Mist reported.
    showProblems(problems);  // Show each problem, even when some organizations loaded.
    organizations = Array.isArray(body?.organizations) ? body.organizations : [];  // Ignore malformed data.
    renderOrganizations();  // Build the selector from what discovery returned.
    if (typeof body?.refusal_reason === "string") {  // A fixed reason from the server, never free text.
      const tone = body.refusal_reason === "no_managed_organizations" ? "info" : "error";  // An empty grant is not an error.
      setStatus(account.sentenceFor(body.refusal_reason), tone);  // Show the fixed sentence.
      return;
    }
    if (!response.ok) {  // A failed discovery must not look like an empty account.
      setStatus(`Organizations could not be loaded (HTTP ${response.status}). See the problem list.`, "error");
      return;
    }
    if (problems.length > 0) {  // Partial discovery is a warning, and the list may be incomplete.
      setStatus(`Discovery was partial, with ${problems.length} problem(s). The list may be incomplete.`, "warning");
      return;
    }
    if (organizations.length === 0) {  // Discovery worked, and the account has no organization.
      setStatus("No accessible organization was found.", "warning");
      return;
    }
    setStatus("Choose organizations, then export.");  // Complete discovery with no problems.
  }

  // Accept a file only when its download path is this portal's route and its format is known.
  function isSafeFile(file) {
    return Boolean(file) && typeof file.url === "string" && DOWNLOAD_PATTERN.test(file.url) &&
      FORMATS.includes(file.format) && typeof file.filename === "string";  // Any other URL is refused.
  }

  // Render each written file as a download link with its format. Return false when any file is unsafe.
  function renderDownloads(files) {
    clearDownloads();  // A new run replaces the old links.
    if (files.length === 0 || !files.every(isSafeFile)) {  // One bad entry drops the whole set.
      return false;  // The caller shows the file-unavailable sentence.
    }
    files.forEach((file) => {
      const item = document.createElement("li");  // One item for each file.
      const link = document.createElement("a");  // Link that starts the download.
      link.href = file.url;  // Same-origin download path, checked above.
      link.textContent = `${file.format.toUpperCase()}: ${file.filename}`;  // Text label only.
      link.dataset.testid = "history-download-link";  // Stable test hook.
      link.dataset.format = file.format;  // Format for tests and assistive tools.
      item.appendChild(link);  // Put the link in the list.
      downloadList.appendChild(item);  // Show the file.
    });
    return true;  // Every file was shown.
  }

  // Clear every organization, selection, problem, progress line, and download link. Keep no session data on the page.
  function clearSessionData() {
    runNumber += 1;  // Stop any export poll that still runs, because its run number no longer matches.
    exportRunning = false;  // No export can still run.
    organizations = [];  // Forget the organization list.
    renderOrganizations();  // Remove the rows and the selection, and disable the bulk controls.
    clearDownloads();  // Remove every download link from the page.
    showProblems([]);  // Remove the problem rows.
    exportButton.disabled = true;  // No Mist-backed export until a new page load discovers organizations again.
    setStatus("");  // Remove the progress line, because the sign-in panel holds the message.
  }

  // Clear the page after a 401 from a Mist-backed route, then tell the sign-in panel and the other scripts.
  function endSession() {
    clearSessionData();  // Local cleanup first, so the dispatch finds an empty page.
    account.reportSessionEnded();  // One dispatch. The listener below only clears and never dispatches again.
  }

  // Clear the page when the sign-in script reports that the session ended, for example after a failed sign-out cleanup.
  function handleSessionEndedEvent() {
    clearSessionData();  // Same local cleanup, without dispatching the event again, which would loop.
  }
  document.addEventListener(SESSION_ENDED_EVENT, handleSessionEndedEvent);  // Same name that operator_sign_in.js dispatches.

  // Choose the message for a failed export reply. Known reasons map to fixed sentences; otherwise show only the HTTP status.
  function failureSentence(body, status) {
    const reason = typeof body?.reason === "string" ? body.reason : "";  // A fixed key, or nothing.
    if (account.knowsReason(reason)) {  // The server gave a key that this page knows.
      return account.sentenceFor(reason);  // Fixed sentence for that key.
    }
    return `The export failed (HTTP ${status}).`;  // Only a number from the reply reaches the page.
  }

  // Show the files of a finished export. Shared mode and operator mode both end here.
  function showExportFiles(body) {
    if (!renderDownloads(Array.isArray(body.files) ? body.files : [])) {  // Refuse any unsafe link.
      setStatus(account.sentenceFor("file_unavailable"), "error");  // No link appears.
      return;
    }
    const problems = Array.isArray(body.discovery_errors) ? body.discovery_errors : [];  // Partial discovery.
    showProblems(problems);  // List each problem.
    if (problems.length > 0) {  // The files exist, but discovery was partial during the export.
      setStatus(`Exported ${body.organization_count} organizations with ${problems.length} discovery problem(s).`, "warning");
    } else {
      setStatus(`Exported ${body.organization_count} organizations.`);  // Complete export.
    }
  }

  // Wait for the given number of milliseconds.
  function pause(milliseconds) {
    return new Promise((resolve) => setTimeout(resolve, milliseconds));  // Resolve after the wait.
  }

  // Poll only the job status URL of this portal until the job ends, with a bounded wait.
  async function pollJob(job, currentRun) {
    const statusUrl = typeof job?.status_url === "string" ? job.status_url : "";  // The URL the server gave.
    if (!JOB_STATUS_PATTERN.test(statusUrl)) {  // Refuse any URL that is not this portal's job route.
      setStatus(account.sentenceFor("unknown"), "error");  // Generic sentence, no URL shown.
      return;
    }
    const deadline = Date.now() + POLL_LIMIT_MS;  // The whole wait ends at this time.
    let delayMs = POLL_START_MS;  // The first wait is short.
    for (let attempt = 0; attempt < POLL_MAX_ATTEMPTS && Date.now() < deadline; attempt += 1) {
      await pause(delayMs);  // Wait before each status read.
      if (currentRun !== runNumber) {  // The session ended or a newer run started.
        return;  // Stop without touching the page.
      }
      const response = await fetch(statusUrl, { credentials: "same-origin", cache: "no-store", headers: { Accept: "application/json" } });  // Status read.
      if (response.status === 401) {  // The Mist session ended during the export.
        endSession();  // Clear the page and show the sign-in panel.
        return;
      }
      const status = await account.readJson(response);  // Parse the job status.
      if (!response.ok || typeof status?.status !== "string") {  // An unreadable status is a failure.
        setStatus(account.sentenceFor("unknown"), "error");  // Generic sentence.
        return;
      }
      if (status.status === "complete") {  // Only a complete job may show links.
        showExportFiles({ files: status.files, organization_count: status.organization_count });  // Show the files.
        return;
      }
      if (status.status === "failed" || status.status === "cancelled") {  // Terminal failure, no file.
        setStatus(account.sentenceFor(status.reason), "error");  // Fixed sentence for the reason.
        return;
      }
      setStatus(account.sentenceFor("job_in_progress"), "info");  // The export still runs.
      delayMs = Math.min(Math.round(delayMs * 1.5), POLL_MAX_DELAY_MS);  // Back off, up to the cap.
    }
    if (currentRun === runNumber) {  // The wait ran out while the session still exists.
      setStatus(account.sentenceFor("unknown"), "error");  // Generic sentence, no file.
    }
  }

  // Send the selection and the formats. Shared mode returns files at once; operator mode returns a job to poll.
  async function exportSelection() {
    const ids = selectedIds();  // Read the selection at the moment of the click.
    if (ids.length === 0) {  // Never send an empty selection, because the server would refuse it.
      setStatus("Select at least one organization.", "error");
      return;
    }
    if (!account.mayReadMist()) {  // No export without a session.
      return;  // The button is already disabled, so this path is a guard only.
    }
    clearDownloads();  // Remove links from any earlier run before this run starts.
    runNumber += 1;  // A new run gets a new number, so an older poll stops.
    const currentRun = runNumber;  // Keep this run's number for the checks below.
    exportRunning = true;  // Disable the button until this run ends.
    updatePreview();  // Apply the disabled state at once.
    setStatus("Reading license history from Mist. This can take a while.");  // Progress before the request.
    try {
      const response = await fetch(EXPORT_PATH, {
        method: "POST",
        credentials: "same-origin",  // Send cookies to this origin only.
        cache: "no-store",  // Never cache an export reply.
        headers: { "Content-Type": "application/json", "X-CSRFToken": csrfToken },
        body: JSON.stringify({ organization_ids: ids, formats: FORMATS }),  // Every selected organization, in all three formats.
      });  // The server reads one snapshot for all formats.
      const body = await account.readJson(response);  // Parse the reply, or null for a non-JSON reply.
      if (response.status === 401) {  // The session ended before the export started.
        endSession();  // Clear the page and show the sign-in panel.
        return;
      }
      if (response.status === 202) {  // Operator mode accepted a background job.
        await pollJob(body, currentRun);  // Poll only the status URL of that job.
        return;
      }
      if (!response.ok || !Array.isArray(body?.files)) {  // Any other reply is a failure.
        setStatus(failureSentence(body, response.status), "error");  // Fixed sentence or HTTP status only.
        return;
      }
      showExportFiles(body);  // Shared mode: the files are already written.
    } catch (networkError) {  // A network failure before any reply leaves no links and no partial state.
      setStatus("The export could not reach the portal. Check the connection, then try again.", "error");
    } finally {
      if (currentRun === runNumber) {  // An ended session already reset the button.
        exportRunning = false;  // The run is over.
        updatePreview();  // Restore the button from the current selection.
      }
    }
  }

  // Wire the bulk controls and the export button.
  selectAllButton.addEventListener("click", () => {
    listElement.querySelectorAll('[data-testid="history-org-checkbox"]').forEach((box) => { box.checked = true; });  // Check all.
    updatePreview();
  });
  clearButton.addEventListener("click", () => {
    listElement.querySelectorAll('[data-testid="history-org-checkbox"]').forEach((box) => { box.checked = false; });  // Uncheck all.
    updatePreview();
  });
  exportButton.addEventListener("click", exportSelection);
  loadOrganizations();  // Start discovery when the page loads.
})();
