(function () {
    "use strict";

    function showTab(tabId) {
        var trigger = document.getElementById(tabId);
        if (!trigger) return;
        bootstrap.Tab.getOrCreateInstance(trigger).show();
        trigger.scrollIntoView({ behavior: "smooth", block: "nearest", inline: "center" });
    }

    function validatePane(button) {
        var pane = button.closest(".tab-pane");
        if (!pane) return true;
        var fields = Array.from(pane.querySelectorAll("input, select, textarea")).filter(function (field) {
            return !field.disabled && field.type !== "hidden";
        });
        var invalid = fields.find(function (field) { return !field.checkValidity(); });
        pane.classList.add("was-validated");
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
    initializeFormset("payments");

    if (window.Choices) {
        document.querySelectorAll("select[data-choice]").forEach(function (select) {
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
        updateMemberMode();
    }

    document.querySelectorAll(".authoring-form").forEach(function (form) {
        form.addEventListener("submit", function (event) {
            var invalid = Array.from(form.querySelectorAll("input, select, textarea")).find(function (field) {
                return !field.disabled && field.type !== "hidden" && !field.checkValidity();
            });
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
})();
