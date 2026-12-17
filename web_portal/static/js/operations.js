/**
 * operations.js - MistHelper Web Portal Operations Controller
 *
 * Handles operation listing, category accordion, parameter form rendering
 * (site/device/client dropdowns, text/number/choice inputs, dependency
 * chains), execution via SSE, progress bars, and log streaming.
 */

/* global getCsrfToken, connectSSE, formatTimestamp, DataPreviewModal */

var selectedMenuNumber = null;
// Menu 238 opens this dedicated page, because its organization selector needs checkboxes and format choices.
var MSP_LICENSE_HISTORY_URL = '/license-history';
var selectedCategory = null;
var currentRunId = null;
var currentSSE = null;
var currentParameters = [];
var parameterDataReady = false;
var baseParameters = [];  // Keep the server-sent controls so dynamic controls can be rebuilt after a choice changes.
var RUN_STATUS_RECONCILE_MS = 5000;  // Match the server stream poll cadence without aggressive REST traffic.
var runStatusTimer = null;  // Hold the one scheduled authoritative state check for the active run.
var runStatusRequestRunId = null;  // Prevent overlapping status requests while one server answer is pending.
var renderedOutputIdentity = null;  // Prevent REST replay and terminal SSE from rendering the same run files twice.

class OperationSelectionRequest {
    constructor(control, siteSelect) {
        this.control = control;
        this.siteSelect = siteSelect;
        this.siteId = siteSelect ? getSelectedDataAttr(siteSelect, 'siteId') : '';
        this.generation = String(Number(control.dataset.requestGeneration || 0) + 1);
        control.dataset.requestGeneration = this.generation;
    }

    isCurrent() {
        return document.getElementById(this.control.id) === this.control
            && this.control.dataset.requestGeneration === this.generation
            && (!this.siteSelect || getSelectedDataAttr(this.siteSelect, 'siteId') === this.siteId);
    }
}

// ---------------------------------------------------------------------------
// Visibility
// ---------------------------------------------------------------------------

/**
 * Show or hide one element.
 *
 * The page marks every collapsible panel with the Bootstrap class `d-none`,
 * and Bootstrap declares that class with `display: none !important`. An
 * `!important` rule in a stylesheet outranks an inline style, so writing
 * `element.style.display` can never reveal such a panel. Issue #3030 records
 * the defect. Every operation panel stayed invisible, so no user could reach
 * the Run button.
 *
 * This helper toggles the class instead, which is the pattern that
 * `data_preview.js` already uses. It also clears any stale inline value, so an
 * element that an older code path hid inline becomes visible again.
 *
 * @param {Element|string} target The element, or the id of the element.
 * @param {boolean} visible True to show the element, false to hide it.
 */
function setElementVisible(target, visible) {
    var element = typeof target === 'string' ? document.getElementById(target) : target;
    if (!element) return;  // A missing element is not an error, because panels differ by page.
    if (visible) {
        element.classList.remove('d-none');  // Drop the rule that outranks the inline style.
        element.style.display = '';          // Clear a stale inline value from an older path.
    } else {
        element.classList.add('d-none');     // One rule hides the element on every browser.
    }
}

/**
 * Report whether one element is visible now.
 *
 * @param {Element|string} target The element, or the id of the element.
 * @returns {boolean} True when the element is not hidden.
 */
function isElementVisible(target) {
    var element = typeof target === 'string' ? document.getElementById(target) : target;
    if (!element) return false;  // A missing element cannot be visible.
    return !element.classList.contains('d-none') && element.style.display !== 'none';
}

// ---------------------------------------------------------------------------
// Operation Listing
// ---------------------------------------------------------------------------

function loadOperations() {
    fetch('/api/operations/list')
        .then(readJsonAnswer)
        .then(function(data) {
            renderAccordion(data.categories || []);
            document.getElementById('opLoading').style.display = 'none';
            var requestedMenu = new URLSearchParams(window.location.search).get('menu');
            if (requestedMenu === '305' || requestedMenu === '306') {
                var requestedItem = document.querySelector('[data-menu="' + requestedMenu + '"]');
                if (requestedItem) {
                    requestedItem.closest('.accordion-collapse').classList.add('show');
                    selectOperation(Number(requestedMenu), requestedItem);
                }
            }
        })
        .catch(function() {
            document.getElementById('opLoading').textContent = 'Failed to load operations.';
        });
}

function renderAccordion(categories) {
    var container = document.getElementById('operationAccordion');
    var html = '';
    categories.forEach(function(cat, index) {
        var collapseId = 'cat' + index;
        html += buildAccordionItem(cat, collapseId);
    });
    container.insertAdjacentHTML('beforeend', html);
}

function buildAccordionItem(cat, collapseId) {
    var html = '<div class="accordion-item">';
    html += '<h2 class="accordion-header">';
    html += '<button class="accordion-button collapsed" type="button" ';
    html += 'data-bs-toggle="collapse" data-bs-target="#' + collapseId + '">';
    html += escapeHtml(cat.name) + ' (<span class="op-count" data-testid="operation-count-' +
        collapseId + '">' + cat.operations.length + '</span>)';
    html += '</button></h2>';
    html += '<div id="' + collapseId + '" class="accordion-collapse collapse">';
    html += '<div class="accordion-body p-0">';
    html += '<ul class="list-group list-group-flush">';
    cat.operations.forEach(function(op) {
        html += buildOperationItem(op);
    });
    html += '</ul></div></div></div>';
    return html;
}

function buildOperationItem(op) {
    var badge = buildCategoryBadge(op.category);
    var dedicated = op.category === 'settings_workflow';
    var html = dedicated ? '<li class="list-group-item p-0"><button type="button" class="list-group-item list-group-item-action op-item w-100 text-start" ' :
        '<li class="list-group-item list-group-item-action op-item" ';
    html += 'data-menu="' + op.menu_number + '" ';
    html += 'data-category="' + (op.category || 'non_interactive') + '" ';
    if (op.category === 'settings_workflow') {
        html += 'data-testid="' + (String(op.menu_number) === '305' ? 'firmware-policy-menu' : 'settings-restore-menu') + '" ';
    } else if (String(op.menu_number) === '238') {
        html += 'data-testid="msp-license-menu" ';  // Stable hook for the organization license history workflow.
    }
    html += 'data-work-in-progress="' + (op.work_in_progress === true) + '" ';
    html += 'onclick="selectOperation(' + op.menu_number + ', this)">';
    html += '<strong class="me-2">' + op.menu_number + '</strong> ';
    html += escapeHtml(op.description) + badge;
    html += dedicated ? '</button></li>' : '</li>';
    return html;
}

