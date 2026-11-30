/*
 * AMRx Hub cookie consent.
 *
 * The amrx_consent cookie holds {v: policy version, analytics: bool, id: UUID,
 * ts: ISO time}. The dialog opens when the cookie is missing or its version is
 * out of date. Closing it without choosing counts as "reject" for this visit
 * only, so it opens again next visit. Carrying on browsing is never consent.
 * Umami is injected only when the cookie says analytics: true.
 */
(function () {
    'use strict';

    var COOKIE = 'amrx_consent';
    var MAX_AGE = 60 * 60 * 24 * 182; // 6 months
    var DISMISSED = 'amrx_consent_dismissed';

    var root = document.getElementById('amrx-consent');
    if (!root) { return; }

    var box = root.querySelector('[role="dialog"]');
    var version = root.getAttribute('data-version');
    var mode = root.getAttribute('data-mode');
    var endpoint = root.getAttribute('data-endpoint');
    var csrfInput = root.querySelector('input[name="csrfmiddlewaretoken"]');
    var options = root.querySelector('[data-consent-options]');
    var actions = root.querySelector('[data-consent-actions]');
    var analyticsToggle = root.querySelector('[data-consent-analytics]');
    var customiseButton = root.querySelector('[data-consent-customise]');
    var returnFocus = null;

    function readConsent() {
        var match = document.cookie.match(/(?:^|;\s*)amrx_consent=([^;]*)/);
        if (!match) { return null; }
        try {
            var value = JSON.parse(decodeURIComponent(match[1]));
            return value && typeof value === 'object' ? value : null;
        } catch (e) {
            return null;
        }
    }

    function newId() {
        if (window.crypto && crypto.randomUUID) { return crypto.randomUUID(); }
        var bytes = new Uint8Array(16);
        crypto.getRandomValues(bytes);
        bytes[6] = (bytes[6] & 0x0f) | 0x40;
        bytes[8] = (bytes[8] & 0x3f) | 0x80;
        var hex = Array.prototype.map.call(bytes, function (b) { return ('0' + b.toString(16)).slice(-2); }).join('');
        return hex.slice(0, 8) + '-' + hex.slice(8, 12) + '-' + hex.slice(12, 16) + '-' + hex.slice(16, 20) + '-' + hex.slice(20);
    }

    function writeConsent(analytics, id) {
        var value = { v: version, analytics: analytics, id: id, ts: new Date().toISOString() };
        var cookie = COOKIE + '=' + encodeURIComponent(JSON.stringify(value)) +
            '; Max-Age=' + MAX_AGE + '; Path=/; SameSite=Lax';
        if (location.protocol === 'https:') { cookie += '; Secure'; }
        document.cookie = cookie;
        return value;
    }

    function record(action, analytics, id) {
        if (!endpoint || !window.fetch) { return Promise.resolve(); }
        return fetch(endpoint, {
            method: 'POST',
            credentials: 'same-origin',
            headers: {
                'Content-Type': 'application/json',
                'X-CSRFToken': csrfInput ? csrfInput.value : ''
            },
            body: JSON.stringify({ consent_id: id, analytics: analytics, action: action })
        }).catch(function () { /* the choice is still saved in the cookie */ });
    }

    // The only analytics scripts this page may ever load. The page's
    // data-analytics-src attribute can only select one of these; it can't add
    // a new address. If you ever self-host Umami, add its script URL here.
    var ALLOWED_ANALYTICS_SCRIPTS = ['https://cloud.umami.is/script.js'];
    // Umami website IDs are UUIDs
    var WEBSITE_ID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

    function loadAnalytics() {
        var index = ALLOWED_ANALYTICS_SCRIPTS.indexOf(root.getAttribute('data-analytics-src'));
        var siteId = root.getAttribute('data-analytics-id') || '';
        if (index === -1 || !WEBSITE_ID.test(siteId) || document.querySelector('script[data-website-id]')) { return; }
        var script = document.createElement('script');
        script.defer = true;
        script.src = ALLOWED_ANALYTICS_SCRIPTS[index];
        script.setAttribute('data-website-id', siteId);
        document.head.appendChild(script);
    }

    function dismissedThisVisit() {
        try { return sessionStorage.getItem(DISMISSED) === version; } catch (e) { return false; }
    }

    function rememberDismissal() {
        try { sessionStorage.setItem(DISMISSED, version); } catch (e) { /* storage blocked */ }
    }

    function focusable() {
        return Array.prototype.filter.call(
            box.querySelectorAll('button, [href], input:not([disabled])'),
            function (el) { return el.offsetParent !== null; }
        );
    }

    function showOptions(show) {
        if (!options) { return; }
        options.hidden = !show;
        if (customiseButton) { customiseButton.setAttribute('aria-expanded', show ? 'true' : 'false'); }
    }

    function open(withOptions) {
        var current = readConsent();
        if (analyticsToggle) { analyticsToggle.checked = !!(current && current.v === version && current.analytics); }
        showOptions(!!withOptions);
        returnFocus = document.activeElement;
        root.hidden = false;
        document.addEventListener('keydown', onKeydown, true);
        var items = focusable();
        if (items.length) { items[withOptions && analyticsToggle ? items.indexOf(analyticsToggle) : 0].focus(); }
    }

    function close() {
        root.hidden = true;
        document.removeEventListener('keydown', onKeydown, true);
        if (returnFocus && returnFocus.focus) { returnFocus.focus(); }
    }

    function onKeydown(event) {
        if (event.key === 'Escape') {
            event.preventDefault();
            dismiss();
            return;
        }
        if (event.key !== 'Tab') { return; }
        var items = focusable();
        if (!items.length) { return; }
        var first = items[0];
        var last = items[items.length - 1];
        if (event.shiftKey && (document.activeElement === first || !box.contains(document.activeElement))) {
            event.preventDefault();
            last.focus();
        } else if (!event.shiftKey && (document.activeElement === last || !box.contains(document.activeElement))) {
            event.preventDefault();
            first.focus();
        }
    }

    // Closing without a choice: no analytics for this visit, ask again next visit
    function dismiss() {
        var current = readConsent();
        if (!current || current.v !== version) { rememberDismissal(); }
        close();
    }

    function choose(action, analytics) {
        var previous = readConsent();
        var hadAnalytics = !!(previous && previous.v === version && previous.analytics);
        var id = previous && previous.id ? previous.id : newId();
        if (hadAnalytics && !analytics) { action = 'withdraw'; }
        writeConsent(analytics, id);
        var saved = record(action, analytics, id);
        close();
        if (hadAnalytics && !analytics) {
            // Umami is already running on this page: reload so it stops
            saved.then(function () { location.reload(); });
        } else if (analytics) {
            loadAnalytics();
        }
    }

    function on(selector, handler) {
        var el = root.querySelector(selector);
        if (el) { el.addEventListener('click', handler); }
    }

    on('[data-consent-accept]', function () { choose('accept_all', true); });
    on('[data-consent-reject]', function () { choose('reject', false); });
    on('[data-consent-customise]', function () {
        showOptions(options.hidden);
        if (!options.hidden && analyticsToggle) { analyticsToggle.focus(); }
    });
    on('[data-consent-save]', function () { choose('customise', !!(analyticsToggle && analyticsToggle.checked)); });
    on('[data-consent-acknowledge]', function () { choose('acknowledge', false); });
    on('[data-consent-close]', dismiss);
    root.querySelector('.amrx-consent__backdrop').addEventListener('click', function () {
        // The backdrop does not close the dialog; focus goes back into it
        var items = focusable();
        if (items.length) { items[0].focus(); }
    });

    // "Cookie settings" links reopen the dialog
    document.addEventListener('click', function (event) {
        var link = event.target.closest ? event.target.closest('[data-cookie-settings]') : null;
        if (!link) { return; }
        event.preventDefault();
        open(mode === 'choice');
    });

    var consent = readConsent();
    var current = consent && consent.v === version;
    if (current && consent.analytics && mode === 'choice') {
        loadAnalytics();
    } else if (!current && !dismissedThisVisit()) {
        open(false);
    }
})();
