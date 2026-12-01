// Ticker list editor for the Stocks block: add (with a live check), reorder, remove.
import { h, nextId } from './ui.js';
import { api } from './api.js';

export const MAX_TICKERS = 12;
const SYMBOL_RE = /^\^?[A-Z0-9][A-Z0-9.\-=]{0,15}$/;
const SUGGESTIONS = [
  ['^GSPTSE', 'TSX'], ['^GSPC', 'S&P 500'], ['^DJI', 'Dow'], ['^IXIC', 'Nasdaq'],
  ['USDCAD=X', 'USD/CAD'], ['BTC-USD', 'Bitcoin'], ['GC=F', 'Gold'], ['CL=F', 'Oil'],
];

export function followedSymbols(options = {}) {
  const values = Array.isArray(options.symbols) && options.symbols.length ? options.symbols : ['^GSPTSE'];
  return [...new Set(values.map((v) => String(v).trim().toUpperCase()))];
}

const normalize = (value) => String(value || '').trim().toUpperCase().replace(/\s+/g, '');

/**
 * @param {{value: string[], onChange: (symbols: string[]) => void}} cfg
 */
export function tickerPicker({ value, onChange }) {
  let symbols = [...value];
  const details = new Map();
  const listId = nextId('tickers');
  const inputId = nextId('ticker');
  const helpId = nextId('ticker-help');
  const list = h('ul', { class: 'ticker-list', id: listId, 'aria-label': 'Tickers' });
  const input = h('input', { id: inputId, type: 'text', class: 'input input-mono', maxlength: 17,
    placeholder: 'AAPL, SHOP.TO, BTC-USD', autocomplete: 'off', spellcheck: 'false',
    autocapitalize: 'characters', enterkeyhint: 'done', 'aria-describedby': helpId });
  const add = h('button', { type: 'button', class: 'btn btn-small btn-secondary btn-auto' }, 'Add');
  const result = h('p', { class: 'card-note', role: 'status', 'aria-live': 'polite' });
  const suggestions = h('div', { class: 'chips ticker-suggestions', role: 'group', 'aria-label': 'Popular tickers' });

  const commit = () => { onChange([...symbols]); draw(); };
  const move = (index, delta) => {
    const target = index + delta;
    if (target < 0 || target >= symbols.length) return;
    [symbols[index], symbols[target]] = [symbols[target], symbols[index]];
    commit();
  };
  const draw = () => {
    list.replaceChildren(...symbols.map((symbol, index) => {
      const info = details.get(symbol);
      const up = h('button', { type: 'button', class: 'ticker-btn', 'aria-label': `Move ${symbol} up`,
        disabled: index === 0 }, '↑');
      const remove = h('button', { type: 'button', class: 'ticker-btn', 'aria-label': `Remove ${symbol}`,
        disabled: symbols.length === 1 }, '×');
      up.addEventListener('click', () => move(index, -1));
      remove.addEventListener('click', () => {
        symbols = symbols.filter((s) => s !== symbol);
        result.textContent = `Removed ${symbol}.`;
        commit();
      });
      return h('li', { class: 'ticker-row' },
        h('span', { class: 'row-text' }, h('span', { class: 'row-title ticker-symbol' }, symbol),
          h('span', { class: 'row-detail' }, info ? `${info.name} · ${info.price} ${info.currency} · ${info.change}` : 'Saved ticker')),
        up, remove);
    }));
    const full = symbols.length >= MAX_TICKERS;
    add.disabled = full;
    input.disabled = full;
    suggestions.replaceChildren(...SUGGESTIONS.filter(([symbol]) => !symbols.includes(symbol)).map(([symbol, label]) => {
      const chip = h('button', { type: 'button', class: 'chip', disabled: full }, label);
      chip.addEventListener('click', () => addSymbol(symbol));
      return chip;
    }));
  };

  async function addSymbol(raw) {
    const symbol = normalize(raw);
    if (!SYMBOL_RE.test(symbol)) {
      result.textContent = 'Enter a Yahoo Finance ticker, such as AAPL, SHOP.TO, ^GSPTSE or BTC-USD.';
      return;
    }
    if (symbols.includes(symbol)) {
      result.textContent = `${symbol} is already in the list.`;
      return;
    }
    if (symbols.length >= MAX_TICKERS) {
      result.textContent = `Choose up to ${MAX_TICKERS} tickers.`;
      return;
    }
    add.disabled = true;
    result.textContent = `Looking up ${symbol}…`;
    try {
      const checked = await api.checkStock(symbol);
      if (!list.isConnected) return;
      if (checked.state === 'not_found') {
        result.textContent = `Yahoo Finance has no quote for ${symbol}. Canadian stocks need .TO (TSX) or .V (TSXV), for example SHOP.TO.`;
        return;
      }
      if (checked.state === 'found') {
        details.set(symbol, checked);
        result.textContent = `Added ${checked.name}. Save to show it on the display.`;
      } else {
        result.textContent = `Added ${symbol}, but the quote service could not be reached to check it. The display will show NOT FOUND if the ticker is wrong.`;
      }
      symbols = [...symbols, symbol];
      input.value = '';
      commit();
    } catch (error) {
      result.textContent = error.message;
    } finally {
      add.disabled = symbols.length >= MAX_TICKERS;
    }
  }

  input.addEventListener('input', () => {
    const pos = input.selectionStart;
    input.value = input.value.toUpperCase();
    try { input.setSelectionRange(pos, pos); } catch { /* ignore */ }
  });
  input.addEventListener('keydown', (event) => {
    if (event.key === 'Enter') { event.preventDefault(); addSymbol(input.value); }
  });
  add.addEventListener('click', () => addSymbol(input.value));
  draw();
  // Fill in names and prices for saved tickers without blocking the editor.
  for (const symbol of symbols) {
    api.checkStock(symbol).then((checked) => {
      if (checked.state === 'found' && list.isConnected) { details.set(symbol, checked); draw(); }
    }).catch(() => {});
  }
  return h('div', { class: 'field' },
    h('div', { class: 'field-label' }, 'Tickers'), list,
    h('label', { class: 'field-label', for: inputId }, 'Add a ticker'),
    h('div', { class: 'ticker-add' }, input, add),
    h('p', { class: 'card-note', id: helpId },
      'Use Yahoo Finance symbols: AAPL, SHOP.TO for the TSX, ^GSPTSE for the TSX index, BTC-USD, USDCAD=X. Up to 12; they rotate in this order. Quotes may be delayed up to 15 minutes.'),
    suggestions, result);
}