function buildCategoryBadge(category) {
    if (category === 'interactive') {
        return ' <span class="badge bg-info" style="font-size:0.65rem">interactive</span>';
    }
    if (category === 'cli_only') {
        return ' <span class="badge bg-warning text-dark" style="font-size:0.65rem">SSH only</span>';
    }
    return '';
}

// ---------------------------------------------------------------------------
// Operation Selection
// ---------------------------------------------------------------------------

function selectOperation(menuNumber, element) {
    selectedMenuNumber = String(menuNumber);
    selectedCategory = element ? element.getAttribute('data-category') : 'non_interactive';
    highlightActiveItem(element);
    if (String(menuNumber) === '238') {  // Menu 238 is a dedicated history workflow, not a generic job.
        window.location.assign(MSP_LICENSE_HISTORY_URL);
        return;
    }
    setElementVisible('firmwarePolicyWorkspace', String(menuNumber) === '305');
    setElementVisible('settingsRestoreWorkspace', String(menuNumber) === '306');
    var pageUrl = new URL(window.location.href);
    if (String(menuNumber) === '305' || String(menuNumber) === '306') {
        pageUrl.searchParams.set('menu', String(menuNumber));
        window.history.replaceState(null, '', pageUrl);
        setElementVisible('selectedOp', false);
        clearExecutionPanel();
        setElementVisible('resultsPanel', false);
        window.FirmwareWorkspace.select(String(menuNumber));
        var workspace = document.getElementById(String(menuNumber) === '305' ? 'firmwarePolicyWorkspace' : 'settingsRestoreWorkspace');
        if (panesAreStacked()) scrollElementIntoView(workspace);
        return;
    }
    if (pageUrl.searchParams.get('menu') === '305' || pageUrl.searchParams.get('menu') === '306') {
        pageUrl.searchParams.delete('menu');
        window.history.replaceState(null, '', pageUrl);
    }
    showSelectedPanel(menuNumber, element);
    resetParameterPanels();
    clearExecutionPanel();  // Clear the prior run without revealing an empty panel for the new selection.
    loadParameters(menuNumber);
    document.getElementById('runBtn').disabled = true;
    revealPanelOnStackedLayout();  // A stacked layout hides the panel below the list.
}

// The `col-md-5` and `col-md-7` panes sit side by side at 768 pixels and
// above. Below that width they stack, and the run panel lands under the whole
// category list. A selection then gave no visible sign at all: the Run button
// sat 609 pixels below the fold of a 390 pixel phone, so the page looked
// broken. These two helpers move the view to the pane the operator needs.

function panesAreStacked() {
    // Read the real layout rather than a width guess, so one number never
    // needs to stay in step with the grid class in the template.
    //
    // Measure the two grid columns, not their contents. The panel carries
    // `d-none` until an operation is selected, and a hidden element reports a
    // zero box, which would make a content measurement answer "not stacked"
    // for the one case that matters most.
    var list = document.getElementById('operationAccordion');
    var panel = document.getElementById('selectedOp');
    if (!list || !panel) return false;
    var listColumn = list.closest('[class*="col-"]') || list;
    var panelColumn = panel.closest('[class*="col-"]') || panel;
    var listBox = listColumn.getBoundingClientRect();
    var panelBox = panelColumn.getBoundingClientRect();
    if (!listBox.width || !panelBox.width) return false;  // An unrendered column answers nothing.
    // Side by side means the panel column starts to the right of the list
    // column. Stacked means both columns share the same left edge.
    return panelBox.left < listBox.right;
}

function scrollElementIntoView(element) {
    if (!element) return;
    var reduceMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    element.scrollIntoView({ behavior: reduceMotion ? 'auto' : 'smooth', block: 'start' });
}

function revealPanelOnStackedLayout() {
    if (!panesAreStacked()) return;  // Side-by-side panes need no scroll.
    scrollElementIntoView(document.getElementById('selectedOp'));
}

function scrollToOperationList() {
    // The back control returns the operator to the list without a page load,
    // so the open category and the search text both survive.
    scrollElementIntoView(document.getElementById('opSearch') || document.getElementById('operationAccordion'));
}

function highlightActiveItem(element) {
    document.querySelectorAll('.op-item').forEach(function(el) {
        el.classList.remove('active');
    });
    if (element) element.classList.add('active');
}

function showSelectedPanel(menuNumber, element) {
    setElementVisible('selectedOp', true);  // Issue #3030: the class, not the inline style, hides this panel.
    document.getElementById('selectedOpTitle').textContent = 'Menu ' + menuNumber;
    document.getElementById('selectedOpDesc').textContent = element
        ? element.textContent.trim().replace(/interactive|SSH only/g, '').trim()
        : '';
    setElementVisible('wipCaution', !!element && element.getAttribute('data-work-in-progress') === 'true');
}

function resetParameterPanels() {
    setElementVisible('cliOnlyPanel', false);
    setElementVisible('parameterForm', false);
    setElementVisible('parameterError', false);
    document.getElementById('parameterFields').innerHTML = '';
    currentParameters = [];
    parameterDataReady = false;
}

// ---------------------------------------------------------------------------
// Parameter Loading
// ---------------------------------------------------------------------------

function loadParameters(menuNumber) {
    var formDiv = document.getElementById('parameterForm');
    var fieldsDiv = document.getElementById('parameterFields');
    var loadingDiv = document.getElementById('parameterLoading');
    parameterDataReady = false;
    document.getElementById('runBtn').disabled = true;

    fieldsDiv.innerHTML = '';
    setElementVisible(loadingDiv, true);
    setElementVisible(formDiv, true);

    console.info('Loading operation parameters for menu', menuNumber); // Trace the request before it changes page state.
    fetch('/api/operations/parameters/' + menuNumber)
        .then(readJsonAnswer)
        .then(function(data) {
            if (String(menuNumber) !== selectedMenuNumber) {
                console.debug('Ignoring parameters for unselected menu', menuNumber); // Keep stale data off the current page.
                return; // Leave the selected operation's loading and panel state unchanged.
            }
            setElementVisible(loadingDiv, false);
            handleParameterResponse(data, formDiv, fieldsDiv);
            console.debug('Loaded operation parameters for menu', menuNumber); // Record the completed current response.
        })
        .catch(function(err) {
            if (String(menuNumber) !== selectedMenuNumber) {
                console.debug('Ignoring parameter failure for unselected menu', menuNumber); // Keep stale errors off the current page.
                return; // Leave the selected operation's loading and error state unchanged.
            }
            setElementVisible(loadingDiv, false);
            console.error('Failed to load operation parameters for menu', menuNumber, err); // Preserve active failure context.
            showParameterError('Failed to load parameters: ' + err.message);
        });
}

