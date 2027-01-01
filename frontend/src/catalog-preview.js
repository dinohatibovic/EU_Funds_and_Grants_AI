/* Live catalog preview for FinAssistBH public pages. No invented counts. */
(function (root) {
    const PREVIEW_LIMIT = 3;

    function escapeHtml(text) {
        return String(text)
            .replace(/&/g, '&amp;')
            .replace(/</g, '&lt;')
            .replace(/>/g, '&gt;')
            .replace(/"/g, '&quot;')
            .replace(/'/g, '&#39;');
    }

    function isSafeHttpUrl(value) {
        if (typeof value !== 'string' || !value.trim()) {
            return false;
        }
        try {
            const url = new URL(value);
            return url.protocol === 'http:' || url.protocol === 'https:';
        } catch (_error) {
            return false;
        }
    }

    function parseIsoDate(value) {
        const text = String(value || '').trim();
        if (!/^\d{4}-\d{2}-\d{2}/.test(text)) {
            return null;
        }
        const date = new Date(text.slice(0, 10) + 'T00:00:00Z');
        return Number.isNaN(date.getTime()) ? null : date;
    }

    function todayIsoDate(now) {
        const date = now instanceof Date ? now : new Date();
        return date.toISOString().slice(0, 10);
    }

    function daysUntilDeadline(deadline, todayIso) {
        const end = parseIsoDate(deadline);
        const start = parseIsoDate(todayIso);
        if (!end || !start) {
            return null;
        }
        return Math.round((end.getTime() - start.getTime()) / 86400000);
    }

    function institutionLabel(grant) {
        const category = String((grant && grant.category) || '').trim();
        const lowered = category.toLowerCase();
        const generic = ['draft', 'pending', 'open', 'otvoren', 'n/a', 'none'];
        if (category && generic.indexOf(lowered) === -1) {
            return category;
        }
        if (isSafeHttpUrl(grant && grant.url)) {
            try {
                return new URL(grant.url).hostname.replace(/^www\./, '');
            } catch (_error) {
                return '';
            }
        }
        return '';
    }

    function deadlineLabel(grant, todayIso) {
        const deadline = String((grant && grant.deadline) || '').trim();
        const days = daysUntilDeadline(deadline, todayIso);
        if (!deadline) {
            return 'Rok nije potvrđen';
        }
        if (days === null) {
            return 'Rok: ' + deadline;
        }
        if (days < 0) {
            return 'Rok: ' + deadline;
        }
        if (days === 0) {
            return 'Rok: ' + deadline + ' · ističe danas';
        }
        if (days === 1) {
            return 'Rok: ' + deadline + ' · još 1 dan';
        }
        return 'Rok: ' + deadline + ' · još ' + days + ' dana';
    }

    function countLabel(total) {
        const count = Number(total);
        if (!Number.isFinite(count) || count < 0) {
            return '';
        }
        if (count === 1) {
            return '1 potvrđen otvoreni poziv';
        }
        return count + ' potvrđenih otvorenih poziva';
    }

    function previewCalls(grants, todayIso, limit) {
        const list = Array.isArray(grants) ? grants.slice() : [];
        list.sort((left, right) => {
            const leftDays = daysUntilDeadline(left && left.deadline, todayIso);
            const rightDays = daysUntilDeadline(right && right.deadline, todayIso);
            if (leftDays === null && rightDays === null) {
                return 0;
            }
            if (leftDays === null) {
                return 1;
            }
            if (rightDays === null) {
                return -1;
            }
            return leftDays - rightDays;
        });
        return list.slice(0, limit || PREVIEW_LIMIT);
    }

    function apiBase() {
        const local = ['localhost', '127.0.0.1'].includes(root.location && root.location.hostname);
        return local ? 'http://127.0.0.1:8000' : 'https://eu-funds-and-grants-ai.onrender.com';
    }

    function requestTimeout() {
        const local = ['localhost', '127.0.0.1'].includes(root.location && root.location.hostname);
        return local ? 15000 : 90000;
    }

    async function fetchOpenCatalog() {
        const controller = new AbortController();
        const timer = setTimeout(() => controller.abort(), requestTimeout());
        try {
            const response = await fetch(
                apiBase() + '/grants?page=1&page_size=50',
                { signal: controller.signal }
            );
            if (!response.ok) {
                throw new Error('catalog_unavailable');
            }
            const data = await response.json();
            const grants = Array.isArray(data.grants) ? data.grants : [];
            const total = Number(data.total);
            return {
                grants: grants,
                total: Number.isFinite(total) ? total : grants.length,
            };
        } finally {
            clearTimeout(timer);
        }
    }

    function setStatus(node, text) {
        if (node) {
            node.textContent = text;
        }
    }

    function renderPreviewList(listNode, grants, todayIso) {
        if (!listNode) {
            return;
        }
        listNode.replaceChildren();
        previewCalls(grants, todayIso, PREVIEW_LIMIT).forEach((grant) => {
            const item = root.document.createElement('article');
            item.className = 'catalog-preview-card';
            const title = root.document.createElement('h3');
            title.textContent = String((grant && grant.title) || 'Poziv');
            const meta = root.document.createElement('p');
            const institution = institutionLabel(grant);
            meta.textContent = [institution, deadlineLabel(grant, todayIso)].filter(Boolean).join(' · ');
            item.appendChild(title);
            item.appendChild(meta);
            if (isSafeHttpUrl(grant && grant.url)) {
                const link = root.document.createElement('a');
                link.href = grant.url;
                link.target = '_blank';
                link.rel = 'noopener noreferrer';
                link.textContent = 'Službeni izvor';
                item.appendChild(link);
            }
            listNode.appendChild(item);
        });
    }

    async function mountCatalogPreview(options) {
        const statusNode = root.document.getElementById(options.statusId);
        const listNode = options.listId ? root.document.getElementById(options.listId) : null;
        const countNode = options.countId ? root.document.getElementById(options.countId) : null;
        setStatus(statusNode, 'Učitavam potvrđene otvorene pozive...');
        if (countNode) {
            countNode.textContent = '';
        }
        if (listNode) {
            listNode.replaceChildren();
        }
        try {
            const catalog = await fetchOpenCatalog();
            const label = countLabel(catalog.total);
            setStatus(statusNode, label || 'Lista poziva je učitana.');
            if (countNode) {
                countNode.textContent = label;
            }
            renderPreviewList(listNode, catalog.grants, todayIsoDate());
            if (catalog.total === 0) {
                setStatus(
                    statusNode,
                    'Trenutno nema potvrđenih otvorenih poziva. Iznosi, rokovi i uslovi se ne prikazuju bez službenog izvora.'
                );
            }
        } catch (_error) {
            setStatus(
                statusNode,
                'Lista poziva trenutno nije dostupna. Server se možda budi — pokušajte ponovo za minutu ili otvorite katalog poziva.'
            );
            if (countNode) {
                countNode.textContent = '';
            }
        }
    }

    root.FinAssistCatalogPreview = {
        escapeHtml: escapeHtml,
        isSafeHttpUrl: isSafeHttpUrl,
        daysUntilDeadline: daysUntilDeadline,
        institutionLabel: institutionLabel,
        deadlineLabel: deadlineLabel,
        countLabel: countLabel,
        previewCalls: previewCalls,
        mountCatalogPreview: mountCatalogPreview,
    };
})(window);
