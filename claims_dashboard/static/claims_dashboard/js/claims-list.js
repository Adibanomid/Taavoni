/* Keep column labels aligned during page and horizontal table scrolling. */
(function () {
    "use strict";
    var table = document.getElementById("claims-table");
    var scroller = document.getElementById("claims-table-scroll");
    var toggle = document.getElementById("show-row-numbers");
    if (!table || !scroller || !toggle) return;
    var storageKey = "claims_list_show_row_numbers";
    var floating = document.createElement("div");
    floating.className = "claims-floating-header";
    floating.hidden = true;
    floating.setAttribute("aria-hidden", "true");
    document.body.appendChild(floating);
    var copy;
    var scheduled = false;

    function rebuildHeader() {
        floating.replaceChildren();
        copy = document.createElement("table");
        copy.className = table.className;
        var head = table.tHead.cloneNode(true);
        var source = table.tHead.rows[0].cells;
        Array.from(head.rows[0].cells).forEach(function (cell, i) {
            cell.style.width = source[i].getBoundingClientRect().width + "px";
        });
        copy.appendChild(head);
        floating.appendChild(copy);
        copy.style.width = table.getBoundingClientRect().width + "px";
        updateHeader();
    }
    function updateHeader() {
        scheduled = false;
        var bounds = table.getBoundingClientRect();
        var viewport = scroller.getBoundingClientRect();
        var topbar = document.getElementById("page-topbar");
        var top = topbar ? Math.max(0, topbar.getBoundingClientRect().bottom) : 0;
        var height = table.tHead.getBoundingClientRect().height;
        floating.hidden = bounds.top >= top || bounds.bottom <= top || viewport.right <= 0 || viewport.left >= window.innerWidth;
        floating.style.top = Math.min(top, bounds.bottom - height) + "px";
        floating.style.left = viewport.left + "px";
        floating.style.width = scroller.clientWidth + "px";
        floating.style.height = height + "px";
        copy.style.left = (bounds.left - viewport.left) + "px";
    }
    function scheduleUpdate() {
        if (!scheduled) {
            scheduled = true;
            window.requestAnimationFrame(updateHeader);
        }
    }
    function applyNumbers() {
        table.querySelectorAll("[data-row-number]").forEach(function (cell) { cell.hidden = !toggle.checked; });
        var empty = table.querySelector("[data-empty-claims]");
        if (empty) empty.colSpan = toggle.checked ? 12 : 11;
        rebuildHeader();
    }
    try { toggle.checked = window.localStorage.getItem(storageKey) === "true"; } catch (error) { /* Storage can be unavailable. */ }
    toggle.addEventListener("change", function () {
        try { window.localStorage.setItem(storageKey, String(toggle.checked)); } catch (error) { /* Keep the control usable. */ }
        applyNumbers();
    });
    window.addEventListener("scroll", scheduleUpdate, { passive: true });
    scroller.addEventListener("scroll", scheduleUpdate, { passive: true });
    window.addEventListener("resize", rebuildHeader);
    window.addEventListener("pageshow", applyNumbers);
    if (window.ResizeObserver) new ResizeObserver(rebuildHeader).observe(scroller);
    if (document.fonts) document.fonts.ready.then(rebuildHeader);
    applyNumbers();
})();
