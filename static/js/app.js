/* ==========================================================================
   Bosco Lviv Parking — Theme Switcher (Auto / Light / Dark), Toasts & PWA
   ========================================================================== */

(function () {
  const THEME_KEY = 'bosco-theme';
  const CURRENT_CACHE = 'bosco-parking-pwa-v3';
  const LABELS = {
    auto: 'Авто',
    light: 'Світла',
    dark: 'Темна',
  };

  // Immediately clear any legacy Service Worker caches from earlier builds
  if ('caches' in window) {
    caches.keys().then((keys) => {
      keys.forEach((key) => {
        if (key !== CURRENT_CACHE) {
          caches.delete(key);
        }
      });
    }).catch(() => {});
  }

  function isDarkResolved(pref) {
    if (pref === 'dark') return true;
    if (pref === 'light') return false;
    return window.matchMedia && window.matchMedia('(prefers-color-scheme: dark)').matches;
  }

  function applyTheme(pref) {
    const dark = isDarkResolved(pref);
    document.documentElement.setAttribute('data-theme-pref', pref);
    document.documentElement.setAttribute('data-theme', dark ? 'dark' : 'light');

    const meta = document.querySelector('meta[name="theme-color"]');
    if (meta) {
      meta.setAttribute('content', dark ? '#080C14' : '#F8FAFC');
    }

    const label = document.getElementById('theme-label');
    if (label) {
      label.textContent = LABELS[pref] || 'Авто';
    }
  }

  function cycleTheme() {
    const order = ['auto', 'light', 'dark'];
    const cur = localStorage.getItem(THEME_KEY) || 'auto';
    const next = order[(order.indexOf(cur) + 1) % order.length];
    localStorage.setItem(THEME_KEY, next);
    applyTheme(next);
    showToast(`Тема: ${LABELS[next]}`);
  }

  function showToast(message, type = 'dark') {
    const container = document.getElementById('toast-container');
    if (!container || !message) return;

    const toast = document.createElement('div');
    let extra = '';
    if (type === 'success') extra = 'toast-success';
    else if (type === 'blue' || type === 'info') extra = 'toast-blue';
    else if (type === 'error') extra = 'toast-error';

    toast.className = `toast-pill ${extra}`.trim();
    toast.innerHTML = `
      <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5">
        <path d="M20 6L9 17l-5-5" stroke-linecap="round" stroke-linejoin="round"/>
      </svg>
      <span></span>
    `;
    toast.querySelector('span').textContent = message;
    container.appendChild(toast);

    requestAnimationFrame(() => toast.classList.add('show'));

    setTimeout(() => {
      toast.classList.remove('show');
      setTimeout(() => toast.remove(), 250);
    }, 2700);
  }

  window.showToast = showToast;
  window.BoscoTheme = { apply: applyTheme, cycle: cycleTheme };

  // PWA beforeinstallprompt
  let deferredPrompt = null;

  window.addEventListener('beforeinstallprompt', (e) => {
    e.preventDefault();
    deferredPrompt = e;
    document.querySelectorAll('[data-pwa-install]').forEach((el) => {
      el.hidden = false;
    });
  });

  window.addEventListener('appinstalled', () => {
    deferredPrompt = null;
    document.querySelectorAll('[data-pwa-install]').forEach((el) => {
      el.hidden = true;
    });
    showToast('PWA додано на головний екран!', 'success');
  });

  window.installPwa = async function () {
    if (deferredPrompt) {
      deferredPrompt.prompt();
      await deferredPrompt.userChoice;
      deferredPrompt = null;
      return;
    }
    const modal = document.getElementById('pwa-install-modal');
    if (modal) modal.hidden = false;
  };

  if ('serviceWorker' in navigator) {
    window.addEventListener('load', () => {
      navigator.serviceWorker
        .register('/sw.js', { scope: '/', updateViaCache: 'none' })
        .then((reg) => reg.update())
        .catch(() => {});
    });
  }

  if (window.matchMedia) {
    window.matchMedia('(prefers-color-scheme: dark)').addEventListener('change', () => {
      const pref = localStorage.getItem(THEME_KEY) || 'auto';
      if (pref === 'auto') applyTheme('auto');
    });
  }

  document.addEventListener('DOMContentLoaded', () => {
    applyTheme(localStorage.getItem(THEME_KEY) || 'auto');

    const btn = document.getElementById('theme-btn');
    if (btn) btn.addEventListener('click', cycleTheme);

    document.querySelectorAll('[data-django-msg]').forEach((el) => {
      const text = el.getAttribute('data-django-msg');
      const tags = el.getAttribute('data-django-tags') || '';
      let type = 'dark';
      if (tags.includes('success')) type = 'success';
      else if (tags.includes('error')) type = 'error';
      else if (tags.includes('info')) type = 'blue';
      showToast(text, type);
    });
  });
})();