function handleParameterResponse(data, formDiv, fieldsDiv) {
    var runBtn = document.getElementById('runBtn');

    if (data.error) {
        parameterDataReady = false;
        baseParameters = [];
        currentParameters = [];
        runBtn.disabled = true;
        showParameterError(data.error);
        return;
    }

    if (data.category === 'cli_only') {
        baseParameters = [];  // Clear stale dynamic controls when the selected row cannot run in the browser.
        currentParameters = [];  // Prevent an old form from affecting a command-line-only row.
        showCliOnlyPanel(data.cli_only_message);
        runBtn.disabled = true;
        setElementVisible(runBtn, false);
        setElementVisible(formDiv, false);
        return;
    }

    setElementVisible(runBtn, true);
    parameterDataReady = true;
    if (data.parameters && data.parameters.length > 0) {
        baseParameters = data.parameters.slice();  // Keep a clean copy before a dynamic endpoint choice adds controls.
        currentParameters = data.parameters.slice();  // Start validation with the controls the server returned.
        renderParameterFields(data.parameters, fieldsDiv);
        setElementVisible(formDiv, true);
        validateForm();
    } else {
        baseParameters = [];  // Clear stale controls from the previously selected operation.
        currentParameters = [];  // A row without controls should not validate stale dynamic fields.
        setElementVisible(formDiv, false);
        validateForm();
    }
}

function showCliOnlyPanel(message) {
    setElementVisible('cliOnlyPanel', true);
    document.getElementById('cliOnlyMessage').textContent =
        message || 'This operation requires SSH access on port 2200.';
}

function retryLoadParameters() {
    setElementVisible('parameterError', false);
    if (selectedMenuNumber) loadParameters(selectedMenuNumber);
}

function showParameterError(msg) {
    document.getElementById('parameterErrorMsg').textContent = msg;
    setElementVisible('parameterError', true);
    setElementVisible('parameterForm', true);
}

// ---------------------------------------------------------------------------
// Parameter Field Rendering
// ---------------------------------------------------------------------------

function renderParameterFields(params, container) {
    params.forEach(function(param) {
        var div = buildParameterGroup(param);
        container.appendChild(div);
    });
}

function buildParameterGroup(param) {
    var div = document.createElement('div');
    div.className = 'mb-3';
    div.id = 'param-group-' + param.name;

    var label = buildParameterLabel(param);
    div.appendChild(label);

    var control = createParameterControl(param);
    if (param.answer_context && !control.hasAttribute('data-testid')) {
        control.setAttribute('data-testid', 'param-' + param.name);
    }
    div.appendChild(control);

    if (param.depends_on) div.style.display = 'none';
    return div;
}

function buildParameterLabel(param) {
    var label = document.createElement('label');
    label.className = 'form-label';
    label.htmlFor = 'param-' + param.name;
    label.textContent = param.label || param.name;
    if (param.required) {
        label.innerHTML += ' <span class="text-danger">*</span>';
    }
    return label;
}

function createParameterControl(param) {
    if (param.name === 'msp_id') return createMspDropdown(param);
    switch (param.param_type) {
        case 'site':    return createSiteDropdown(param);
        case 'device':  return createDeviceDropdown(param);
        case 'client':  return createClientDropdown(param);
        case 'choice':  return createChoiceDropdown(param);
        case 'number':  return createNumberInput(param);
        case 'text':
        default:        return createTextInput(param);
    }
}

function createMspDropdown(param) {
    var select = buildSelect(param);
    select.dataset.testid = 'msp-selector';
    select.setAttribute('data-testid', 'msp-selector');
    select.innerHTML = '<option value="">Loading MSPs...</option>';
    select.disabled = true;

    select.addEventListener('change', function() { validateForm(); });
    fetch('/api/operations/msps')
        .then(readJsonAnswer)
        .then(function(data) {
            if (data.error) {
                showSelectError(select, 'Cannot load the MSPs. ' + data.error);
                return;
            }
            if (!data.msps || data.msps.length === 0) {
                showSelectError(select, data.reason || 'No MSPs are available.');
                return;
            }
            select.innerHTML = '<option value="">-- Select MSP --</option>';
            data.msps.forEach(function(msp) {
                var option = document.createElement('option');
                option.value = msp.id;
                option.textContent = msp.name + ' (' + msp.id + ')';
                select.appendChild(option);
            });
            select.disabled = false;
            select.title = '';
            validateForm();
        })
        .catch(function(err) {
            showSelectError(select, 'Cannot load the MSPs. ' + err.message);
        });
    return select;
}

// ---------------------------------------------------------------------------
// Site Dropdown
// ---------------------------------------------------------------------------

function createSiteDropdown(param) {
    var select = buildSelect(param);
    select.innerHTML = '<option value="">Loading sites...</option>';
    select.disabled = true;

    select.addEventListener('change', function() {
        handleDependencyChange(param.name, select.value);
        validateForm();
    });

    fetchSites(select);
    return select;
}

function showSelectError(selectElement, message) {
    // Issue #3087: a failed fetch must name its reason. An empty list would
    // otherwise read as "no sites exist", which sends the operator to the
    // wrong problem.
    selectElement.innerHTML = '';
    var option = document.createElement('option');
    option.value = '';
    option.textContent = message;
    selectElement.appendChild(option);
    selectElement.title = message;  // The full sentence stays readable inside a narrow control.
    selectElement.disabled = false;
    validateForm();  // The Run button must reflect that no usable choice exists.
}

function fetchSites(selectElement) {
    var request = new OperationSelectionRequest(selectElement);
    fetch('/api/operations/sites')
        .then(readJsonAnswer)
        .then(function(data) {
            if (!request.isCurrent()) return;
            if (data.error) {
                showSelectError(selectElement, 'Cannot load the sites. ' + data.error);
                return;
            }
            populateSiteOptions(selectElement, data.sites || [], data.reason);
        })
        .catch(function(err) {
            if (!request.isCurrent()) return;
            showSelectError(selectElement, 'Cannot load the sites. ' + err.message);
        });
}

function populateSiteOptions(selectElement, sites, reason) {
    if (sites.length === 0) {
        // Issue #3163: a blank control with no reason read as a stalled
        // portal. The server names the cause, so show that sentence.
        showSelectError(selectElement, reason || 'No sites found.');
        return;
    }
    selectElement.innerHTML = '<option value="">-- Select Site --</option>';
    sites.forEach(function(site) {
        var opt = document.createElement('option');
        opt.value = site.name;
        opt.textContent = site.address ? site.name + ' (' + site.address + ')' : site.name;
        opt.dataset.siteId = site.id;
        selectElement.appendChild(opt);
    });
    selectElement.disabled = false;
    selectElement.title = '';  // Clear a reason an earlier empty answer left behind.
}

