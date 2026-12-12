/* ==========================================================================
   Bosco Lviv Parking — Toggleable Dev/Defense Validation Inspector
   Loaded ONLY when settings.VALIDATION_INSPECTOR_ENABLED = True
   ========================================================================== */

(function () {
  const UA_REGIONS = window.BOSCO_UA_REGIONS || {};
  const CYR_MAP = {
    'А': 'A', 'В': 'B', 'Е': 'E', 'І': 'I', 'К': 'K', 'М': 'M',
    'Н': 'H', 'О': 'O', 'Р': 'P', 'С': 'C', 'Т': 'T', 'У': 'Y',
    'Х': 'X', 'Д': 'D'
  };
  const ALLOWED_PLATE = new Set('ABCEHIKMOPTXYZD'.split(''));
  const ALLOWED_SERIES = new Set('ABCEHIKMOPTXYZ'.split(''));

  function translitPlate(raw) {
    return (raw || '').trim().toUpperCase().split('').map((c) => CYR_MAP[c] || c).join('');
  }

  function checkPlate(raw) {
    const tr = translitPlate(raw);
    const compact = tr.replace(/[\s\-]+/g, '');
    const rules = [];

    const notEmpty = compact.length > 0;
    rules.push({
      label: 'Поле заповнене (обов’язкове)',
      passed: notEmpty,
      detail: notEmpty ? 'Значення введено' : 'Держномер є обов’язковим полем',
    });

    const illegal = [...new Set(compact.split('').filter((c) => !(/[0-9]/.test(c) || ALLOWED_PLATE.has(c))))];
    const charsOk = notEmpty && illegal.length === 0;
    rules.push({
      label: 'Допустимі символи ДСТУ 4278',
      passed: charsOk,
      detail: charsOk
        ? 'Усі символи належать абетці ДСТУ'
        : (illegal.length
            ? `Недопустимі символи: ${illegal.join(', ')} (дозволено А,В,Е,І,К,М,Н,О,Р,С,Т,Х,У/Y,Z та цифри)`
            : 'Очікується введення символів'),
    });

    const structOk = /^[A-Z]{2}\d{4}[A-Z]{2}$/.test(compact);
    let structDetail = 'Очікується формат XX 0000 XX (8 знаків)';
    if (structOk) {
      structDetail = `Структура коректна: ${compact.slice(0, 2)} · ${compact.slice(2, 6)} · ${compact.slice(6, 8)}`;
    } else if (notEmpty && compact.length !== 8) {
      structDetail = `Довжина ${compact.length} симв. замість 8 (потрібно 2 літери + 4 цифри + 2 літери)`;
    } else if (notEmpty) {
      structDetail = `Порушено порядок «2 літери + 4 цифри + 2 літери» у «${compact}»`;
    }
    rules.push({
      label: 'Структура XX 0000 XX (8 знаків)',
      passed: structOk,
      detail: structDetail,
    });

    const regCode = compact.length >= 2 ? compact.slice(0, 2) : '';
    const regName = UA_REGIONS[regCode] || '';
    const regOk = Boolean(regName) && /^[A-Z]{2}$/.test(regCode);
    rules.push({
      label: 'Код регіону України',
      passed: regOk,
      detail: regOk
        ? `${regCode} — ${regName}`
        : (regCode.length === 2
            ? `Невідомий код регіону «${regCode}» (напр. BC/HC — Львівська, AA/KA — Київ)`
            : 'Введіть перші 2 літери регіону (напр. BC)'),
    });

    const digits = compact.length >= 6 ? compact.slice(2, 6) : '';
    const is4Digits = /^\d{4}$/.test(digits);
    const digitsOk = is4Digits && digits !== '0000';
    rules.push({
      label: 'Числова серія (0001–9999)',
      passed: digitsOk,
      detail: digitsOk
        ? `Номер ${digits} у межах 0001–9999`
        : (digits === '0000'
            ? 'Комбінація «0000» заборонена стандартом ДСТУ 4278'
            : (digits ? `Позиції 3–6 («${digits}») мають містити рівно 4 цифри` : 'Очікуються 4 цифри (0001–9999)')),
    });

    const series = compact.length >= 8 ? compact.slice(6, 8) : '';
    const badSeries = series.split('').filter((c) => !ALLOWED_SERIES.has(c));
    const seriesOk = series.length === 2 && badSeries.length === 0;
    rules.push({
      label: 'Літери серії (позиції 7–8)',
      passed: seriesOk,
      detail: seriesOk
        ? `Серія «${series}» валідна${/[YZ]/.test(series) ? ' (електросерія)' : ''}`
        : (series.length === 2 && badSeries.length
            ? `Серія «${series}» містить недопустимі літери (${badSeries.join(', ')})`
            : 'Очікуються 2 літери серії (напр. AA, KT, YA)'),
    });

    const valid = rules.every((r) => r.passed);
    return {
      fieldLabel: 'Держномер авто (ДСТУ 4278)',
      valid,
      metaLine: notEmpty
        ? `Нормалізація: ${compact || '—'} · Регіон: ${regOk ? `${regCode} (${regName})` : 'не визначено'}`
        : 'Введіть номер (кирилицею або латиницею, напр. ВС 1234 АА)',
      rules,
    };
  }

  function checkFirstName(raw) {
    const val = (raw || '').trim();
    const lenOk = val.length >= 2 && val.length <= 40;
    const re = /^[A-Za-zА-Яа-яІіЇїЄєҐґ][A-Za-zА-Яа-яІіЇїЄєҐґ'’\- ]*[A-Za-zА-Яа-яІіЇїЄєҐґ]$/;
    const charsOk = lenOk && re.test(val);
    const rules = [
      {
        label: 'Довжина імені (2–40 символів)',
        passed: lenOk,
        detail: lenOk ? `Довжина ${val.length} симв.` : `Зараз ${val.length} симв. (потрібно 2–40)`,
      },
      {
        label: 'Тільки літери (без цифр і спецсимволів)',
        passed: charsOk,
        detail: charsOk ? 'Символи імені валідні' : 'Дозволені лише укр./лат. літери, апостроф або дефіс',
      },
    ];
    return { fieldLabel: 'Ім’я водія', valid: rules.every((r) => r.passed), rules };
  }

  function checkEmail(raw) {
    const val = (raw || '').trim();
    const present = val.length > 0 && val.length <= 120;
    const noSpaces = val.length > 0 && !/\s/.test(val);
    const fmt = /^[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}$/.test(val);
    const rules = [
      {
        label: 'Поле заповнене (до 120 симв.)',
        passed: present,
        detail: present ? 'Email введено' : 'Поле Email не може бути порожнім',
      },
      {
        label: 'Без пробілів',
        passed: noSpaces,
        detail: noSpaces ? 'Пробіли відсутні' : 'Email не повинен містити пробілів',
      },
      {
        label: 'Формат name@domain.tld',
        passed: fmt,
        detail: fmt ? 'Структура email коректна' : 'Очікується формат user@domain.ua',
      },
    ];
    return { fieldLabel: 'Email', valid: rules.every((r) => r.passed), rules };
  }

  function checkPassword(raw, strict) {
    const val = raw || '';
    if (!strict) {
      const ok = val.length >= 6;
      return {
        fieldLabel: 'Пароль входу',
        valid: ok,
        rules: [
          {
            label: 'Мінімальна довжина (6+ символів)',
            passed: ok,
            detail: ok ? `Введено ${val.length} симв.` : `Введено ${val.length} з 6 мін. символів`,
          },
        ],
      };
    }
    const lenOk = val.length >= 8 && val.length <= 64;
    const noSpace = val.length > 0 && !/\s/.test(val);
    const hasLet = /[A-Za-zА-Яа-яІіЇїЄєҐґ]/.test(val);
    const hasDig = /\d/.test(val);
    const rules = [
      {
        label: 'Довжина 8–64 символи',
        passed: lenOk,
        detail: lenOk ? `Довжина ${val.length} симв.` : `Зараз ${val.length} симв. (мінімум 8)`,
      },
      {
        label: 'Відсутність пробілів',
        passed: noSpace,
        detail: noSpace ? 'Пробіли відсутні' : 'Пароль не може містити пробілів',
      },
      {
        label: 'Містить хоча б одну літеру',
        passed: hasLet,
        detail: hasLet ? 'Літера присутня' : 'Додайте хоча б одну літеру',
      },
      {
        label: 'Містить хоча б одну цифру',
        passed: hasDig,
        detail: hasDig ? 'Цифра присутня' : 'Додайте хоча б одну цифру (0–9)',
      },
    ];
    return { fieldLabel: 'Пароль (реєстрація)', valid: rules.every((r) => r.passed), rules };
  }

  function luhnOk(digits) {
    if (!/^\d{16}$/.test(digits)) return false;
    let sum = 0;
    for (let i = 0; i < 16; i++) {
      let n = parseInt(digits[15 - i], 10);
      if (i % 2 === 1) {
        n *= 2;
        if (n > 9) n -= 9;
      }
      sum += n;
    }
    return sum % 10 === 0;
  }

  function checkCardNumber(raw) {
    const digits = (raw || '').replace(/\s+/g, '');
    const len16 = /^\d{16}$/.test(digits);
    const luhn = len16 && luhnOk(digits);
    const rules = [
      {
        label: '16 цифр номера картки',
        passed: len16,
        detail: len16 ? '16 цифр введено' : `Введено ${digits.length} цифр із 16`,
      },
      {
        label: 'Контрольна сума Луна (Luhn)',
        passed: luhn,
        detail: luhn ? 'Алгоритм Луна пройдено' : 'Контрольна сума номера картки невірна',
      },
    ];
    return { fieldLabel: 'Номер картки', valid: rules.every((r) => r.passed), rules };
  }

  function checkCardExpiry(raw) {
    const val = (raw || '').trim();
    const m = /^(\d{2})\/(\d{2})$/.exec(val);
    let ok = false;
    let detail = 'Формат має бути MM/YY (напр. 08/29)';
    if (m) {
      const mm = parseInt(m[1], 10);
      const yy = 2000 + parseInt(m[2], 10);
      const now = new Date();
      if (mm < 1 || mm > 12) detail = `Невірний місяць ${m[1]} (01–12)`;
      else if (yy < now.getFullYear() || (yy === now.getFullYear() && mm < now.getMonth() + 1)) {
        detail = `Картка прострочена (${val})`;
      } else {
        ok = true;
        detail = `Дійсна до ${val}`;
      }
    }
    return {
      fieldLabel: 'Термін дії (MM/YY)',
      valid: ok,
      rules: [{ label: 'Коректний місяць та актуальний рік', passed: ok, detail }],
    };
  }

  function checkCardCvv(raw) {
    const val = (raw || '').trim();
    const ok = /^\d{3}$/.test(val);
    return {
      fieldLabel: 'CVV2',
      valid: ok,
      rules: [{ label: 'Рівно 3 цифри CVV2', passed: ok, detail: ok ? '3 цифри введено' : 'Введіть 3 цифри коду CVV2' }],
    };
  }

  function checkRangeNumber(raw, label, min, max, unit) {
    const num = Number(raw);
    const ok = raw !== '' && !Number.isNaN(num) && num >= min && num <= max;
    return {
      fieldLabel: label,
      valid: ok,
      rules: [
        {
          label: `Діапазон ${min}–${max} ${unit}`,
          passed: ok,
          detail: ok ? `Значення ${num} ${unit} допустиме` : `Потрібно число від ${min} до ${max} ${unit}`,
        },
      ],
    };
  }

  function evaluateInput(input) {
    const kind = input.getAttribute('data-validate');
    const val = input.value;
    if (kind === 'plate_number') return checkPlate(val);
    if (kind === 'first_name') return checkFirstName(val);
    if (kind === 'email') return checkEmail(val);
    if (kind === 'password') return checkPassword(val, true);
    if (kind === 'login_password') return checkPassword(val, false);
    if (kind === 'card_number') return checkCardNumber(val);
    if (kind === 'card_expiry') return checkCardExpiry(val);
    if (kind === 'card_cvv') return checkCardCvv(val);
    if (kind === 'hourly_rate') return checkRangeNumber(val, 'Погодинна ставка', 1, 2000, '₴');
    if (kind === 'free_minutes') return checkRangeNumber(val, 'Пільговий час', 0, 180, 'хв');
    if (kind === 'exit_window') return checkRangeNumber(val, 'Вікно виїзду', 5, 60, 'хв');
    return null;
  }

  function escapeHtml(str) {
    const div = document.createElement('div');
    div.textContent = str;
    return div.innerHTML;
  }

  function renderPanel(panel, reports) {
    const totalFields = reports.length;
    const passedFields = reports.filter((r) => r.valid).length;
    const totalRules = reports.reduce((acc, r) => acc + r.rules.length, 0);
    const passedRules = reports.reduce((acc, r) => acc + r.rules.filter((x) => x.passed).length, 0);
    const allOk = totalFields > 0 && passedFields === totalFields;

    let html = `
      <div class="val-header">
        <div class="flex-row" style="gap:0.4rem;">
          <span class="val-tag">${allOk ? 'PASS' : 'CHECK'}</span>
          <span class="val-title">Інспектор перевірок (DEV)</span>
        </div>
        <span class="font-mono val-counter ${allOk ? 'ok' : 'warn'}">
          Поля: ${passedFields}/${totalFields} · Правила: ${passedRules}/${totalRules}
        </span>
      </div>
    `;

    reports.forEach((rep) => {
      html += `
        <div class="val-group">
          <div class="flex-between">
            <span class="val-field-name">${escapeHtml(rep.fieldLabel)}</span>
            <span class="font-mono val-status ${rep.valid ? 'ok' : 'fail'}">
              ${rep.valid ? '✓ OK' : '✕ НЕ ПРОХОДИТЬ'}
            </span>
          </div>
          ${rep.metaLine ? `<p class="font-mono val-meta">${escapeHtml(rep.metaLine)}</p>` : ''}
          <ul class="val-rules">
            ${rep.rules
              .map(
                (rule) => `
              <li class="${rule.passed ? 'rule-ok' : 'rule-fail'}">
                <span class="rule-icon font-mono">${rule.passed ? '✓' : '✕'}</span>
                <div>
                  <span class="rule-label">${escapeHtml(rule.label)}:</span>
                  <span class="rule-detail">${escapeHtml(rule.detail)}</span>
                </div>
              </li>
            `
              )
              .join('')}
          </ul>
        </div>
      `;
    });

    panel.innerHTML = html;
  }

  function bindAllInspectors() {
    const panels = document.querySelectorAll('[data-live-inspector]');
    let globalReports = [];

    panels.forEach((panel) => {
      const formId = panel.getAttribute('data-live-inspector');
      const scope = formId ? document.getElementById(formId) : panel.closest('form');
      if (!scope) return;

      const inputs = Array.from(scope.querySelectorAll('[data-validate]'));
      if (!inputs.length) return;

      const update = () => {
        const activeInputs = inputs.filter((el) => !el.closest('[hidden]'));
        const reports = activeInputs.map(evaluateInput).filter(Boolean);
        renderPanel(panel, reports);
        updateGlobalPageSummary();
      };

      inputs.forEach((input) => {
        input.addEventListener('input', update);
        input.addEventListener('change', update);
      });

      // Only overwrite server POST report once user edits, OR immediately if no server report
      if (!panel.hasAttribute('data-has-server-report')) {
        update();
      }
    });

    updateGlobalPageSummary();
  }

  function updateGlobalPageSummary() {
    const summaryBox = document.getElementById('global-page-val-summary');
    const chipCount = document.getElementById('header-val-count');
    const allInputs = Array.from(document.querySelectorAll('[data-validate]')).filter(
      (el) => !el.closest('[hidden]') && !el.closest('.modal-overlay')
    );

    if (!allInputs.length) {
      if (summaryBox) {
        summaryBox.innerHTML = '<p style="margin:0; font-size:0.75rem; color:var(--text-sub);">На цьому екрані немає полів вводу (активні серверні перевірки сесій та тарифу).</p>';
      }
      if (chipCount) chipCount.textContent = 'DEV';
      return;
    }

    const reports = allInputs.map(evaluateInput).filter(Boolean);
    const okCount = reports.filter((r) => r.valid).length;
    if (chipCount) {
      chipCount.textContent = `${okCount}/${reports.length}`;
    }

    if (summaryBox) {
      const failed = [];
      reports.forEach((r) => {
        r.rules.filter((x) => !x.passed).forEach((x) => {
          failed.push(`<strong>${escapeHtml(r.fieldLabel)}</strong> — ${escapeHtml(x.detail)}`);
        });
      });

      summaryBox.innerHTML = failed.length
        ? `<p style="margin:0 0 0.35rem; font-size:0.75rem; font-weight:700; color:var(--rose);">Зараз не проходять перевірку (${failed.length}):</p>
           <ul style="margin:0; padding-left:1.1rem; font-size:0.73rem; color:var(--text-sub); line-height:1.55;">
             ${failed.map((f) => `<li>${f}</li>`).join('')}
           </ul>`
        : `<p style="margin:0; font-size:0.75rem; font-weight:700; color:var(--emerald);">✓ Усі активні поля на цій сторінці (${reports.length}/${reports.length}) проходять перевірку.</p>`;
    }
  }

  window.BoscoValidationInspector = { refresh: bindAllInspectors, updateSummary: updateGlobalPageSummary };

  document.addEventListener('DOMContentLoaded', bindAllInspectors);
})();
