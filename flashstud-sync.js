// Items to fill: 0
(() => {
  'use strict';

  const keyedFields = ['ratings', 'customColors', 'labels', 'notes', 'bookmarks',
    'categoryColors', 'practiceProgress', 'listeningProgress', 'goals'];
  const assetPreferences = ['bodyFont', 'headingFont', 'cardFont', 'musicTrack'];
  const byId = items => Object.fromEntries(items.filter(item => item?.id).map(item => [item.id, item]));
  const present = entries => Object.fromEntries(Object.entries(entries || {}).filter(([, value]) => value !== null));
  const same = (left, right) => left === right || JSON.stringify(left) === JSON.stringify(right);
  const newestFirst = field => (a, b) => String(b[field] || '').localeCompare(String(a[field] || ''));
  const keyOf = (group, key) => JSON.stringify([group, key]);

  function project(state, defaults, previous = {}) {
    const records = {};
    for (const field of keyedFields) records[field] = state[field] || {};
    records.goals = Object.fromEntries(Object.entries(state.goals).filter(([key, value]) => value !== defaults.goals[key]));
    records.decks = {};
    records.cards = {};
    for (const {cards, ...deck} of state.decks) {
      records.decks[deck.id] = deck;
      cards.forEach((card, position) => {
        records.cards[keyOf(deck.id, card.id)] = {deckId: deck.id, position, card};
      });
    }
    records.histories = byId(state.histories);
    records.quizzes = byId([...state.pausedQuizzes, state.activeQuiz]);
    records.focusSessions = byId(state.focusSessions);
    records.settings = {activeQuizId: state.activeQuiz?.id, focusActive: state.focusActive || undefined};
    records.preferences = Object.fromEntries(Object.entries(state.preferences).filter(([key, value]) =>
      key in defaults.preferences && value !== defaults.preferences[key]));
    for (const key of assetPreferences) {
      if ([...state.customFonts, ...state.musicLibrary].some(asset => asset.id === state.preferences[key])) {
        records.preferences[key] = previous.preferences?.[key];
      }
    }
    const {completed, ...watch} = state.ctaiWatch || {};
    records.watch = {position: watch.chapter ? watch : undefined};
    records.watchCompleted = completed || {};
    return records;
  }

  function restore(records, current, defaults, studying) {
    const next = {...current};
    for (const field of keyedFields) next[field] = present(records[field]);
    next.goals = {...defaults.goals, ...next.goals};
    next.decks = Object.values(present(records.decks)).map(deck => ({...deck, cards: []}));
    const decks = new Map(next.decks.map(deck => [deck.id, deck]));
    Object.values(present(records.cards)).sort((a, b) => a.position - b.position).forEach(({deckId, card}) => {
      decks.get(deckId)?.cards.push(card);
    });
    next.histories = Object.values(present(records.histories)).sort(newestFirst('completedAt'));
    const quizzes = present(records.quizzes);
    for (const history of next.histories) delete quizzes[history.id];
    const currentId = current.activeQuiz?.id;
    // Keep an open quiz on this screen when another device opens a different quiz.
    const activeId = studying && quizzes[currentId] ? currentId : records.settings?.activeQuizId;
    next.activeQuiz = quizzes[activeId] || null;
    next.pausedQuizzes = Object.values(quizzes).filter(quiz => quiz !== next.activeQuiz).sort(newestFirst('updatedAt'));
    next.resumeStudyOnLoad = Boolean(current.resumeStudyOnLoad && currentId && next.activeQuiz?.id === currentId);
    next.focusSessions = Object.values(present(records.focusSessions)).sort(newestFirst('endedAt'));
    next.focusActive = records.settings?.focusActive || null;
    next.preferences = {...defaults.preferences, ...present(records.preferences)};
    for (const key of assetPreferences) {
      if ([...current.customFonts, ...current.musicLibrary].some(asset => asset.id === current.preferences[key])) {
        next.preferences[key] = current.preferences[key];
      }
    }
    next.ctaiWatch = {...records.watch?.position, completed: present(records.watchCompleted)};
    return next;
  }

  function newJournal() {
    const id = Array.from(crypto.getRandomValues(new Uint32Array(4)), word => word.toString(16).padStart(8, '0')).join('');
    return {client: id, sequence: 0, seeded: false, pending: {}};
  }

  window.createFlashStudSync = function ({storageKey, defaults, getState, isStudying, receive, status}) {
    if (!/^https?:$/.test(location.protocol)) return null;
    const journalKey = `${storageKey}-sync`;
    let journal = readJournal() || newJournal();
    let baseline = JSON.parse(JSON.stringify(project(getState(), defaults)));
    let revision = null, available = !!readJournal(), disabled = false, running = false, timer;

    function readJournal() {
      try { return JSON.parse(localStorage.getItem(journalKey)); }
      catch (_) { return null; }
    }

    function writeJournal() {
      try { localStorage.setItem(journalKey, JSON.stringify(journal)); }
      catch (error) {
        status('Device sync pending · browser storage full');
        console.warn('Could not cache pending sync changes', error);
      }
    }

    function capture() {
      if (!available || disabled) return;
      const stored = readJournal();
      if (stored?.client === journal.client && stored.sequence >= journal.sequence) journal = stored;
      const next = project(getState(), defaults, baseline);
      const previous = journal.seeded ? baseline : {};
      let changed = !journal.seeded;
      for (const [group, entries] of Object.entries(next)) {
        for (const key of new Set([...Object.keys(previous[group] || {}), ...Object.keys(entries)])) {
          const value = Object.hasOwn(entries, key) ? entries[key] : undefined;
          const before = previous[group] && Object.hasOwn(previous[group], key) ? previous[group][key] : undefined;
          if (same(value, before)) continue;
          const snapshot = value === undefined ? null : JSON.parse(JSON.stringify(value));
          journal.pending[keyOf(group, key)] = [++journal.sequence, group, key, snapshot, !journal.seeded];
          changed = true;
        }
      }
      // Detach the baseline from mutable objects in the app.
      if (changed) {
        baseline = JSON.parse(JSON.stringify(next));
        journal.seeded = true;
        writeJournal();
        status('Syncing…');
        clearTimeout(timer);
        timer = setTimeout(exchange, 100);
      }
    }

    function resetBaseline() {
      baseline = JSON.parse(JSON.stringify(project(getState(), defaults, baseline)));
    }

    async function exchange() {
      if (running || disabled) return;
      running = true;
      let succeeded = false;
      try {
        capture();
        const changes = Object.values(journal.pending).sort((a, b) => a[0] - b[0]);
        const response = changes.length
          ? await fetch('/api/sync', {
              method: 'POST', headers: {'Content-Type': 'application/json'},
              body: JSON.stringify({client: journal.client, changes}),
              signal: AbortSignal.timeout?.(12000),
            })
          : await fetch(`/api/sync${revision === null ? '' : `?since=${revision}`}`, {cache: 'no-store', signal: AbortSignal.timeout?.(12000)});
        if (response.headers.get('X-FlashStud-Sync') === 'off') {
          status(changes.length ? 'Device sync unavailable · changes kept here' : 'Saved on this device');
          disabled = !changes.length;
          return;
        }
        if (!response.ok) throw new Error(`Sync returned ${response.status}`);
        succeeded = true;
        const payload = response.status === 204 ? null : await response.json();
        available = true;
        capture();
        if (payload) {
          for (const [sequence, group, key] of changes) {
            const id = keyOf(group, key);
            if (journal.pending[id]?.[0] === sequence) delete journal.pending[id];
          }
          revision = payload.revision;
          writeJournal();
          for (const [, group, key, value, seed] of Object.values(journal.pending)) {
            const entries = payload.records[group] ||= {};
            if (!seed || !Object.hasOwn(entries, key)) {
              Object.defineProperty(entries, key, {value, enumerable: true, configurable: true, writable: true});
            }
          }
          const current = getState();
          const next = restore(payload.records, current, defaults, isStudying());
          if (!same(project(next, defaults, baseline), project(current, defaults, baseline))) receive(next);
          resetBaseline();
        }
        status(Object.keys(journal.pending).length ? 'Syncing…' : 'Synced across devices');
      } catch (error) {
        status(available ? 'Device sync unavailable · changes kept here' : 'Saved on this device');
        if (navigator.onLine && available) console.warn('FlashStud sync will retry', error);
      } finally {
        running = false;
        if (succeeded && Object.keys(journal.pending).length) {
          clearTimeout(timer);
          timer = setTimeout(exchange, 100);
        }
      }
    }

    return {
      capture, resetBaseline,
      isAvailable: () => available && !disabled,
      start() {
        const initial = exchange();
        setInterval(() => { if (!document.hidden) exchange(); }, 3500);
        addEventListener('online', exchange);
        document.addEventListener('visibilitychange', () => { if (!document.hidden) exchange(); });
        return initial;
      },
    };
  };
})();