// ---------------------------------------------------------------------------
// Device Dropdown
// ---------------------------------------------------------------------------

function createDeviceDropdown(param) {
    var select = buildSelect(param);
    select.innerHTML = '<option value="">-- Select site first --</option>';
    select.disabled = true;
    select.dataset.deviceFilter = param.device_filter || 'all';

    select.addEventListener('change', function() {
        handleDependencyChange(param.name, select.value);
        validateForm();
    });

    return select;
}

function fetchDevices(siteSelect, deviceSelect) {
    var request = new OperationSelectionRequest(deviceSelect, siteSelect);
    var siteId = getSelectedDataAttr(siteSelect, 'siteId');
    if (!siteId) {
        deviceSelect.innerHTML = '<option value="">-- Select site first --</option>';
        deviceSelect.disabled = true;
        return;
    }

    var filter = deviceSelect.dataset.deviceFilter || 'all';
    deviceSelect.innerHTML = '<option value="">Loading devices...</option>';
    deviceSelect.disabled = true;

    var url = '/api/operations/sites/' + encodeURIComponent(siteId) + '/devices?type=' + filter;
    fetch(url)
        .then(readJsonAnswer)
        .then(function(data) {
            if (!request.isCurrent()) return;  // An older site or request must not replace the current target.
            if (data.error) {
                showSelectError(deviceSelect, 'Cannot load the devices. ' + data.error);
                return;
            }
            populateDeviceOptions(deviceSelect, data.devices || [], data.reason);
        })
        .catch(function(err) {
            if (!request.isCurrent()) return;
            showSelectError(deviceSelect, 'Cannot load the devices. ' + err.message);
        });
}

function populateDeviceOptions(select, devices, reason) {
    if (devices.length === 0) {
        // Issue #3163: a blank control with no reason read as a stalled
        // portal. The server names the cause, so show that sentence.
        showSelectError(select, reason || 'No devices found.');
        return;
    }
    select.innerHTML = '<option value="">-- Select Device --</option>';
    devices.forEach(function(device) {
        var opt = document.createElement('option');
        opt.value = device.name || device.mac;
        opt.textContent = buildDeviceLabel(device);
        opt.dataset.deviceId = device.id;
        opt.dataset.deviceMac = device.mac;
        select.appendChild(opt);
    });
    select.disabled = false;
    select.title = '';  // Clear a reason an earlier empty answer left behind.
}

function buildDeviceLabel(device) {
    var label = device.name || device.mac;
    if (device.model) label += ' (' + device.model + ')';
    if (device.type) label += ' [' + device.type + ']';
    return label;
}

// ---------------------------------------------------------------------------
// Client Dropdown
// ---------------------------------------------------------------------------

function createClientDropdown(param) {
    var select = buildSelect(param);
    select.innerHTML = '<option value="">-- Select site first --</option>';
    select.disabled = true;

    select.addEventListener('change', function() { validateForm(); });
    return select;
}

function fetchClients(siteSelect, clientSelect) {
    var siteId = getSelectedDataAttr(siteSelect, 'siteId');
    if (!siteId) {
        clientSelect.innerHTML = '<option value="">-- Select site first --</option>';
        clientSelect.disabled = true;
        return;
    }

    clientSelect.innerHTML = '<option value="">Loading clients...</option>';
    clientSelect.disabled = true;

    fetch('/api/operations/sites/' + encodeURIComponent(siteId) + '/clients')
        .then(readJsonAnswer)
        .then(function(data) {
            if (data.error) {
                showSelectError(clientSelect, 'Cannot load the clients. ' + data.error);
                return;
            }
            populateClientOptions(clientSelect, data.clients || [], data.reason);
        })
        .catch(function(err) {
            showSelectError(clientSelect, 'Cannot load the clients. ' + err.message);
            clientSelect.disabled = false;
        });
}

function populateClientOptions(select, clients, reason) {
    if (clients.length === 0) {
        // Issue #3163: a blank control with no reason read as a stalled
        // portal. The server names the cause, so show that sentence.
        showSelectError(select, reason || 'No clients found.');
        return;
    }
    select.innerHTML = '<option value="">-- Select Client --</option>';
    clients.forEach(function(client, idx) {
        var opt = document.createElement('option');
        opt.value = String(idx);
        opt.textContent = buildClientLabel(client);
        opt.dataset.clientMac = client.mac;
        select.appendChild(opt);
    });
    select.disabled = false;
    select.title = '';  // Clear a reason an earlier empty answer left behind.
}

function buildClientLabel(client) {
    var label = client.mac;
    if (client.hostname) label = client.hostname + ' (' + client.mac + ')';
    if (client.ip) label += ' - ' + client.ip;
    return label;
}

// ---------------------------------------------------------------------------
// Choice / Text / Number Controls
// ---------------------------------------------------------------------------

function createChoiceDropdown(param) {
    var select = buildSelect(param);
    select.innerHTML = '<option value="">-- Select --</option>';
    (param.options || []).forEach(function(opt) {
        var option = document.createElement('option');
        option.value = opt.value;
        option.textContent = opt.label;
        if (param.default && opt.value === param.default) option.selected = true;
        select.appendChild(option);
    });
    select.addEventListener('change', function() {  // Rebuild dependent endpoint controls when the choice changes.
        if (param.dynamic_parameters) {
            renderDynamicParameters(param, select.value);  // Show only the prompts for the selected endpoint.
        }
        validateForm();  // Refresh the Run button after the dynamic field set changes.
    });
    return select;
}

function renderDynamicParameters(parentParam, parentValue) {
    removeDynamicParameters(parentParam.name);  // Remove controls from the previous endpoint choice.
    var dynamicParameters = readDynamicParameters(parentParam, parentValue);  // Read controls for the selected choice.
    var parentGroup = document.getElementById('param-group-' + parentParam.name);  // Insert controls after the chooser.
    if (!parentGroup) return;  // A missing parent means the form was redrawn before this event completed.
    insertDynamicParameters(parentParam, dynamicParameters, parentGroup);  // Add controls in prompt order.
}

function readDynamicParameters(parentParam, parentValue) {
    if (!parentValue) return [];  // No endpoint choice means there are no later prompts yet.
    var dynamicMap = parentParam.dynamic_parameters || {};  // The registry stores controls by chooser value.
    return dynamicMap[parentValue] || [];  // An endpoint with no later prompt returns an empty list.
}

function removeDynamicParameters(parentName) {
    var dynamicGroups = document.querySelectorAll('[data-dynamic-parent="' + parentName + '"]');  // Find old groups.
    Array.prototype.forEach.call(dynamicGroups, function(group) {  // Remove each old control group from the form.
        group.remove();  // Delete stale controls so their values cannot be submitted.
    });
    currentParameters = baseParameters.slice();  // Reset answer order to the server-sent controls.
}

