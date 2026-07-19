document.addEventListener("DOMContentLoaded", function () {
    var modal = document.getElementById("lookupDeleteModal");
    if (!modal) {
        return;
    }

    modal.addEventListener("show.bs.modal", function (event) {
        var trigger = event.relatedTarget;
        var form = modal.querySelector("[data-lookup-delete-form]");
        var name = modal.querySelector("[data-lookup-delete-name]");
        var message = modal.querySelector("[data-lookup-delete-message]");
        var warning = modal.querySelector("[data-lookup-delete-warning]");
        var confirmButton = modal.querySelector("[data-lookup-delete-confirm]");
        var blocked = trigger.dataset.deleteBlocked === "true";

        form.action = trigger.dataset.deleteUrl;
        name.textContent = trigger.dataset.deleteName;
        message.textContent = trigger.dataset.deleteMessage;
        warning.textContent = trigger.dataset.deleteWarning || "";
        warning.classList.toggle("d-none", !blocked);
        confirmButton.disabled = blocked;
    });
});
