/* ==========================================================================
   Bosco Lviv Parking — Theme Switcher (Auto / Light / Dark), Toasts & PWA
   ========================================================================== */

(function () {
  const THEME_KEY = 'bosco-theme';
  const CURRENT_CACHE = 'bosco-parking-pwa-v3';
  const LABELS = {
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

  function getSavedTheme() {
    return localStorage.getItem(THEME_KEY) === 'dark' ? 'dark' : 'light';
  }

  const THEME_ICONS = {
    // Show moon icon when light (click to enable dark), sun icon when dark (click to enable light)
    light: '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.1" stroke-linecap="round" stroke-linejoin="round"><path d="M12 3a6 6 0 0 0 9 9 9 9 0 1 1-9-9Z"/></svg>',
    dark: '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.1" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="4"/><path d="M12 2v2"/><path d="M12 20v2"/><path d="m4.93 4.93 1.41 1.41"/><path d="m17.66 17.66 1.41 1.41"/><path d="M2 12h2"/><path d="M20 12h2"/><path d="m6.34 17.66-1.41 1.41"/><path d="m19.07 4.93-1.41 1.41"/></svg>',
  };

  function applyTheme(pref) {
    const mode = pref === 'dark' ? 'dark' : 'light';
    document.documentElement.setAttribute('data-theme', mode);

    const meta = document.querySelector('meta[name="theme-color"]');
    if (meta) {
      meta.setAttribute('content', mode === 'dark' ? '#080C14' : '#F8FAFC');
    }

    const btn = document.getElementById('theme-btn');
    if (btn) {
      btn.setAttribute('title', mode === 'dark' ? 'Увімкнути світлу тему' : 'Увімкнути темну тему');
    }
    const iconWrap = document.getElementById('theme-icon-wrap');
    if (iconWrap) {
      iconWrap.innerHTML = THEME_ICONS[mode];
    }
  }

  function toggleTheme() {
    const next = getSavedTheme() === 'dark' ? 'light' : 'dark';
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
  window.BoscoTheme = { apply: applyTheme, toggle: toggleTheme };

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

  document.addEventListener('DOMContentLoaded', () => {
    applyTheme(getSavedTheme());

    const btn = document.getElementById('theme-btn');
    if (btn) btn.addEventListener('click', toggleTheme);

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
