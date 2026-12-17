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
  const sessionAvailable = document.querySelector('[data-testid="license-history-root"]')?.dataset.sessionAvailable === "true";
  // Hold the organizations that discovery returned for this page.
  let organizations = [];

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
    exportButton.disabled = ids.length === 0 || !sessionAvailable;  // An empty selection cannot export.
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

  // Load the accessible organizations through the existing comparison endpoint.
  async function loadOrganizations() {
    if (!sessionAvailable) {  // Without a session, the page cannot read Mist.
      setStatus("The Mist API session is not available. Sign in again, then reload this page.", "error");
      return;
    }
    setStatus("Loading organizations.");  // Show progress before the request.
    let response;
    let body;
    try {
      response = await fetch("/api/license-comparison/organizations");  // Existing discovery endpoint.
      body = await response.json();  // Parse the discovery result or the error body.
    } catch (error) {  // A network failure or a non-JSON body cannot list organizations.
      organizations = [];
      renderOrganizations();
      setStatus("Organizations could not be loaded. Check the connection, then reload this page.", "error");
      return;
    }
    const problems = Array.isArray(body?.errors) ? body.errors : [];  // Discovery problems that Mist reported.
    showProblems(problems);  // Show each problem, even when some organizations loaded.
    organizations = Array.isArray(body?.organizations) ? body.organizations : [];  // Ignore malformed data.
    renderOrganizations();  // Build the selector from what discovery returned.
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

  // Render each written file as a download link with its format.
  function renderDownloads(files) {
    clearDownloads();  // A new run replaces the old links.
    files.forEach((file) => {
      const item = document.createElement("li");  // One item for each file.
      const link = document.createElement("a");  // Link that starts the download.
      link.href = file.url;  // Server-generated download path.
      link.textContent = `${file.format.toUpperCase()}: ${file.filename}`;  // Text label only.
      link.dataset.testid = "history-download-link";  // Stable test hook.
      link.dataset.format = file.format;  // Format for tests and assistive tools.
      item.appendChild(link);  // Put the link in the list.
      downloadList.appendChild(item);  // Show the file.
    });
  }

  // Send the selection and the formats, then show the returned files or one clear failure.
  async function exportSelection() {
    const ids = selectedIds();  // Read the selection at the moment of the click.
    if (ids.length === 0) {  // Never send an empty selection, because the server would refuse it.
      setStatus("Select at least one organization.", "error");
      return;
    }
    clearDownloads();  // Remove links from any earlier run before this run starts.
    exportButton.disabled = true;  // Stop a double click from starting two exports.
    setStatus("Reading license history from Mist. This can take a while.");
    try {
      const response = await fetch("/api/license-history/export", {
        method: "POST",
        headers: { "Content-Type": "application/json", "X-CSRFToken": csrfToken },
        body: JSON.stringify({ organization_ids: ids, formats: ["json", "yaml", "csv"] }),
      });  // All three formats come from one snapshot on the server.
      let body = null;
      try {
        body = await response.json();  // Parse the server result or error.
      } catch (parseError) {
        body = null;  // An HTML error page or an empty body has no JSON result.
      }
      if (!response.ok || body === null || !Array.isArray(body.files)) {  // Any other body is a failure.
        const detail = body && typeof body.error === "string" ? body.error : `The export failed (HTTP ${response.status}).`;
        setStatus(detail, "error");
        return;
      }
      renderDownloads(body.files);  // Show one link for each format.
      const problems = Array.isArray(body.discovery_errors) ? body.discovery_errors : [];  // Partial discovery.
      showProblems(problems);
      if (problems.length > 0) {  // The files exist, but discovery was partial during the export.
        setStatus(`Exported ${body.organization_count} organizations with ${problems.length} discovery problem(s).`, "warning");
      } else {
        setStatus(`Exported ${body.organization_count} organizations.`);
      }
    } catch (networkError) {  // A network failure before any response leaves no links and no partial state.
      setStatus("The export could not reach the portal. Check the connection, then try again.", "error");
    } finally {
      updatePreview();  // Restore the export button from the current selection in every case.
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
