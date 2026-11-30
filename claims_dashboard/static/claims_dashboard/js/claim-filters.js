/* Filter form shared by the claims list and the dashboard: multi-select
   dropdowns (.ms-dropdown) that apply instantly, plus auto-submitting selects. */
(function () {
    "use strict";

    document.querySelectorAll("form.claims-filter-form").forEach(function (form) {
        var inputs = form.querySelector(".ms-inputs");

        form.querySelectorAll("select.auto-submit").forEach(function (el) {
            el.addEventListener("change", function () { form.submit(); });
        });

        function rebuildInputs() {
            inputs.innerHTML = "";
            form.querySelectorAll(".ms-dropdown").forEach(function (group) {
                group.querySelectorAll(".ms-option.active").forEach(function (item) {
                    var input = document.createElement("input");
                    input.type = "hidden"; input.name = group.dataset.name; input.value = item.dataset.value;
                    inputs.appendChild(input);
                });
            });
        }

        function syncAll(dropdown) {
            var all = dropdown.querySelector(".ms-all");
            if (!all) return;
            var options = dropdown.querySelectorAll(".ms-option");
            var every = options.length > 0 && dropdown.querySelectorAll(".ms-option.active").length === options.length;
            all.classList.toggle("active", every);
        }

        form.querySelectorAll(".ms-dropdown").forEach(function (dropdown) {
            syncAll(dropdown);
            dropdown.addEventListener("click", function (event) {
                var button = event.target.closest(".ms-option, .ms-all");
                if (!button) return;
                var options = dropdown.querySelectorAll(".ms-option");
                if (button.classList.contains("ms-all")) {
                    var turnOn = !button.classList.contains("active");
                    options.forEach(function (option) { option.classList.toggle("active", turnOn); });
                } else {
                    var on = !button.classList.contains("active");
                    if (on && button.dataset.group === "docs") {
                        // "no documents" excludes the other document options and vice versa
                        options.forEach(function (other) {
                            if ((button.dataset.value === "none") !== (other.dataset.value === "none")) other.classList.remove("active");
                        });
                    }
                    button.classList.toggle("active", on);
                }
                syncAll(dropdown);
                rebuildInputs();
                form.submit();
            });
        });
        rebuildInputs();
    });
})();
