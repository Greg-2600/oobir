(function () {
    'use strict';

    var NAV_LINKS = [
        { href: 'search.html', label: 'Search' },
        { href: 'index.html', label: 'Stock Screen' },
        { href: 'screener.html', label: 'Fundamentals' },
        { href: 'markets.html', label: 'Markets' },
        { href: 'sectors.html', label: 'Sectors' },
        { href: 'stocks.html', label: 'AI Picks' },
        { href: 'predictions.html', label: 'AI Predictions' },
        { href: 'money-flow.html', label: 'Money Flow' },
        { href: 'dividends.html', label: 'Dividends' },
        { href: 'crypto.html', label: 'Crypto' },
        { href: 'metals.html', label: 'Metals' },
        { href: 'commodities.html', label: 'Commodities' },
        { href: 'portfolio.html', label: 'Portfolio' },
        { href: 'watchlist.html', label: 'Watchlist' },
        { href: 'options.html', label: 'Options' },
        { href: 'backtest.html', label: 'Backtest' },
        { href: 'correlations.html', label: 'Correlations' },
        { href: 'compare-sectors.html', label: 'Compare' },
        { href: 'news-timeline.html', label: 'News' },
        { href: 'calendar.html', label: 'Calendar' },
        { href: 'optimizer.html', label: 'Optimizer' },
        { href: 'correlation-matrix.html', label: 'Corr Matrix' },
        { href: 'volatility.html', label: 'Volatility' },
        { href: 'dashboard.html', label: 'Briefing' }
    ];

    var ALIASES = {
        'economic-calendar.html': 'calendar.html',
        'sector-rotation.html': 'compare-sectors.html'
    };

    var STACKED_PARENTS = [
        '.app-header',
        '.bt-topbar',
        '.cm-topbar',
        '.opt-topbar',
        '.ec-topbar',
        '.sr-topbar'
    ].join(', ');

    var mobileQuery = window.matchMedia('(max-width: 768px)');

    function currentFile() {
        var path = window.location.pathname || '';
        var name = path.substring(path.lastIndexOf('/') + 1);
        return name || 'index.html';
    }

    function activeHref() {
        var file = currentFile();
        return ALIASES[file] || file;
    }

    function buildLinks(nav) {
        var active = activeHref();
        var fragment = document.createDocumentFragment();

        NAV_LINKS.forEach(function (item) {
            var link = document.createElement('a');
            link.href = item.href;
            link.textContent = item.label;
            if (item.href === active) {
                link.classList.add('active');
                link.setAttribute('aria-current', 'page');
            }
            fragment.appendChild(link);
        });

        nav.textContent = '';
        nav.appendChild(fragment);
    }

    function setExpanded(shell, toggle, nav, expanded) {
        shell.classList.toggle('is-open', expanded);
        toggle.setAttribute('aria-expanded', expanded ? 'true' : 'false');
        nav.setAttribute('aria-hidden', expanded ? 'false' : 'true');
        if (expanded) {
            var first = nav.querySelector('a');
            if (first) {
                first.focus();
            }
        }
    }

    function mountNav(nav, index) {
        if (!nav || nav.getAttribute('data-nav-ready') === 'true') {
            return;
        }

        if (!nav.id) {
            nav.id = 'app-nav-' + (index + 1);
        }

        buildLinks(nav);
        nav.setAttribute('data-nav-ready', 'true');

        var shell = document.createElement('div');
        shell.className = 'app-nav-shell';
        nav.parentNode.insertBefore(shell, nav);
        shell.appendChild(nav);

        var toggle = document.createElement('button');
        toggle.type = 'button';
        toggle.className = 'app-nav-toggle';
        toggle.setAttribute('aria-expanded', 'false');
        toggle.setAttribute('aria-controls', nav.id);
        toggle.setAttribute('aria-label', 'Toggle navigation menu');

        var icon = document.createElement('span');
        icon.className = 'app-nav-toggle-icon';
        icon.setAttribute('aria-hidden', 'true');
        icon.textContent = '\u2630';

        var label = document.createElement('span');
        label.className = 'app-nav-toggle-label';
        label.textContent = 'Menu';

        toggle.appendChild(icon);
        toggle.appendChild(label);
        shell.insertBefore(toggle, nav);

        toggle.addEventListener('click', function () {
            var expanded = toggle.getAttribute('aria-expanded') !== 'true';
            setExpanded(shell, toggle, nav, expanded);
        });

        shell.addEventListener('keydown', function (event) {
            if (event.key === 'Escape' && shell.classList.contains('is-open')) {
                setExpanded(shell, toggle, nav, false);
                toggle.focus();
            }
        });

        if (mobileQuery.addEventListener) {
            mobileQuery.addEventListener('change', function (event) {
                if (!event.matches) {
                    setExpanded(shell, toggle, nav, false);
                    // The wide layout shows the link list. Closing the narrow
                    // menu must not leave those links hidden from assistive tech.
                    nav.setAttribute('aria-hidden', 'false');
                } else {
                    nav.setAttribute(
                        'aria-hidden',
                        shell.classList.contains('is-open') ? 'false' : 'true'
                    );
                }
            });
        }

        var parent = nav.closest(STACKED_PARENTS);
        if (parent && parent.parentNode) {
            parent.parentNode.insertBefore(shell, parent.nextSibling);
        }

        nav.setAttribute(
            'aria-hidden',
            !mobileQuery.matches || shell.classList.contains('is-open')
                ? 'false'
                : 'true'
        );
    }

    var COMMIT_TOKEN = /^[A-Za-z0-9._-]{1,64}$/;
    var VERSION_TOKEN = /^[A-Za-z0-9._+-]{1,32}$/;

    function versionRequestUrl() {
        var loc = window.location || {};
        // A file page has no web proxy. Leave the placeholder in place.
        if (loc.protocol === 'file:') {
            return '';
        }
        var origin = typeof loc.origin === 'string' ? loc.origin.replace(/\/+$/, '') : '';
        return origin + '/api/version';
    }

    function renderVersion(text, payload) {
        if (!payload || typeof payload.version !== 'string') {
            return;
        }
        if (!VERSION_TOKEN.test(payload.version)) {
            return;
        }
        var commit = 'unknown';
        if (typeof payload.commit === 'string' && COMMIT_TOKEN.test(payload.commit)) {
            commit = payload.commit;
        }
        text.textContent = 'OOBIR ' + payload.version + ' (' + commit + ')';
    }

    function loadVersion(text) {
        // The page origin is the web proxy. It already forwards GET /api/
        // and injects the API key. Keep this request on that origin.
        if (typeof window.fetch !== 'function') {
            return;
        }
        var url = versionRequestUrl();
        if (!url) {
            return;
        }
        window.fetch(url, {
            headers: { Accept: 'application/json' },
            cache: 'no-store'
        }).then(function (response) {
            if (!response || !response.ok) {
                return null;
            }
            return response.json();
        }).then(function (payload) {
            renderVersion(text, payload);
        }).catch(function () {
            text.textContent = 'OOBIR';
        });
    }

    function mountVersionFooter() {
        var body = document.body;
        if (!body || body.getAttribute('data-app-version-ready') === 'true') {
            return;
        }
        body.setAttribute('data-app-version-ready', 'true');

        var footer = document.createElement('footer');
        footer.className = 'app-version';
        footer.setAttribute('data-app-version', '');

        var text = document.createElement('p');
        text.className = 'app-version-text';
        text.textContent = 'OOBIR';
        footer.appendChild(text);
        body.appendChild(footer);
        loadVersion(text);
    }

    function init() {
        var navs = document.querySelectorAll('[data-nav]');
        Array.prototype.forEach.call(navs, mountNav);
        mountVersionFooter();
    }

    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', init);
    } else {
        init();
    }
})();