function insertDynamicParameters(parentParam, dynamicParameters, parentGroup) {
    var insertionPoint = parentGroup;  // Keep each new group in the same order as the prompt list.
    var parentIndex = findParameterIndex(parentParam.name);  // Insert answers immediately after the chooser answer.
    dynamicParameters.forEach(function(dynamicParam, index) {  // Add every prompt control for this endpoint.
        var parameter = Object.assign({}, dynamicParam);  // Copy metadata so the registry object stays unchanged.
        parameter.dynamic_parent = parentParam.name;  // Mark the answer as owned by this chooser.
        currentParameters.splice(parentIndex + index + 1, 0, parameter);  // Preserve input queue order.
        var group = buildParameterGroup(parameter);  // Build the same control shape as static parameters.
        group.dataset.dynamicParent = parentParam.name;  // Let the next choice remove this group.
        insertionPoint.insertAdjacentElement('afterend', group);  // Place the control after the prior prompt.
        insertionPoint = group;  // Move the insertion point forward to preserve order.
    });
}

function findParameterIndex(parameterName) {
    for (var index = 0; index < currentParameters.length; index += 1) {  // Search current answer order.
        if (currentParameters[index].name === parameterName) return index;  // Return the owner prompt position.
    }
    return currentParameters.length - 1;  // Append safely if the owner is missing.
}

function createTextInput(param) {
    var input = document.createElement('input');
    input.type = 'text';
    input.className = 'form-control form-control-sm';
    input.name = param.name;
    input.id = 'param-' + param.name;
    input.placeholder = param.placeholder || '';
    if (param.default) input.value = param.default;
    if (param.required) input.required = true;
    input.addEventListener('input', function() { validateForm(); });
    return input;
}

function createNumberInput(param) {
    var input = document.createElement('input');
    input.type = 'number';
    input.className = 'form-control form-control-sm';
    input.name = param.name;
    input.id = 'param-' + param.name;
    input.placeholder = param.placeholder || '';
    if (param.default) input.value = param.default;
    if (param.min_value !== undefined) input.min = param.min_value;
    if (param.max_value !== undefined) input.max = param.max_value;
    if (param.required) input.required = true;
    input.addEventListener('input', function() { validateForm(); });
    return input;
}

// ---------------------------------------------------------------------------
// Shared Select Builder
// ---------------------------------------------------------------------------

function buildSelect(param) {
    var select = document.createElement('select');
    select.className = 'form-select form-select-sm';
    select.name = param.name;
    select.id = 'param-' + param.name;
    select.setAttribute('data-testid', 'param-' + param.name);
    if (param.required) select.required = true;
    return select;
}

function getSelectedDataAttr(select, attr) {
    var opt = select.options[select.selectedIndex];
    return opt ? (opt.dataset[attr] || '') : '';
}

// ---------------------------------------------------------------------------
// Dependency Chain Handling
// ---------------------------------------------------------------------------

function handleDependencyChange(parentName, parentValue) {
    currentParameters.forEach(function(param) {
        if (param.depends_on !== parentName) return;
        updateDependentField(param, parentValue);
    });
}

function updateDependentField(param, parentValue) {
    var group = document.getElementById('param-group-' + param.name);
    var control = document.getElementById('param-' + param.name);
    if (!group || !control) return;
    if (param.param_type === 'device' || param.param_type === 'client') {
        control.value = '';  // A new parent target must not retain an old device or client selection.
    }

    if (!parentValue) {
        group.style.display = 'none';
        return;
    }
    group.style.display = '';

    var siteSelect = document.getElementById('param-site_id');
    if (param.param_type === 'device' && siteSelect) {
        fetchDevices(siteSelect, control);
    } else if (param.param_type === 'client' && siteSelect) {
        fetchClients(siteSelect, control);
    }
}

// ---------------------------------------------------------------------------
// Form Validation
// ---------------------------------------------------------------------------

function validateForm() {
    var valid = parameterDataReady;
    var runBtn = document.getElementById('runBtn');

    currentParameters.forEach(function(param) {
        if (!isFieldInvalid(param)) return;
        valid = false;
    });

    if (runBtn && selectedCategory !== 'cli_only') {
        runBtn.disabled = !valid;
    }
    return valid;
}

function isFieldInvalid(param) {
    var control = document.getElementById('param-' + param.name);
    if (!param.required) return false;
    if (!control) return true;

    var group = document.getElementById('param-group-' + param.name);
    if (group && group.style.display === 'none') return false;

    var empty = !control.value || control.value === '';
    if (empty) {
        control.classList.add('is-invalid');
    } else {
        control.classList.remove('is-invalid');
    }
    return empty;
}

// ---------------------------------------------------------------------------
// Run Operation
// ---------------------------------------------------------------------------

function runSelectedOperation() {
    if (selectedMenuNumber === null) return;
    if (selectedCategory === 'cli_only') return;
    if (!parameterDataReady) return;
    if (currentParameters.length > 0 && !validateForm()) return;

    var inputAnswers = collectInputAnswers();
    var btn = document.getElementById('runBtn');
    btn.disabled = true;
    btn.textContent = 'Starting...';
    resetExecutionPanel();

    var body = { menu_number: selectedMenuNumber };
    var contextAnswers = collectInputContextAnswers();
    var contextOnly = currentParameters.length > 0 &&
        currentParameters.every(function(param) { return Boolean(param.answer_context); });
    if (contextOnly) {
        body.parameters = { input_context_answers: contextAnswers };
    } else if (inputAnswers.length > 0) {
        body.parameters = { input_answers: inputAnswers };
    }

    fetch('/api/operations/run', {
        method: 'POST',
        headers: {
            'Content-Type': 'application/json',
            'X-CSRFToken': getCsrfToken()
        },
        body: JSON.stringify(body)
    })
    .then(readJsonAnswer)
    .then(function(data) {
        if (data.error) {
            showError(data.error);
            btn.disabled = false;
            btn.textContent = 'Run Operation';
            return;
        }
        currentRunId = data.run_id;
        setStatus('running', 'Operation started');
        setElementVisible('stopBtn', true);  // Issue #3030: the class hides this control, not the inline style.
        startSSEStream(data.run_id);
    })
    .catch(function(err) {
        showError('Failed to start operation: ' + err.message);
        btn.disabled = false;
        btn.textContent = 'Run Operation';
    });
}

function collectInputAnswers() {
    var answers = [];
    currentParameters.forEach(function(param) {
        var control = document.getElementById('param-' + param.name);
        answers.push(control ? (control.value || '') : '');
    });
    return answers;
}

