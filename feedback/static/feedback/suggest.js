/* Prefill the resource's link text with "Visit <title>" until the person edits it. */
(function () {
    "use strict";
    var title = document.getElementById("id_title");
    var linkText = document.getElementById("id_link_text");
    if (!title || !linkText) { return; }
    var auto = !linkText.value || linkText.value === "Visit " + title.value;
    linkText.addEventListener("input", function () { auto = false; });
    title.addEventListener("input", function () {
        if (auto) { linkText.value = title.value ? ("Visit " + title.value).slice(0, 100) : ""; }
    });
}());
