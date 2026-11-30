(function () {
    "use strict";
    function ascii(value) {
        return String(value).replace(/[۰-۹]/g, function (digit) { return String(digit.charCodeAt(0) - 1776); })
            .replace(/[٠-٩]/g, function (digit) { return String(digit.charCodeAt(0) - 1632); });
    }
    function money(value) {
        var raw = ascii(value).replace(/[,٬]/g, "");
        if (!/^-?\d*$/.test(raw)) return value;
        return raw.replace(/\B(?=(\d{3})+(?!\d))/g, ",");
    }
    function formatInput(input) {
        var before = input.value;
        var cursor = input.selectionStart;
        var digitsBefore = cursor == null ? null : ascii(before.slice(0, cursor)).replace(/[,٬]/g, "").length;
        input.value = money(before);
        if (digitsBefore != null && document.activeElement === input) {
            var position = 0, count = 0;
            while (position < input.value.length && count < digitsBefore) {
                if (input.value[position] !== ",") count += 1;
                position += 1;
            }
            input.setSelectionRange(position, position);
        }
    }
    document.addEventListener("input", function (event) {
        if (event.target.matches("[data-money-input]")) formatInput(event.target);
    });
    function initialize(root) {
        if (root.matches && root.matches("[data-money-input]")) formatInput(root);
        if (root.querySelectorAll) root.querySelectorAll("[data-money-input]").forEach(formatInput);
    }
    initialize(document);
    new MutationObserver(function (mutations) {
        mutations.forEach(function (mutation) { mutation.addedNodes.forEach(initialize); });
    }).observe(document.body, { childList: true, subtree: true });
    // Public pure helpers also permit exact, large-number tests without floating point.
    window.TaavoniNumbers = { ascii: ascii, money: money };
})();