function collectInputContextAnswers() {
    var answers = {};
    currentParameters.forEach(function(param) {
        if (!param.answer_context) return;
        var control = document.getElementById('param-' + param.name);
        answers[param.answer_context] = control ? (control.value || '') : '';
    });
    return answers;
}

function stopRunningOperation() {
    if (!currentRunId) return;
    var btn = document.getElementById('stopBtn');
    btn.disabled = true;
    btn.textContent = 'Stopping...';

    fetch('/api/operations/stop/' + encodeURIComponent(currentRunId), {
        method: 'POST',
        headers: { 'X-CSRFToken': getCsrfToken() }
    })
    .then(readJsonAnswer)
    .then(function(data) {
        if (data.error) {
            appendLog('Stop request failed: ' + data.error, 'WARNING');
            btn.disabled = false;
            btn.textContent = 'Stop Operation';
        } else {
            appendLog('Stop signal sent - operation will stop after current cycle.', 'WARNING');
            setStatus('failed', 'Stopped by user');
            finishRun();
        }
    })
    .catch(function(err) {
        appendLog('Stop request error: ' + err.message, 'WARNING');
        btn.disabled = false;
        btn.textContent = 'Stop Operation';
    });
}

// ---------------------------------------------------------------------------
// SSE Streaming
// ---------------------------------------------------------------------------

function startSSEStream(runId) {
    if (currentSSE) {
        currentSSE.close();
    }

    var url = '/api/operations/stream?run_id=' + encodeURIComponent(runId);
    var source = new EventSource(url);
    currentSSE = source;
    startRunStatusReconciliation(runId);  // Recover terminal state when the stream stays open but loses one event.

    source.addEventListener('log', function(event) {
        var data = JSON.parse(event.data);
        appendLog(data.message, data.level || 'INFO');
    });

    source.addEventListener('debug_log', function(event) {
        var data = JSON.parse(event.data);
        appendDebugLog(data.message, data.level || 'DEBUG');
    });

    source.addEventListener('status', function(event) {
        var data = JSON.parse(event.data);
        if (data.status === 'running') {
            setStatus('running', data.description || 'Running...');
        }
    });

    source.addEventListener('progress', function(event) {
        var data = JSON.parse(event.data);
        updateProgress(data.percent || 0, data.message || '');
    });

    source.addEventListener('complete', function(event) {
        var data = JSON.parse(event.data);
        if (currentRunId !== runId) return;  // Ignore a late terminal event from a replaced run.
        updateProgress(100, 'Done');  // Finish the bar before setting the final status message.
        setStatus('complete', data.message || 'Operation completed');  // Keep a no-output reason visible.
        showOutputFiles(data.output_files || []);
        finishRun();
    });

    source.addEventListener('error_event', function(event) {
        var data = JSON.parse(event.data);
        if (currentRunId !== runId) return;  // Ignore a late failure from a replaced run.
        setStatus('error', data.message || 'Operation failed');
        appendLog('ERROR: ' + (data.message || 'Unknown error'), 'ERROR');
        finishRun();
    });

    source.addEventListener('heartbeat', function() {
        // Keep-alive; nothing to display
    });

    source.onerror = function() {
        // Connection lost - check status via REST fallback
        if (currentRunId === runId) {
            reconcileRunStatus(runId);  // Reuse the one-request guard instead of starting a parallel read.
        }
        source.close();
    };
}

function checkRunStatus(runId) {
    return fetch('/api/operations/status/' + encodeURIComponent(runId))
        .then(readJsonAnswer)
        .then(function(data) {
            if (currentRunId !== runId) return;  // A stale answer must not finish a newer operation.
            if (data.status === 'completed') {
                updateProgress(100, 'Done');  // Finish the bar before setting the final status message.
                setStatus('complete', data.completion_message || 'Operation completed');  // Show the no-output reason when the run has no file.
                showOutputFiles(data.output_files || []);
                finishRun();
            } else if (data.status === 'failed') {
                setStatus('error', data.error_message || 'Operation failed');
                appendLog('ERROR: ' + (data.error_message || 'Unknown error'), 'ERROR');
                finishRun();
            }
        })
        .catch(function(err) {
            if (currentRunId === runId) {  // Keep a live run eligible for the next bounded reconciliation attempt.
                appendLog('Could not check operation status: ' + err.message, 'WARNING');  // State the recoverable read failure.
            }
        });
}

function startRunStatusReconciliation(runId) {
    stopRunStatusReconciliation();  // Replace the prior run timer before this run owns the browser state.
    scheduleRunStatusReconciliation(runId);  // Wait one bounded interval before the first authoritative read.
}

function scheduleRunStatusReconciliation(runId) {
    if (currentRunId !== runId) return;  // A finished or replaced run needs no later request.
    runStatusTimer = setTimeout(function() {  // Use a timeout chain so slow requests never accumulate.
        runStatusTimer = null;  // Clear the consumed handle before the request starts.
        reconcileRunStatus(runId);  // Ask the existing endpoint for the authoritative state.
    }, RUN_STATUS_RECONCILE_MS);
}

function reconcileRunStatus(runId) {
    if (currentRunId !== runId) return;  // Stop when another run replaced this one.
    if (runStatusRequestRunId !== null) {  // One pending request is the maximum allowed.
        scheduleRunStatusReconciliation(runId);  // Try again after the same bounded interval.
        return;
    }
    runStatusRequestRunId = runId;  // Mark this run as the owner of the pending request.
    checkRunStatus(runId).finally(function() {  // Release the request slot after success or failure.
        if (runStatusRequestRunId === runId) runStatusRequestRunId = null;  // Do not clear a newer owner.
        scheduleRunStatusReconciliation(runId);  // Continue only while this run remains active.
    });
}

function stopRunStatusReconciliation() {
    if (runStatusTimer !== null) clearTimeout(runStatusTimer);  // Cancel the one scheduled status read.
    runStatusTimer = null;  // Remove the consumed handle from browser state.
}

// ---------------------------------------------------------------------------
// UI Helpers
// ---------------------------------------------------------------------------

