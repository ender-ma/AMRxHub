/*
 * Flag modal. Links with class js-flag-open open #flag-dialog; the form posts
 * to the link's href with fetch and shows the reply without reloading. If the
 * dialog is missing (guests) or unsupported, the link just opens the page.
 */
(function () {
    "use strict";

    var dialog = document.getElementById("flag-dialog");
    if (!dialog || typeof dialog.showModal !== "function") { return; }

    var form = dialog.querySelector("[data-flag-form]");
    var formPanel = dialog.querySelector('[data-flag-panel="form"]');
    var donePanel = dialog.querySelector('[data-flag-panel="done"]');
    var doneTitle = dialog.querySelector("[data-flag-done-title]");
    var doneMessage = dialog.querySelector("[data-flag-done-message]");
    var errorBox = dialog.querySelector("[data-flag-error]");
    var submitButton = dialog.querySelector("[data-flag-submit]");
    var nameSlot = dialog.querySelector("[data-flag-name]");
    var ALREADY = "You've already flagged this listing. Thank you.";
    var opener = null;

    function setHidden(element, hidden) { if (element) { element.hidden = hidden; } }

    function clearErrors() {
        setHidden(errorBox, true);
        errorBox.textContent = "";
        dialog.querySelectorAll("[data-flag-field-error]").forEach(function (el) {
            el.textContent = "";
            el.hidden = true;
        });
    }

    function showDone(message) {
        doneMessage.textContent = message;
        setHidden(formPanel, true);
        setHidden(donePanel, false);
        doneTitle.focus();
    }

    function open(link) {
        opener = link;
        form.reset();
        form.action = link.getAttribute("href");
        nameSlot.textContent = link.getAttribute("data-listing-name") || "this listing";
        clearErrors();
        submitButton.disabled = false;
        setHidden(formPanel, false);
        setHidden(donePanel, true);
        dialog.showModal();
        if (link.getAttribute("data-flagged") === "true") { showDone(ALREADY); }
    }

    document.addEventListener("click", function (event) {
        var link = event.target.closest && event.target.closest(".js-flag-open");
        if (!link || event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey) { return; }
        event.preventDefault();
        event.stopPropagation();
        open(link);
    });

    dialog.addEventListener("click", function (event) {
        if (event.target.closest("[data-flag-close]")) { dialog.close(); return; }
        if (event.target !== dialog) { return; }
        // A click on the dialog element itself outside its box is a click on the backdrop
        var box = dialog.getBoundingClientRect();
        var inside = event.clientX >= box.left && event.clientX <= box.right &&
            event.clientY >= box.top && event.clientY <= box.bottom;
        if (!inside) { dialog.close(); }
    });

    // Esc closes a native <dialog> by itself; either way, focus goes back to the button
    dialog.addEventListener("close", function () {
        if (opener) { opener.focus(); }
    });

    form.addEventListener("submit", function (event) {
        event.preventDefault();
        clearErrors();
        submitButton.disabled = true;
        fetch(form.action, {
            method: "POST",
            body: new FormData(form),
            credentials: "same-origin",
            headers: { "Accept": "application/json" }
        }).then(function (response) {
            var type = response.headers.get("Content-Type") || "";
            if (type.indexOf("application/json") === -1) {
                window.location.href = form.action;  // e.g. signed out meanwhile
                return null;
            }
            return response.json().then(function (data) { return { status: response.status, data: data }; });
        }).then(function (reply) {
            if (!reply) { return; }
            if (reply.data.success || reply.status === 409) {
                if (opener) { opener.setAttribute("data-flagged", "true"); }
                showDone(reply.data.message);
                return;
            }
            var errors = reply.data.errors || {};
            Object.keys(errors).forEach(function (name) {
                var slot = dialog.querySelector('[data-flag-field-error="' + name + '"]');
                if (slot) { slot.textContent = errors[name].join(" "); slot.hidden = false; }
            });
            errorBox.textContent = reply.data.message || "Something went wrong. Please try again.";
            errorBox.hidden = false;
            submitButton.disabled = false;
        }).catch(function () {
            errorBox.textContent = "We couldn't send your flag. Please check your connection and try again.";
            errorBox.hidden = false;
            submitButton.disabled = false;
        });
    });
}());
