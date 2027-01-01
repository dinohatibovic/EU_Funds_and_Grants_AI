/* PWA registration and Web Push opt-in for FinAssistBH. */
(function (global) {
    const TOKEN_KEY = 'finassist_token';

    function apiBase() {
        const local = ['localhost', '127.0.0.1'].includes(window.location.hostname);
        return local ? 'http://127.0.0.1:8000' : 'https://eu-funds-and-grants-ai.onrender.com';
    }

    function authHeaders() {
        const token = localStorage.getItem(TOKEN_KEY);
        const headers = { 'Content-Type': 'application/json' };
        if (token) {
            headers.Authorization = 'Bearer ' + token;
        }
        return headers;
    }

    function isIos() {
        return /iphone|ipad|ipod/i.test(navigator.userAgent || '');
    }

    function isStandalone() {
        return window.matchMedia('(display-mode: standalone)').matches || window.navigator.standalone === true;
    }

    function urlBase64ToUint8Array(base64String) {
        const padding = '='.repeat((4 - (base64String.length % 4)) % 4);
        const base64 = (base64String + padding).replace(/-/g, '+').replace(/_/g, '/');
        const raw = atob(base64);
        const output = new Uint8Array(raw.length);
        for (let i = 0; i < raw.length; i += 1) {
            output[i] = raw.charCodeAt(i);
        }
        return output;
    }

    async function registerServiceWorker() {
        if (!('serviceWorker' in navigator)) {
            return null;
        }
        try {
            return await navigator.serviceWorker.register('./sw.js');
        } catch (_error) {
            return null;
        }
    }

    async function fetchVapidKey() {
        const response = await fetch(apiBase() + '/push/vapid-public-key');
        if (!response.ok) {
            return null;
        }
        const data = await response.json();
        return data && data.enabled ? data.publicKey : null;
    }

    async function enablePush() {
        if (!localStorage.getItem(TOKEN_KEY)) {
            throw new Error('Za obavijesti na uređaju potrebna je prijava.');
        }
        if (!('Notification' in window) || !('serviceWorker' in navigator) || !('PushManager' in window)) {
            throw new Error('Ovaj preglednik ne podržava obavijesti na uređaju.');
        }
        if (isIos() && !isStandalone()) {
            throw new Error('Na iPhoneu prvo dodajte FinAssistBH na početni ekran (iOS 16.4+), zatim uključite obavijesti.');
        }
        const permission = await Notification.requestPermission();
        if (permission !== 'granted') {
            throw new Error('Obavijesti nisu dozvoljene na ovom uređaju.');
        }
        const publicKey = await fetchVapidKey();
        if (!publicKey) {
            throw new Error('Obavijesti na uređaju trenutno nisu uključene na serveru.');
        }
        const registration = await registerServiceWorker();
        if (!registration) {
            throw new Error('Servisni radnik nije registrovan.');
        }
        const subscription = await registration.pushManager.subscribe({
            userVisibleOnly: true,
            applicationServerKey: urlBase64ToUint8Array(publicKey),
        });
        const body = subscription.toJSON();
        const response = await fetch(apiBase() + '/me/push/subscribe', {
            method: 'POST',
            headers: authHeaders(),
            body: JSON.stringify({
                endpoint: body.endpoint,
                keys: body.keys,
            }),
        });
        if (!response.ok) {
            throw new Error('Pretplata na obavijesti nije sačuvana.');
        }
        return true;
    }

    async function disablePush() {
        const registration = await navigator.serviceWorker.getRegistration();
        const subscription = registration ? await registration.pushManager.getSubscription() : null;
        if (subscription) {
            await subscription.unsubscribe();
        }
        if (localStorage.getItem(TOKEN_KEY)) {
            await fetch(apiBase() + '/me/push/unsubscribe', {
                method: 'POST',
                headers: authHeaders(),
                body: JSON.stringify({ endpoint: subscription ? subscription.endpoint : null }),
            });
        }
        return true;
    }

    function bindPushButton(button, statusNode) {
        if (!button) {
            return;
        }
        const setStatus = (text) => {
            if (statusNode) {
                statusNode.hidden = !text;
                statusNode.textContent = text || '';
            }
        };
        button.addEventListener('click', async () => {
            button.disabled = true;
            try {
                await enablePush();
                setStatus('Obavijesti su uključene na ovom uređaju.');
            } catch (error) {
                setStatus(error.message || 'Obavijesti nisu uključene.');
            } finally {
                button.disabled = false;
            }
        });
    }

    registerServiceWorker();

    global.FinAssistPush = {
        enablePush,
        disablePush,
        bindPushButton,
        isIos,
        isStandalone,
        registerServiceWorker,
    };
})(window);