function clearExecutionPanel() {
    document.getElementById('logViewer').innerHTML = '';  // Remove the prior run log before the next selection can mislead the operator.
    document.getElementById('debugLogViewer').innerHTML = '';  // Remove prior debug lines because they belong to another run.
    setElementVisible('debugLogToggle', false);  // Hide the debug control until the new run creates debug lines.
    setElementVisible('debugLogPanel', false);  // Close the debug panel so an old trace is not visible.
    document.getElementById('debugLogCount').textContent = '0';  // Reset the count to match the cleared debug log.
    setElementVisible('outputFiles', false);  // Hide the old file list until a new run reports files.
    document.getElementById('outputFileList').innerHTML = '';  // Remove old file links that can belong to another operation.
    renderedOutputIdentity = null;  // Let the next run render a file path that the prior run also used.
    if (typeof OperationResults !== 'undefined') OperationResults.reset();  // Clear the table of the previous run.
    updateProgress(0, '');  // Reset the bar so the next run starts from a neutral state.
    setStatus('pending', 'Waiting...');  // Reset the badge so a prior Complete state does not carry forward.
}

function resetExecutionPanel() {
    setElementVisible('executionPanel', true);  // Issue #3030: the class hides this panel, not the inline style.
    clearExecutionPanel();  // Run starts and reconnects must reveal the fresh execution panel.
}

function appendLog(message, level) {
    var viewer = document.getElementById('logViewer');
    var line = document.createElement('div');
    line.className = 'log-line';
    if (level === 'ERROR' || level === 'CRITICAL') {
        line.classList.add('text-danger');
    } else if (level === 'WARNING') {
        line.classList.add('text-warning');
    }
    var ts = new Date().toLocaleTimeString();
    line.textContent = '[' + ts + '] ' + message;
    viewer.appendChild(line);
    viewer.scrollTop = viewer.scrollHeight;
}

function appendDebugLog(message, level) {
    var toggle = document.getElementById('debugLogToggle');
    var viewer = document.getElementById('debugLogViewer');
    var counter = document.getElementById('debugLogCount');
    setElementVisible(toggle, true);  // Issue #3030: the class must go, or the toggle stays hidden.
    var count = parseInt(counter.textContent || '0', 10) + 1;
    counter.textContent = count;
    var line = document.createElement('div');
    line.className = 'log-line text-muted';
    var ts = new Date().toLocaleTimeString();
    line.textContent = '[' + ts + '] ' + message;
    viewer.appendChild(line);
    if (isElementVisible('debugLogPanel')) {
        viewer.scrollTop = viewer.scrollHeight;
    }
}

function toggleDebugLog() {
    var btn = document.getElementById('debugLogToggle');
    var viewer = document.getElementById('debugLogViewer');
    var opening = !isElementVisible('debugLogPanel');  // Issue #3030: read the class, not the inline style.
    setElementVisible('debugLogPanel', opening);
    var arrow = opening ? '&#9660;' : '&#9654;';  // A filled arrow points down while the panel is open.
    btn.innerHTML = arrow + ' Debug Log <span class="badge bg-secondary ms-1" id="debugLogCount">' +
        document.getElementById('debugLogCount').textContent + '</span>';
    if (opening) viewer.scrollTop = viewer.scrollHeight;  // Show the newest line when the panel opens.
}

function updateProgress(percent, message) {
    var bar = document.getElementById('progressBar');
    var pct = Math.min(100, Math.max(0, percent));
    bar.style.width = pct + '%';
    bar.setAttribute('aria-valuenow', pct);
    bar.textContent = pct + '%';

    if (message) {
        document.getElementById('statusMessage').textContent = message;
    }
}

function setStatus(state, message) {
    var badge = document.getElementById('statusBadge');
    badge.textContent = state.charAt(0).toUpperCase() + state.slice(1);

    badge.className = 'badge';
    if (state === 'running') {
        badge.classList.add('bg-primary');
    } else if (state === 'complete') {
        badge.classList.add('bg-success');
    } else if (state === 'error') {
        badge.classList.add('bg-danger');
    } else {
        badge.classList.add('bg-secondary');
    }

    if (message) {
        document.getElementById('statusMessage').textContent = message;
    }
}

function showError(msg) {
    resetExecutionPanel();
    setStatus('error', msg);
    appendLog(msg, 'ERROR');
}

function showOutputFiles(files) {
    var outputFiles = Array.isArray(files) ? files.filter(function(file, index, values) {
        return values.indexOf(file) === index;  // Keep one row for each exact server path in this delivery.
    }) : [];  // Normalize an absent server list to one empty set.
    var identity = JSON.stringify([currentRunId, outputFiles]);  // Key the set by run identity and exact file paths.
    if (renderedOutputIdentity === identity) return;  // REST replay and terminal SSE can carry the same set.
    renderedOutputIdentity = identity;  // Store the complete ordered set before any asynchronous preview starts.
    // Issue #3048: a log cannot be sorted, filtered, or opened, so the rows of
    // the run also land in the results table under this list.
    if (typeof OperationResults !== 'undefined') OperationResults.showForRun(outputFiles);  // Apply empty sets too.

    var panel = document.getElementById('outputFiles');  // Read the file panel after the result helper updates.
    var list = document.getElementById('outputFileList');  // Replace the full set instead of appending a replay.
    list.innerHTML = '';  // Remove files that are not part of the current authoritative set.
    if (outputFiles.length === 0) {  // A no-output terminal state must close a stale file panel.
        setElementVisible(panel, false);  // Hide the panel because it holds no current run file.
        return;
    }
    setElementVisible(panel, true);  // Issue #3030: the class hides the result list, not the inline style.
    outputFiles.forEach(function(file) {  // Render each distinct server path one time.
        appendOutputFile(list, file);  // Keep link construction separate from set reconciliation.
    });
}

function appendOutputFile(list, file) {
    var li = document.createElement('li');  // Build one row for one stable server file path.
    li.className = 'd-flex gap-2 align-items-center mb-1';  // Keep the existing compact output layout.
    li.dataset.runId = currentRunId || '';  // Record the run portion of the stable browser identity.
    li.dataset.outputPath = file;  // Record the exact server path without using display text as identity.

    var link = document.createElement('a');  // Build the download action for this exact file.
    link.href = '/api/data/download/' + encodeURIComponent(file);  // Keep the server path inside one URL segment.
    link.textContent = file;  // Show the exact path that identifies the output.
    link.className = 'text-accent';  // Preserve the existing portal link treatment.
    li.appendChild(link);  // Put the download action first in the output row.

    if (typeof DataPreviewModal !== 'undefined' && isPreviewable(file)) {  // Add preview only for supported files.
        li.appendChild(buildPreviewButton(file));  // Reuse the existing preview button behavior.
    }
    list.appendChild(li);  // Add the complete file row to the authoritative set.
}

function buildPreviewButton(filepath) {
    var btn = document.createElement('button');
    btn.className = 'btn btn-sm btn-outline-primary';
    btn.textContent = 'Preview';
    btn.onclick = function() { DataPreviewModal.open(filepath); };
    return btn;
}

function isPreviewable(filename) {
    var ext = filename.split('.').pop().toLowerCase();
    return ['csv', 'json', 'log', 'db', 'sqlite'].indexOf(ext) >= 0;
}

