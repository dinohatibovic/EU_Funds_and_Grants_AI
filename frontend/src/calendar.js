/* Shared calendar helpers for FinAssistBH call cards. */
(function (global) {
    const DISCLAIMER =
        'FinAssistBH nije povezan s Evropskom unijom ni s organima vlasti. ' +
        'Iznos, rok i uslovi vrijede samo uz službeni izvor.';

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

    function yyyymmdd(date) {
        const year = date.getUTCFullYear();
        const month = String(date.getUTCMonth() + 1).padStart(2, '0');
        const day = String(date.getUTCDate()).padStart(2, '0');
        return `${year}${month}${day}`;
    }

    function addUtcDays(date, days) {
        return new Date(date.getTime() + days * 86400000);
    }

    function daysUntil(deadline, todayIso) {
        const end = parseIsoDate(deadline);
        const start = parseIsoDate(todayIso || new Date().toISOString().slice(0, 10));
        if (!end || !start) {
            return null;
        }
        return Math.round((end.getTime() - start.getTime()) / 86400000);
    }

    function canAddToCalendar(grant) {
        return Boolean(
            grant &&
            (grant.id || grant.grant_id) &&
            parseIsoDate(grant.deadline) &&
            isSafeHttpUrl(grant.url)
        );
    }

    function eventTitle(grant) {
        const title = String((grant && grant.title) || 'Poziv').trim() || 'Poziv';
        const daysLeft = daysUntil(grant && grant.deadline);
        if (daysLeft === null) {
            return 'Rok: ' + title;
        }
        if (daysLeft === 0) {
            return 'Rok: ' + title + ' — ističe danas';
        }
        if (daysLeft === 1) {
            return 'Rok: ' + title + ' — još 1 dan';
        }
        if (daysLeft > 1 && daysLeft <= 30) {
            return 'Rok: ' + title + ' — još ' + daysLeft + ' dana';
        }
        return 'Rok: ' + title;
    }

    function eventDetails(grant) {
        const lines = [
            String((grant && grant.title) || 'Poziv'),
            'Rok: ' + String((grant && grant.deadline) || 'nije potvrđen'),
        ];
        if (isSafeHttpUrl(grant && grant.url)) {
            lines.push('Službeni izvor: ' + grant.url);
        }
        lines.push(DISCLAIMER);
        return lines.join('\n');
    }

    function icsUrl(apiBase, grant) {
        const id = String((grant && (grant.id || grant.grant_id)) || '');
        return String(apiBase || '').replace(/\/$/, '') + '/calendar/calls/' + encodeURIComponent(id) + '.ics';
    }

    function googleUrl(grant) {
        const deadline = parseIsoDate(grant && grant.deadline);
        if (!deadline || !canAddToCalendar(grant)) {
            return '';
        }
        const params = new URLSearchParams({
            action: 'TEMPLATE',
            text: eventTitle(grant),
            dates: yyyymmdd(deadline) + '/' + yyyymmdd(addUtcDays(deadline, 1)),
            details: eventDetails(grant),
            location: grant.url,
        });
        return 'https://calendar.google.com/calendar/render?' + params.toString();
    }

    function outlookUrl(grant) {
        const deadline = parseIsoDate(grant && grant.deadline);
        if (!deadline || !canAddToCalendar(grant)) {
            return '';
        }
        const end = addUtcDays(deadline, 1);
        const params = new URLSearchParams({
            path: '/calendar/action/compose',
            rru: 'addevent',
            subject: eventTitle(grant),
            startdt: deadline.toISOString().slice(0, 10),
            enddt: end.toISOString().slice(0, 10),
            allday: 'true',
            body: eventDetails(grant),
            location: grant.url,
        });
        return 'https://outlook.live.com/calendar/0/deeplink/compose?' + params.toString();
    }

    function closeMenus(except) {
        document.querySelectorAll('.calendar-menu.open').forEach((menu) => {
            if (menu !== except) {
                menu.classList.remove('open');
            }
        });
    }

    function buildCalendarControl(grant, apiBase) {
        const wrap = document.createElement('div');
        wrap.className = 'calendar-wrap';
        if (!canAddToCalendar(grant)) {
            return wrap;
        }

        const button = document.createElement('button');
        button.type = 'button';
        button.className = 'calendar-btn';
        button.textContent = 'Dodaj u kalendar';
        button.setAttribute('aria-haspopup', 'true');
        button.setAttribute('aria-expanded', 'false');

        const menu = document.createElement('div');
        menu.className = 'calendar-menu';

        const download = document.createElement('a');
        download.href = icsUrl(apiBase, grant);
        download.textContent = 'Preuzmi .ics';
        download.setAttribute('download', '');

        const google = document.createElement('a');
        google.href = googleUrl(grant);
        google.target = '_blank';
        google.rel = 'noopener noreferrer';
        google.textContent = 'Google kalendar';

        const outlook = document.createElement('a');
        outlook.href = outlookUrl(grant);
        outlook.target = '_blank';
        outlook.rel = 'noopener noreferrer';
        outlook.textContent = 'Outlook';

        menu.append(download, google, outlook);
        button.addEventListener('click', (event) => {
            event.preventDefault();
            event.stopPropagation();
            const open = !menu.classList.contains('open');
            closeMenus(menu);
            menu.classList.toggle('open', open);
            button.setAttribute('aria-expanded', String(open));
        });
        wrap.append(button, menu);
        return wrap;
    }

    document.addEventListener('click', () => closeMenus());

    global.FinAssistCalendar = {
        canAddToCalendar,
        icsUrl,
        googleUrl,
        outlookUrl,
        eventTitle,
        eventDetails,
        buildCalendarControl,
    };
})(window);
