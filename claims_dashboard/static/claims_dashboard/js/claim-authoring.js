(function () {
    "use strict";

    // Each multiple picker owns its pending files; selecting again appends.
    var pendingUploads = new WeakMap();
    function renderPendingUploads(input, files) {
        var transfer = new DataTransfer();
        files.forEach(function (file) { transfer.items.add(file); });
        input.files = transfer.files;
        pendingUploads.set(input, files);
        var list = input.nextElementSibling;
        if (!list || !list.hasAttribute("data-pending-uploads")) {
            list = document.createElement("ul");
            list.setAttribute("data-pending-uploads", "");
            list.setAttribute("aria-live", "polite");
            list.className = "list-unstyled mt-2 mb-0";
            input.insertAdjacentElement("afterend", list);
        }
        list.replaceChildren();
        files.forEach(function (file, index) {
            var row = document.createElement("li");
            row.className = "d-flex align-items-center gap-2 mb-1";
            var name = document.createElement("span");
            name.className = "text-truncate small pending-upload-name";
            name.title = file.name;
            name.textContent = file.name;
            var remove = document.createElement("button");
            remove.type = "button";
            remove.className = "btn btn-sm btn-soft-danger";
            remove.textContent = "\u062d\u0630\u0641";
            remove.setAttribute("aria-label", remove.textContent + " " + file.name);
            remove.addEventListener("click", function () {
                var remaining = (pendingUploads.get(input) || []).slice();
                remaining.splice(index, 1);
                renderPendingUploads(input, remaining);
                input.dispatchEvent(new Event("input", { bubbles: true }));
            });
            row.append(name, remove);
            list.append(row);
        });
    }
    document.addEventListener("change", function (event) {
        var input = event.target;
        if (!input.matches('input[type="file"][multiple]')) return;
        var files = (pendingUploads.get(input) || []).slice();
        Array.from(input.files).forEach(function (file) {
            if (!files.some(function (existing) {
                return existing.name === file.name && existing.size === file.size && existing.lastModified === file.lastModified;
            })) files.push(file);
        });
        renderPendingUploads(input, files);
    });
    document.addEventListener("reset", function (event) {
        event.target.querySelectorAll('input[type="file"][multiple]').forEach(function (input) {
            pendingUploads.delete(input);
            var list = input.nextElementSibling;
            if (list && list.hasAttribute("data-pending-uploads")) list.remove();
        });
    });

    // Files retained by the server belong to their original field, not to a business row yet.
    var retainedData = document.getElementById("pending-authoring-uploads");
    if (retainedData) {
        JSON.parse(retainedData.textContent).forEach(function (file) {
            var input = Array.from(document.querySelectorAll('input[type="file"]')).find(function (field) { return field.name === file.field; });
            if (!input) return;
            var row = document.createElement("div");
            row.className = "d-flex align-items-center gap-2 my-2";
            row.dataset.retainedUpload = file.id;
            var link = document.createElement("a");
            link.href = file.url;
            link.target = "_blank";
            link.rel = "noopener";
            link.className = "text-truncate small";
            link.style.maxWidth = "240px";
            link.title = file.name;
            link.textContent = file.name;
            if (file.is_image) {
                var image = document.createElement("img");
                image.src = file.url;
                image.alt = "";
                image.width = image.height = 48;
                image.style.objectFit = "contain";
                row.append(image);
            }
            var label = document.createElement("label");
            label.className = "d-flex align-items-center gap-1 small flex-shrink-0";
            var remove = document.createElement("input");
            remove.type = "checkbox";
            remove.name = "remove_pending_uploads";
            remove.value = file.id;
            remove.className = "form-check-input";
            label.append(remove, document.createTextNode("\u062d\u0630\u0641"));
            row.append(link, label);
            input.parentElement.append(row);
        });
    }

    // Scrolling the page must never change a focused number input.
    document.addEventListener("wheel", function () {
        var active = document.activeElement;
        if (active && active.tagName === "INPUT" && active.type === "number") active.blur();
    }, { passive: true });

    function showTab(tabId) {
        var trigger = document.getElementById(tabId);
        if (!trigger) return;
        bootstrap.Tab.getOrCreateInstance(trigger).show();
        trigger.scrollIntoView({ behavior: "smooth", block: "nearest", inline: "center" });
    }

    // ---- Stage alarms: a stage whose fields need attention is shown in red ----
    var SERVER_ERROR_SELECTOR = ".invalid-feedback.d-block, .alert-danger, .text-danger.small, .is-invalid";

    function stageTrigger(pane) {
        return document.querySelector('[data-bs-target="#' + pane.id + '"]');
    }

    function paneHasInvalidField(pane) {
        return Array.from(pane.querySelectorAll("input, select, textarea")).some(function (field) {
            return !field.disabled && field.type !== "hidden" && !field.closest("template") && !field.checkValidity();
        });
    }

    function refreshStageAlarm(pane) {
        var trigger = stageTrigger(pane);
        if (!trigger) return;
        var alarmed = !!pane.querySelector(SERVER_ERROR_SELECTOR) || (pane.dataset.checkInvalid === "true" && paneHasInvalidField(pane));
        trigger.classList.toggle("has-error", alarmed);
    }

    function refreshAllStageAlarms(root) {
        (root || document).querySelectorAll(".authoring-stage-box .tab-pane").forEach(refreshStageAlarm);
    }

    function markInvalidPanes(form) {
        form.querySelectorAll(".authoring-stage-box .tab-pane").forEach(function (pane) {
            pane.dataset.checkInvalid = "true";
            refreshStageAlarm(pane);
        });
    }

    function clearFieldError(field) {
        var wrapper = field.closest(".mb-3, .form-check, td, .col-12, [class*='col-']");
        if (wrapper) wrapper.querySelectorAll(".invalid-feedback").forEach(function (node) { node.remove(); });
        field.classList.remove("is-invalid");
    }

    ["input", "change"].forEach(function (type) {
        document.addEventListener(type, function (event) {
            var field = event.target;
            if (!field || !field.closest) return;
            var pane = field.closest(".authoring-stage-box .tab-pane");
            if (!pane) return;
            clearFieldError(field);
            refreshStageAlarm(pane);
        });
    });

    refreshAllStageAlarms();

    function validatePane(button) {
        var pane = button.closest(".tab-pane");
        if (!pane) return true;
        var fields = Array.from(pane.querySelectorAll("input, select, textarea")).filter(function (field) {
            return !field.disabled && field.type !== "hidden";
        });
        var invalid = fields.find(function (field) { return !field.checkValidity(); });
        pane.classList.add("was-validated");
        pane.dataset.checkInvalid = "true";
        refreshStageAlarm(pane);
        if (invalid) {
            invalid.reportValidity();
            invalid.focus({ preventScroll: true });
            invalid.scrollIntoView({ behavior: "smooth", block: "center" });
            return false;
        }
        return true;
    }

    document.querySelectorAll("[data-next-tab]").forEach(function (button) {
        button.addEventListener("click", function () {
            if (validatePane(button)) showTab(button.dataset.nextTab);
        });
    });

    document.querySelectorAll("[data-previous-tab]").forEach(function (button) {
        button.addEventListener("click", function () { showTab(button.dataset.previousTab); });
    });

    function setPanelEnabled(panel, enabled) {
        if (!panel) return;
        panel.classList.toggle("d-none", !enabled);
        panel.querySelectorAll("input, select, textarea, button").forEach(function (field) {
            if (!field.matches("[data-keep-enabled]")) field.disabled = !enabled;
            if (field._choices) {
                if (enabled) field._choices.enable();
                else field._choices.disable();
            }
        });
    }

    function updateMemberMode() {
        var selected = document.querySelector('input[name="member-link-member_mode"]:checked');
        if (!selected) return;
        document.querySelectorAll('[data-member-panel="new"]').forEach(function (panel) {
            setPanelEnabled(panel, selected.value === "new");
        });
        document.querySelectorAll('[data-member-panel="existing"]').forEach(function (panel) {
            setPanelEnabled(panel, selected.value === "existing");
        });
    }

    document.querySelectorAll('input[name="member-link-member_mode"]').forEach(function (radio) {
        radio.addEventListener("change", updateMemberMode);
    });
    updateMemberMode();

    // The person's membership number is hidden on this page and mirrors the claim's file
    // number for brand-new people/claims created together, so staff only fill in one number.
    document.querySelectorAll("[data-mirror-source]").forEach(function (hiddenField) {
        var source = document.getElementById(hiddenField.dataset.mirrorSource);
        if (!source) return;
        var sync = function () { hiddenField.value = source.value; };
        source.addEventListener("input", sync);
        sync();
    });

    function updateDocumentSection(section) {
        var toggle = section.querySelector("[data-document-toggle]");
        var fields = section.querySelector("[data-document-fields]");
        var state = section.querySelector("[data-document-state]");
        if (!toggle || !fields) return;
        fields.querySelectorAll("input, select, textarea").forEach(function (field) {
            field.disabled = !toggle.checked;
            if (field.dataset.requiredWhenEnabled === "true") field.required = toggle.checked;
        });
        if (state) {
            state.textContent = toggle.checked ? "ثبت می‌شود" : "وجود ندارد";
            state.className = toggle.checked
                ? "badge bg-success-subtle text-success ms-2"
                : "badge bg-light text-muted ms-2";
        }
    }

    document.querySelectorAll("[data-document-section]").forEach(function (section) {
        var toggle = section.querySelector("[data-document-toggle]");
        if (toggle) toggle.addEventListener("change", function () { updateDocumentSection(section); });
        updateDocumentSection(section);
    });

    function initBoolToggles(root) {
        (root || document).querySelectorAll("[data-bool-toggle]").forEach(function (group) {
            if (group.dataset.bound === "true") return;
            var checkbox = document.getElementById(group.dataset.boolToggle);
            if (!checkbox) return;
            group.dataset.bound = "true";
            var radios = group.querySelectorAll('input[type="radio"]');
            radios.forEach(function (radio) {
                radio.addEventListener("change", function () {
                    if (!radio.checked) return;
                    checkbox.checked = radio.value === "yes";
                    checkbox.dispatchEvent(new Event("change", { bubbles: true }));
                });
            });
        });
    }
    initBoolToggles();

    function renumberRows(container) {
        var visibleIndex = 0;
        container.querySelectorAll("[data-form-row]").forEach(function (row) {
            if (row.classList.contains("d-none")) return;
            visibleIndex += 1;
            var label = row.querySelector("[data-row-number]");
            if (label) label.textContent = visibleIndex.toLocaleString("fa-IR");
        });
    }

    function bindRemoveButton(row, container) {
        var button = row.querySelector("[data-remove-form]");
        if (!button || button.dataset.bound === "true") return;
        button.dataset.bound = "true";
        button.addEventListener("click", function () {
            var deleteField = row.querySelector('input[name$="-DELETE"]');
            if (deleteField) deleteField.checked = true;
            row.querySelectorAll("input, select, textarea").forEach(function (field) {
                if (field !== deleteField && field.type !== "hidden") field.disabled = true;
            });
            row.classList.add("d-none");
            renumberRows(container);
        });
    }

    function initializeFormset(prefix) {
        var container = document.querySelector('[data-formset="' + prefix + '"]');
        var addButton = document.querySelector('[data-add-form="' + prefix + '"]');
        var totalField = document.getElementById("id_" + prefix + "-TOTAL_FORMS");
        var template = document.getElementById(prefix + "-empty-form");
        if (!container || !addButton || !totalField || !template) return;

        container.querySelectorAll("[data-form-row]").forEach(function (row) { bindRemoveButton(row, container); });
        renumberRows(container);

        addButton.addEventListener("click", function () {
            var index = parseInt(totalField.value, 10);
            var wrapper = document.createElement("div");
            wrapper.innerHTML = template.innerHTML.replace(/__prefix__/g, index).trim();
            var row = wrapper.firstElementChild;
            container.appendChild(row);
            totalField.value = index + 1;
            bindRemoveButton(row, container);
            renumberRows(container);
            var firstInput = row.querySelector("input:not([type=hidden]), select, textarea");
            if (firstInput) firstInput.focus();
        });
    }

    initializeFormset("phones");
    initializeFormset("memberships");
    initializeFormset("payments");
    initializeFormset("poa");

    // --- بنچاق rows (step 4). Every بنچاق owns a nested list of registered
    // deeds, so its row is not a plain [data-form-row]: the outer list uses
    // data-ntd-row and the nested lists reuse initializeFormset() with their own
    // prefix. When a new بنچاق row is built from the empty template, "__ntd__"
    // becomes its index and the outer "__prefix__" tokens are replaced, while the
    // nested template's own "__prefix__" (the part right after "-rod-") is kept
    // for when a registered deed is added inside that row.
    function initNtdList() {
        var list = document.querySelector("[data-ntd-list]");
        if (!list) return;
        var prefix = list.dataset.ntdPrefix;
        var addButton = document.querySelector('[data-add-ntd="' + prefix + '"]');
        var totalField = document.getElementById("id_" + prefix + "-TOTAL_FORMS");
        var template = document.getElementById(prefix + "-empty-form");
        var note = document.querySelector("[data-ntd-empty-note]");
        if (!addButton || !totalField || !template) return;

        function visibleRows() {
            return Array.from(list.querySelectorAll(":scope > [data-ntd-row]")).filter(function (row) {
                return !row.classList.contains("d-none");
            });
        }

        function renumber() {
            var rows = visibleRows();
            rows.forEach(function (row, index) {
                var label = row.querySelector("[data-ntd-number]");
                if (label) label.textContent = (index + 1).toLocaleString("fa-IR");
            });
            if (note) note.classList.toggle("d-none", rows.length > 0);
        }

        function bindRow(row) {
            if (row.dataset.bound === "true") return;
            row.dataset.bound = "true";
            var nestedList = row.querySelector("[data-formset]");
            if (nestedList) initializeFormset(nestedList.dataset.formset);
            var removeButton = row.querySelector("[data-remove-ntd]");
            if (!removeButton) return;
            removeButton.addEventListener("click", function () {
                var deleteField = row.querySelector("[data-ntd-delete] input");
                if (deleteField) deleteField.checked = true;
                row.querySelectorAll("input, select, textarea").forEach(function (field) {
                    if (field !== deleteField && field.type !== "hidden") field.disabled = true;
                });
                row.classList.add("d-none");
                renumber();
            });
        }

        list.querySelectorAll(":scope > [data-ntd-row]").forEach(bindRow);
        renumber();

        addButton.addEventListener("click", function () {
            var index = parseInt(totalField.value, 10);
            var html = template.innerHTML
                .replace(/__ntd__/g, index)
                .replace(/(?<!-rod-)__prefix__/g, index)
                .trim();
            var wrapper = document.createElement("div");
            wrapper.innerHTML = html;
            var row = wrapper.firstElementChild;
            list.appendChild(row);
            totalField.value = index + 1;
            bindRow(row);
            renumber();
            var firstInput = row.querySelector("input:not([type=hidden]), select, textarea");
            if (firstInput) firstInput.focus();
        });
    }

    initNtdList();

    function initChoices(root) {
        if (!window.Choices) return;
        (root || document).querySelectorAll("select[data-choice]").forEach(function (select) {
            if (select._choices || select.closest("template")) return;
            select._choices = new Choices(select, {
                allowHTML: false,
                itemSelectText: "",
                noResultsText: "نتیجه‌ای یافت نشد",
                noChoicesText: "گزینه‌ای وجود ندارد",
                searchPlaceholderValue: "جستجو",
                shouldSort: false,
                removeItemButton: select.multiple,
            });
        });
    }

    // --- "شخص شریک" entries (create page only; see partner_list.html).
    // Every entry -- the fixed first one and every added one -- has the same
    // new/existing choice, person form, phone list and share field.
    var partnerList = document.querySelector("[data-partner-list]");

    function partnerEntries() {
        return partnerList ? Array.from(partnerList.querySelectorAll("[data-partner-entry]")) : [];
    }

    function activePartnerEntries() {
        return partnerEntries().filter(function (entry) { return !entry.classList.contains("d-none"); });
    }

    function renumberPartners() {
        activePartnerEntries().forEach(function (entry, index) {
            var label = entry.querySelector("[data-partner-number]");
            if (label) label.textContent = (index + 1).toLocaleString("fa-IR");
        });
    }

    function updatePartnerMode(entry) {
        var selected = entry.querySelector("input[data-partner-mode]:checked");
        if (!selected) return;
        entry.querySelectorAll('[data-partner-panel="new"]').forEach(function (panel) {
            setPanelEnabled(panel, selected.value === "new");
        });
        entry.querySelectorAll('[data-partner-panel="existing"]').forEach(function (panel) {
            setPanelEnabled(panel, selected.value === "existing");
        });
    }

    function disablePartnerEntry(entry) {
        entry.querySelectorAll("input, select, textarea, button").forEach(function (field) {
            if (field.matches("[data-partner-delete]")) return;
            field.disabled = true;
            if (field._choices) field._choices.disable();
        });
    }

    function initPartnerEntry(entry) {
        if (entry.dataset.bound === "true") return;
        entry.dataset.bound = "true";

        var phoneList = entry.querySelector("[data-formset]");
        if (phoneList) initializeFormset(phoneList.dataset.formset);
        initBoolToggles(entry);
        initChoices(entry);

        entry.querySelectorAll("input[data-partner-mode]").forEach(function (radio) {
            radio.addEventListener("change", function () { updatePartnerMode(entry); });
        });

        var removeButton = entry.querySelector("[data-remove-partner]");
        if (removeButton) {
            removeButton.addEventListener("click", function () {
                var deleteField = entry.querySelector("[data-partner-delete]");
                if (deleteField) deleteField.value = "1";
                disablePartnerEntry(entry);
                entry.classList.add("d-none");
                renumberPartners();
            });
        }

        if (entry.dataset.partnerDeleted === "true") {
            disablePartnerEntry(entry);
        } else {
            updatePartnerMode(entry);
        }
    }

    if (partnerList) {
        partnerEntries().forEach(initPartnerEntry);
        renumberPartners();

        var addPartnerButton = document.querySelector("[data-add-partner]");
        var partnerTotal = document.getElementById("id_partners-TOTAL_FORMS");
        var partnerTemplate = document.getElementById("partner-empty-entry");
        if (addPartnerButton && partnerTotal && partnerTemplate) {
            addPartnerButton.addEventListener("click", function () {
                var index = parseInt(partnerTotal.value, 10);
                var wrapper = document.createElement("div");
                wrapper.innerHTML = partnerTemplate.innerHTML.replace(/__partner__/g, index).trim();
                var entry = wrapper.firstElementChild;
                partnerList.appendChild(entry);
                partnerTotal.value = index + 1;
                initPartnerEntry(entry);
                renumberPartners();
                var firstInput = entry.querySelector('[data-partner-panel="new"] input:not([type=hidden])');
                if (firstInput) firstInput.focus();
            });
        }
    }

    initChoices(document);
    updateMemberMode();

    // --- POA chain auto-fill (create page only; the markup carries
    // data-poa-chain so this is a silent no-op on the edit page, which keeps
    // the plain, manually-numbered POA formset). See phase_2_5.md point 1-2:
    // the first POA's principal is always the union, the last POA's attorney
    // is always this membership's full list of people, and every field in
    // between is chained: attorney[i] mirrors principal[i+1] as it is typed.
    var POA_UNION_NAME = "\u0634\u0631\u06a9\u062a \u062a\u0639\u0627\u0648\u0646\u06cc \u0645\u0633\u06a9\u0646 \u06a9\u0627\u0631\u06af\u0631\u0627\u0646 \u0628\u0631\u0642 \u0645\u0646\u0637\u0642\u0647\u200c\u0627\u06cc \u062a\u0647\u0631\u0627\u0646";

    function poaChainContainer() {
        return document.querySelector('[data-poa-chain]');
    }

    function joinPersianList(items) {
        var cleaned = items.filter(function (item) { return item && item.trim(); }).map(function (item) { return item.trim(); });
        if (cleaned.length === 0) return "";
        if (cleaned.length === 1) return cleaned[0];
        return cleaned.slice(0, -1).join("\u060c ") + " \u0648 " + cleaned[cleaned.length - 1];
    }

    function partnerDisplayName(entry) {
        var selected = entry.querySelector("input[data-partner-mode]:checked");
        if (selected && selected.value === "existing") {
            var select = entry.querySelector('select[name$="-link-existing_member"]');
            if (select && select.selectedIndex >= 0 && select.value) return select.options[select.selectedIndex].text;
            return "";
        }
        var first = entry.querySelector('input[name$="-member-first_name"]');
        var last = entry.querySelector('input[name$="-member-last_name"]');
        return [(first ? first.value : ""), (last ? last.value : "")].join(" ").trim();
    }

    function claimMemberNames() {
        if (partnerList) {
            return joinPersianList(activePartnerEntries().map(partnerDisplayName));
        }
        var names = [];
        var existingRadio = document.querySelector('input[name="member-link-member_mode"][value="existing"]');
        if (existingRadio && existingRadio.checked) {
            var select = document.getElementById("id_member-link-existing_member");
            if (select && select.selectedIndex >= 0 && select.value) {
                names.push(select.options[select.selectedIndex].text);
            }
        } else {
            var first = document.getElementById("id_member-first_name");
            var last = document.getElementById("id_member-last_name");
            if (first || last) {
                names.push([(first ? first.value : ""), (last ? last.value : "")].join(" "));
            }
        }
        document.querySelectorAll('[data-formset="memberships"] [data-form-row]').forEach(function (row) {
            if (row.classList.contains("d-none")) return;
            var select = row.querySelector('select[name$="-member"]');
            if (select && select.selectedIndex >= 0 && select.value) {
                names.push(select.options[select.selectedIndex].text);
            }
        });
        return joinPersianList(names);
    }

    function suggestPayerNames() {
        var first = activePartnerEntries()[0];
        var name = first ? partnerDisplayName(first) : "";
        document.querySelectorAll("[data-payer-name]").forEach(function (input) {
            if (input.dataset.payerSuggested === "true") input.value = name;
        });
    }
    document.addEventListener("input", function (event) {
        if (event.target.matches("[data-payer-name]")) event.target.dataset.payerSuggested = "false";
        else if (event.target.closest("[data-partner-entry]")) suggestPayerNames();
    });
    document.addEventListener("change", function (event) {
        if (event.target.closest("[data-partner-entry]")) suggestPayerNames();
    });
    if (partnerList) new MutationObserver(suggestPayerNames).observe(partnerList, { childList: true });
    var paymentRows = document.querySelector('[data-formset="payments"]');
    if (paymentRows) new MutationObserver(suggestPayerNames).observe(paymentRows, { childList: true });
    suggestPayerNames();

    function lockField(input, locked, value) {
        if (!input) return;
        input.readOnly = locked;
        input.classList.toggle("bg-light-subtle", locked);
        var help = input.parentElement ? input.parentElement.querySelector("[data-poa-lock-icon]") : null;
        if (help) help.classList.toggle("d-none", !locked);
        if (locked && typeof value === "string") input.value = value;
    }

    var poaInitialPassDone = false;

    // Numbers the rows, keeps the first موکل fixed to the union and, for a row
    // added later, suggests the previous وکالتنامه's وکیل as its موکل. The
    // suggestion is an ordinary editable value; nothing else is computed.
    function recomputePoaChain() {
        var container = poaChainContainer();
        if (!container) return;
        var rows = Array.from(container.querySelectorAll("[data-form-row]")).filter(function (row) {
            return !row.classList.contains("d-none");
        });

        rows.forEach(function (row, index) {
            var sequenceInput = row.querySelector('input[name$="-sequence"]');
            if (sequenceInput) sequenceInput.value = index + 1;

            var principalInput = row.querySelector('input[name$="-principal_name"]');
            lockField(principalInput, index === 0, index === 0 ? POA_UNION_NAME : null);

            if (row.dataset.poaSeeded === "true") return;
            row.dataset.poaSeeded = "true";
            if (!poaInitialPassDone || index === 0 || !principalInput || principalInput.value) return;
            var previousAttorney = rows[index - 1].querySelector('input[name$="-attorney_name"]');
            if (previousAttorney && previousAttorney.value) principalInput.value = previousAttorney.value;
        });
    }

    if (poaChainContainer()) {
        recomputePoaChain();
        poaInitialPassDone = true;

        new MutationObserver(function () { recomputePoaChain(); }).observe(poaChainContainer(), {
            childList: true,
            subtree: true,
            attributes: true,
            attributeFilter: ["class"],
        });
    }

    document.querySelectorAll(".authoring-form").forEach(function (form) {
        // A new payment row nobody filled in (the default blank one) is not sent.
        form.addEventListener("formdata", function (event) {
            form.querySelectorAll('[data-formset="payments"] [data-form-row]').forEach(function (row) {
                var idField = row.querySelector('input[name$="-id"]');
                if (idField && idField.value) return;
                var fields = Array.from(row.querySelectorAll("input, select, textarea")).filter(function (field) {
                    return field.type !== "hidden" && field.type !== "checkbox" && !field.matches('[data-payer-name]') && !field.name.endsWith("-status");
                });
                var filled = fields.some(function (field) {
                    return field.type === "file" ? field.files.length > 0 : String(field.value).trim() !== "";
                });
                var payer = row.querySelector("[data-payer-name]");
                var status = row.querySelector('select[name$="-status"]');
                if (payer && payer.dataset.payerSuggested !== "true" && payer.value.trim()) filled = true;
                if (status && status.value && status.value !== "pending") filled = true;
                if (filled) return;
                row.querySelectorAll("input, select, textarea").forEach(function (field) {
                    if (field.name && !/-id$/.test(field.name)) event.formData.delete(field.name);
                });
            });
        });
        form.addEventListener("submit", function (event) {
            var invalid = Array.from(form.querySelectorAll("input, select, textarea")).find(function (field) {
                return !field.disabled && field.type !== "hidden" && !field.checkValidity();
            });
            markInvalidPanes(form);
            if (!invalid) return;
            event.preventDefault();
            var pane = invalid.closest(".tab-pane");
            if (pane) {
                var trigger = document.querySelector('[data-bs-target="#' + pane.id + '"]');
                if (trigger) bootstrap.Tab.getOrCreateInstance(trigger).show();
            }
            invalid.reportValidity();
            invalid.focus({ preventScroll: true });
            invalid.scrollIntoView({ behavior: "smooth", block: "center" });
        });
    });
    // Keep alarm presentation unchanged; open the earliest server-invalid stage.
    var firstErrorPane = Array.from(document.querySelectorAll(".authoring-stage-box .tab-pane")).find(function (pane) {
        return pane.querySelector(SERVER_ERROR_SELECTOR);
    });
    if (firstErrorPane) {
        var errorTrigger = stageTrigger(firstErrorPane);
        if (errorTrigger) showTab(errorTrigger.id);
    }
})();