function finishRun() {
    stopRunStatusReconciliation();  // A terminal state needs no further authoritative checks.
    currentRunId = null;  // Clear the run identity before a late async response can apply.
    if (currentSSE) currentSSE.close();  // Release an open stream when REST reconciliation finishes the run.
    currentSSE = null;  // Remove the closed source from browser state.
    var btn = document.getElementById('runBtn');
    btn.disabled = false;
    btn.textContent = 'Run Operation';
    var stopBtn = document.getElementById('stopBtn');
    setElementVisible(stopBtn, false);
    stopBtn.disabled = false;
    stopBtn.textContent = 'Stop Operation';
    refreshActiveOps();
}

// ---------------------------------------------------------------------------
// Active Operations Panel
// ---------------------------------------------------------------------------

function refreshActiveOps() {
    fetch('/api/operations/active')
        .then(readJsonAnswer)
        .then(function(data) {
            var runs = data.active_runs || data.active || [];
            renderActiveOps(runs);
        })
        .catch(function() {
            // Silently fail - non-critical
        });
}

function renderActiveOps(runs) {
    var panel = document.getElementById('activeOpsPanel');
    var list = document.getElementById('activeOpsList');

    if (runs.length === 0) {
        setElementVisible(panel, false);
        return;
    }

    setElementVisible(panel, true);  // Issue #3030: the class hides this list, not the inline style.
    list.innerHTML = '';
    runs.forEach(function(run) {
        var div = document.createElement('div');
        div.className = 'portal-card mb-2 p-2';
        div.style.cursor = 'pointer';
        div.title = 'Click to view logs and manage this operation';
        var isActive = (currentRunId === run.run_id);
        if (isActive) {
            div.style.borderLeft = '3px solid var(--accent-color, #0d6efd)';
        }
        div.innerHTML = '<div class="d-flex justify-content-between align-items-center">' +
            '<div><strong>Menu ' + escapeHtml(run.menu_number) + '</strong> ' +
            '<span class="badge bg-primary">Running</span>' +
            '<br><small class="text-muted">' + escapeHtml(run.description || '') + '</small>' +
            '<br><small class="text-muted" style="font-size:0.7rem">' +
            escapeHtml(run.run_id || '') + '</small></div>' +
            '<button class="btn btn-sm btn-outline-danger ms-2 stop-active-btn" ' +
            'title="Stop this operation" ' +
            'onclick="event.stopPropagation(); stopActiveOperation(\'' +
            escapeHtml(run.run_id) + '\')">' +
            'Stop</button></div>';
        div.addEventListener('click', function() {
            reconnectToOperation(run.run_id, run.menu_number, run.description);
        });
        list.appendChild(div);
    });
}

function reconnectToOperation(runId, menuNumber, description) {
    if (currentSSE) { currentSSE.close(); }
    currentRunId = runId;
    selectedMenuNumber = menuNumber;

    var titleEl = document.getElementById('selectedOpTitle');
    var descEl = document.getElementById('selectedOpDesc');
    titleEl.textContent = 'Menu ' + menuNumber;
    descEl.textContent = description || '';
    setElementVisible('selectedOp', true);  // Issue #3030: the class hides this panel, not the inline style.

    setElementVisible('parameterForm', false);
    setElementVisible('cliOnlyPanel', false);
    document.getElementById('runBtn').disabled = true;
    document.getElementById('runBtn').textContent = 'Running...';
    setElementVisible('stopBtn', true);

    resetExecutionPanel();
    setStatus('running', 'Reconnected to Menu ' + menuNumber);
    replayExistingLogs(runId);
    startSSEStream(runId);
}

function replayExistingLogs(runId) {
    fetch('/api/operations/status/' + encodeURIComponent(runId))
        .then(readJsonAnswer)
        .then(function(data) {
            if (data.log_messages) {
                data.log_messages.forEach(function(entry) {
                    appendLog(entry.message, entry.level || 'INFO');
                });
            }
            if (data.debug_messages) {
                data.debug_messages.forEach(function(entry) {
                    appendDebugLog(entry.message, entry.level || 'DEBUG');
                });
            }
            showOutputFiles(data.output_files || []);  // Apply empty sets so a stale loading preview closes.
            if (data.status === 'completed') {
                updateProgress(100, 'Done');  // Finish the bar before setting the final status message.
                setStatus('complete', data.completion_message || 'Operation completed');  // Preserve the no-output reason during a reconnect.
                finishRun();
            } else if (data.status === 'failed') {
                setStatus('error', data.error_message || 'Operation failed');
                finishRun();
            }
        })
        .catch(function(err) {
            appendLog('Could not load existing logs: ' + err.message, 'WARNING');
        });
}

function stopActiveOperation(runId) {
    fetch('/api/operations/stop/' + encodeURIComponent(runId), {
        method: 'POST',
        headers: { 'X-CSRFToken': getCsrfToken() }
    })
    .then(readJsonAnswer)
    .then(function(data) {
        if (data.error) {
            alert('Stop failed: ' + data.error);
        } else {
            refreshActiveOps();
        }
    })
    .catch(function(err) {
        alert('Stop request error: ' + err.message);
    });
}

// ---------------------------------------------------------------------------
// Search Filter
// ---------------------------------------------------------------------------

function setupSearch() {
    var input = document.getElementById('opSearch');
    if (!input) { return; }

    input.addEventListener('input', function() {
        var query = input.value.toLowerCase().trim();
        document.querySelectorAll('.op-item').forEach(function(item) {
            var text = item.textContent.toLowerCase();
            item.style.display = text.indexOf(query) >= 0 ? '' : 'none';
        });
        updateCategoryCounts();
    });
}

function updateCategoryCounts() {
    document.querySelectorAll('.accordion-item').forEach(function(categoryItem) {
        var visibleCount = 0;
        categoryItem.querySelectorAll('.op-item').forEach(function(item) {
            if (item.style.display !== 'none') {
                visibleCount += 1;
            }
        });
        var count = categoryItem.querySelector('.op-count');
        if (count) {
            count.textContent = String(visibleCount);
        }
    });
}

// ---------------------------------------------------------------------------
// Utility
// ---------------------------------------------------------------------------

function escapeHtml(text) {
    var div = document.createElement('div');
    div.appendChild(document.createTextNode(text));
    return div.innerHTML;
}

// ---------------------------------------------------------------------------
// Initialization
// ---------------------------------------------------------------------------

document.addEventListener('DOMContentLoaded', function() {
    loadOperations();
    setupSearch();
    refreshActiveOps();
    setInterval(refreshActiveOps, 5000);
});
