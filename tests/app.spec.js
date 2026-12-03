// Items to fill: 0
// End-to-end tests for FlashStud, driven against the public sample decks.
const { test, expect } = require('@playwright/test');
const { execFileSync, spawn } = require('node:child_process');
const path = require('node:path');
const os = require('node:os');
const fs = require('node:fs');

const NON_ASCII_DASH = /[\u2010\u2011\u2012\u2013\u2014\u2015\u2212]/;

/** Loads the app and waits for the sample decks to arrive from the server. */
async function openApp(page) {
  const errors = [];
  page.on('pageerror', error => errors.push(error.message));
  page.on('console', message => { if (message.type() === 'error') errors.push(message.text()); });
  await page.goto('/index.html');
  await expect(page.locator('#deckGrid .deck-card').first()).toBeVisible();
  return errors;
}

/** Runs the setup screen and lands on the first card of a quiz. */
async function startQuiz(page, { count = 3, deck = null, order = null } = {}) {
  await page.locator('#heroStudyBtn').click();
  await expect(page.locator('#setupView')).toHaveClass(/active/);
  if (deck) await page.locator('#setupDeck').selectOption({ label: deck });
  if (order) await page.locator('#quizOrder').selectOption(order);
  await page.locator('#quizCount').fill(String(count));
  await page.locator('#beginQuizBtn').click();
  await expect(page.locator('#studyView')).toHaveClass(/active/);
}

async function importText(page, name, text) {
  await page.locator('#fileInput').setInputFiles({
    name, mimeType: 'text/plain', buffer: Buffer.from(text),
  });
}

test.describe('branding', () => {
  test('the app presents itself as FlashStud', async ({ page }) => {
    await openApp(page);
    await expect(page).toHaveTitle('FlashStud: Local Flashcards');
    await expect(page.locator('.brand-name')).toHaveText('FlashStud');
    await expect(page.locator('.brand-mark')).toHaveText('F');
  });

  test('the help and settings dialogs are branded', async ({ page }) => {
    await openApp(page);
    await page.locator('#helpBtn').click();
    await expect(page.locator('#helpDialogTitle')).toHaveText('How FlashStud works');
    await page.locator('#helpDialog button[data-close-dialog]').click();
    await page.locator('#settingsBtn').click();
    await expect(page.locator('#settingsDialogTitle')).toHaveText('FlashStud settings');
  });

  test('no visible text contains a non-ASCII dash', async ({ page }) => {
    await openApp(page);
    const text = await page.locator('body').innerText();
    expect(text).not.toMatch(NON_ASCII_DASH);
    await startQuiz(page);
    expect(await page.locator('body').innerText()).not.toMatch(NON_ASCII_DASH);
  });

  test('the old name is gone from the visible app', async ({ page }) => {
    await openApp(page);
    const text = await page.locator('body').innerText();
    expect(text).not.toContain('Recall');
  });
});

test.describe('deck syncing', () => {
  test('subjects and decks arrive from the server', async ({ page }) => {
    await openApp(page);
    const text = await page.locator('#deckGrid').innerText();
    expect(text).toContain('Capitals');
    expect(text).toContain('Core Ideas');
    await expect(page.locator('#deckGrid .deck-card')).toHaveCount(4);
  });

  test('the direct-file warning stays hidden when the server is serving', async ({ page }) => {
    await openApp(page);
    await expect(page.locator('#serverModeWarning')).toBeHidden();
  });

  test('the card total counts every synced card', async ({ page }) => {
    await openApp(page);
    // 10 capitals + 8 rivers + 10 core ideas + 6 distributions
    await expect(page.locator('#statCards')).toHaveText('34');
  });

  test('the app boots without a page error or the recovery panel', async ({ page }) => {
    const errors = await openApp(page);
    await expect(page.locator('.boot-recovery')).toHaveCount(0);
    expect(errors).toEqual([]);
  });
});

test.describe('quiz flow', () => {
  test('a new quiz defaults to every matching card even when the deck has more than 20', async ({ page }) => {
    await openApp(page);
    const cards = ['question,answer,category', ...Array.from({ length: 32 }, (_, i) =>
      `Question ${i + 1},Answer ${i + 1},${i < 25 ? 'Main' : 'Extra'}`)].join('\n');
    await importText(page, 'Large deck.csv', cards);
    await page.locator('#heroStudyBtn').click();
    await page.locator('#setupDeck').selectOption({ label: 'Large deck' });
    await expect(page.locator('#quizCount')).toHaveValue('');
    await expect(page.locator('#availableCount')).toHaveText('32');
    await page.locator('label.choice').filter({ hasText: /^Extra$/ }).click();
    await expect(page.locator('#availableCount')).toHaveText('25');
    await page.locator('#beginQuizBtn').click();
    await expect(page.locator('#studyProgressText')).toHaveText('1 / 25');
  });

  test('a card can be revealed and graded through to the summary', async ({ page }) => {
    await openApp(page);
    await startQuiz(page, { count: 2 });
    await expect(page.locator('#studyQuestion')).not.toBeEmpty();
    await expect(page.locator('#studyCardInner')).not.toHaveClass(/flipped/);

    await page.locator('#revealBtn').click();
    await expect(page.locator('#studyCardInner')).toHaveClass(/flipped/);
    await expect(page.locator('#studyAnswer')).not.toBeEmpty();
    await page.locator('.grade-btn[data-grade="Good"]').click();

    await expect(page.locator('#studyProgressText')).toContainText('2');
    await page.locator('#revealBtn').click();
    await page.locator('.grade-btn[data-grade="Easy"]').click();

    await expect(page.locator('#summaryView')).toHaveClass(/active/);
    await expect(page.locator('#summaryTitle')).toBeVisible();
  });

  test('the keyboard shortcuts flip and grade a card', async ({ page }) => {
    await openApp(page);
    await startQuiz(page, { count: 2 });
    await page.keyboard.press('Space');
    await expect(page.locator('#studyCardInner')).toHaveClass(/flipped/);
    await page.keyboard.press('3');
    await expect(page.locator('#studyProgressText')).toContainText('2');
  });

  test('an interrupted quiz is offered again after a reload', async ({ page }) => {
    await openApp(page);
    await startQuiz(page, { count: 3 });
    await page.locator('#revealBtn').click();
    await page.locator('.grade-btn[data-grade="Good"]').click();
    await page.locator('#exitStudyBtn').click();
    await expect(page.locator('#homeView')).toHaveClass(/active/);

    await page.reload();
    await expect(page.locator('#unfinishedQuizList')).toContainText('2');
  });

  test('grades survive a reload and show up in the statistics', async ({ page }) => {
    await openApp(page);
    await startQuiz(page, { count: 1 });
    await page.locator('#revealBtn').click();
    await page.locator('.grade-btn[data-grade="Good"]').click();
    await expect(page.locator('#summaryView')).toHaveClass(/active/);

    await page.reload();
    await expect(page.locator('#statReviews')).toHaveText('1');
    await expect(page.locator('#statLearned')).toHaveText('1');
    await expect(page.locator('#statAccuracy')).toHaveText('100%');
  });

  test('the statistics read n/a rather than a dash before any attempt', async ({ page }) => {
    await openApp(page);
    await expect(page.locator('#statAccuracy')).toHaveText('n/a');
  });
});

test('two devices share decks, interrupted quizzes, offline edits, and completed history', async ({ browser }) => {
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'flashstud-device-test-'));
  const server = spawn('python3', ['-B', 'tests/demo_server.py', '--port', '0',
    '--sync-file', path.join(tmp, 'shared.json')], { cwd: path.join(__dirname, '..') });
  const closed = new Promise(resolve => server.once('close', resolve));
  const [laptop, tablet] = await Promise.all([
    browser.newContext(),
    browser.newContext({ viewport: { width: 820, height: 1180 }, hasTouch: true }),
  ]);
  try {
    const url = await new Promise((resolve, reject) => {
      server.once('error', reject);
      server.once('exit', code => reject(new Error(`The sync test server exited with ${code}`)));
      server.stdout.on('data', data => {
        const address = data.toString().match(/http:\/\/127\.0\.0\.1:\d+/);
        if (address) resolve(address[0]);
      });
    });
    const first = await laptop.newPage();
    const second = await tablet.newPage();
    const syncStatus = page => page.locator('#deviceSyncStatus');
    await Promise.all([first.goto(url), second.goto(url)]);
    await expect(syncStatus(first)).toHaveText('Synced across devices');
    await expect(syncStatus(second)).toHaveText('Synced across devices');
    await importText(first, 'Synced deck.csv', 'question,answer\nFirst prompt,One\nSecond prompt,Two\n');
    await expect(second.locator('#deckGrid')).toContainText('Synced deck');
    await startQuiz(first, { count: 2, deck: 'Synced deck' });
    await first.locator('#revealBtn').click();
    await first.locator('.grade-btn[data-grade="Good"]').click();
    await first.locator('#exitStudyBtn').click();
    await expect(second.locator('#unfinishedQuizList')).toContainText('Card 2 of 2');
    await second.locator('#unfinishedQuizList').getByRole('button', { name: 'Resume' }).click();
    await expect(second.locator('#studyQuestion')).toHaveText('Second prompt');

    await tablet.setOffline(true);
    await second.locator('#studyBookmarkBtn').click();
    await second.locator('#revealBtn').click();
    await second.locator('.grade-btn[data-grade="Easy"]').click();
    await expect(second.locator('#summaryView')).toHaveClass(/active/);
    await first.locator('#settingsBtn').click();
    await first.locator('[data-theme-choice="ocean"]').click();
    await first.locator('#settingsDialog [data-close-dialog]').click();
    await expect(syncStatus(first)).toHaveText('Synced across devices');
    await tablet.setOffline(false);
    await second.locator('.main-nav [data-route="history"]').click();
    await expect(second.locator('#historyList')).toContainText('Synced deck');
    await expect(second.locator('html')).toHaveAttribute('data-theme', 'ocean');
    await expect(first.locator('#statReviews')).toHaveText('1');
    await expect(first.locator('#resumeBanner')).toBeHidden();
    await first.reload();
    await expect(first.locator('#statReviews')).toHaveText('1');
    await expect(first.locator('#statLearned')).toHaveText('2');
    await first.locator('#browseDeckSelect').selectOption({ label: 'Synced deck' });
    const savedCard = first.locator('.browse-row').filter({ hasText: 'Second prompt' });
    await savedCard.locator('summary').click();
    await expect(savedCard.getByRole('button', { name: 'Bookmarked' })).toBeVisible();
  } finally {
    await Promise.all([laptop.close(), tablet.close()]);
    server.kill();
    await closed;
    fs.rmSync(tmp, { recursive: true, force: true });
  }
});

test.describe('importing', () => {
  test('a CSV chosen from disk becomes a deck', async ({ page }) => {
    await openApp(page);
    await page.locator('#fileInput').setInputFiles({
      name: 'Chemistry__Elements.csv',
      mimeType: 'text/csv',
      buffer: Buffer.from('question,answer\nSymbol for gold?,Au\nSymbol for iron?,Fe\n'),
    });
    await expect(page.locator('#deckGrid')).toContainText('Elements');
    await expect(page.locator('#statCards')).toHaveText('36');
  });

  test('a quoted field containing a comma stays in one card', async ({ page }) => {
    await openApp(page);
    await page.locator('#fileInput').setInputFiles({
      name: 'Quoting__Test.csv',
      mimeType: 'text/csv',
      buffer: Buffer.from('question,answer\n"One, two, three?","Yes, all three."\n'),
    });
    await expect(page.locator('#deckGrid')).toContainText('Test');
    await startQuiz(page, { count: 1, deck: 'Test' });
    await expect(page.locator('#studyQuestion')).toHaveText('One, two, three?');
    await page.locator('#revealBtn').click();
    await expect(page.locator('#studyAnswer')).toHaveText('Yes, all three.');
  });

  test('a Q and A text block is recognised without a header row', async ({ page }) => {
    await openApp(page);
    await page.locator('#fileInput').setInputFiles({
      name: 'Blocks__Notes.txt',
      mimeType: 'text/plain',
      buffer: Buffer.from('Q: What is the capital of Norway?\nA: Oslo\n\nQ: And of Sweden?\nA: Stockholm\n'),
    });
    await expect(page.locator('#statCards')).toHaveText('36');
  });
});

test.describe('practicals', () => {
  test('a sample pack loads and reveals its solution on request', async ({ page }) => {
    await openApp(page);
    await page.locator('button[data-route="practice"]').first().click();
    await expect(page.locator('#practiceView')).toHaveClass(/active/);
    await expect(page.locator('#practiceTasks')).toContainText('Read the data');
    await expect(page.locator('#practiceEmpty')).toBeHidden();
    await expect(page.locator('#practicePackMeta')).toContainText('25 minutes');
    await expect(page.locator('#practiceTasks')).not.toContainText('DictReader(handle)]');
    await page.locator('#practiceTasks button', { hasText: /solution/i }).first().click();
    await expect(page.locator('#practiceTasks')).toContainText('DictReader(handle)]');
  });
});

test.describe('settings and data', () => {
  test('renaming the app updates the header and the tab title', async ({ page }) => {
    await openApp(page);
    await page.locator('#settingsBtn').click();
    await page.locator('button[data-settings-tab="wording"]').click();
    const nameField = page.locator('#labelEditor input').first();
    await nameField.fill('Study Lab');
    await expect(page.locator('.brand-name')).toHaveText('Study Lab');
    await expect(page).toHaveTitle('Study Lab: Local Flashcards');
  });

  test('dark mode is applied and remembered', async ({ page }) => {
    await openApp(page);
    await page.locator('#colorModeBtn').click();
    await expect(page.locator('html')).toHaveAttribute('data-theme', 'midnight');
    await page.reload();
    await expect(page.locator('html')).toHaveAttribute('data-theme', 'midnight');
  });

  test('a backup downloads under the FlashStud name and restores', async ({ page }) => {
    await openApp(page);
    await page.locator('#settingsBtn').click();
    await page.locator('button[data-settings-tab="data"]').click();
    const [download] = await Promise.all([
      page.waitForEvent('download'),
      page.locator('#backupBtn').click(),
    ]);
    expect(download.suggestedFilename()).toMatch(/^flashstud-\d{4}-\d{2}-\d{2}\.flashstud-backup\.json$/);
    const stream = await download.createReadStream();
    const chunks = [];
    for await (const chunk of stream) chunks.push(chunk);
    const payload = JSON.parse(Buffer.concat(chunks).toString('utf8'));
    expect(payload.app).toBe('FlashStud');
    expect(Array.isArray(payload.state.decks)).toBe(true);
  });
});

test.describe('upgrading from the old name', () => {
  test('data saved under the previous storage key is picked up', async ({ page }) => {
    await page.addInitScript(() => {
      localStorage.setItem('recall-flashcards-v1', JSON.stringify({
        libraryVersion: 1,
        decks: [{
          id: 'legacy-deck', name: 'Legacy Deck', subject: 'Archive', source: 'manual',
          cards: [{ id: 'legacy-1', contentId: 'legacy-1', question: 'Kept?', answer: 'Yes', category: 'General', tags: [], priority: 'core', order: 0 }],
        }],
        ratings: { 'legacy-1': 'Good' },
        preferences: { theme: 'paper' },
      }));
    });
    await page.goto('/index.html');
    await expect(page.locator('#deckGrid')).toContainText('Legacy Deck');
  });
});

test.describe('Anki compatibility', () => {
  // What Anki writes with File > Export > Notes in Plain Text. The note type
  // sits in column 1 and the deck in column 2, so a naive "first two columns"
  // reader would make every card read "Basic" / "Languages::Spanish".
  const ANKI_EXPORT = [
    '#separator:tab',
    '#html:true',
    '#notetype column:1',
    '#deck column:2',
    '#tags column:5',
    'Basic\tLanguages::Spanish\tHola\t<b>Hello</b><br>Good day\tgreeting basic',
    'Basic\tLanguages::Spanish\t&iquest;C&oacute;mo est&aacute;s?\tHow are you?\tgreeting',
    'Basic\tLanguages::Spanish\tGracias\t<div>Thank you</div>\t',
  ].join('\n');

  test('an Anki text export imports the real questions, not the note type', async ({ page }) => {
    await openApp(page);
    await importText(page, 'Spanish.txt', ANKI_EXPORT);
    await expect(page.locator('#deckGrid')).toContainText('Spanish');
    await expect(page.locator('#statCards')).toHaveText('37');   // 34 samples + 3

    await startQuiz(page, { count: 3, deck: 'Spanish' });
    await expect(page.locator('#studyQuestion')).toHaveText('Hola');
    expect(await page.locator('#studyQuestion').innerText()).not.toContain('Basic');
  });

  test('HTML in an Anki field becomes clean text', async ({ page }) => {
    await openApp(page);
    await importText(page, 'Spanish.txt', ANKI_EXPORT);
    await startQuiz(page, { count: 3, deck: 'Spanish' });
    await page.locator('#revealBtn').click();
    // <b> is dropped and <br> becomes a real line break.
    await expect(page.locator('#studyAnswer')).toHaveText('Hello\nGood day');
    const answer = await page.locator('#studyAnswer').innerText();
    expect(answer).not.toContain('<b>');
    expect(answer).not.toContain('<br>');
  });

  test('HTML entities are decoded', async ({ page }) => {
    await openApp(page);
    await importText(page, 'Spanish.txt', ANKI_EXPORT);
    await startQuiz(page, { count: 3, deck: 'Spanish', order: 'original' });
    await page.locator('#revealBtn').click();
    await page.locator('.grade-btn[data-grade="Good"]').click();
    await expect(page.locator('#studyQuestion')).toHaveText('\u00bfC\u00f3mo est\u00e1s?');
  });

  test('the Anki deck name becomes the category', async ({ page }) => {
    await openApp(page);
    await importText(page, 'Spanish.txt', ANKI_EXPORT);
    await page.locator('#heroStudyBtn').click();
    await page.locator('#setupDeck').selectOption({ label: 'Spanish' });
    // "Languages::Spanish" keeps its leaf, not the whole nested path.
    await expect(page.locator('#categoryChoices')).toContainText('Spanish');
    await expect(page.locator('#categoryChoices')).not.toContainText('Languages::');
  });

  test('a plain two column Anki export works without column directives', async ({ page }) => {
    await openApp(page);
    await importText(page, 'Minimal.txt', '#separator:tab\n#html:true\nFront one\tBack one\nFront two\tBack two\n');
    await expect(page.locator('#statCards')).toHaveText('36');
    await startQuiz(page, { count: 2, deck: 'Minimal' });
    await expect(page.locator('#studyQuestion')).toHaveText('Front one');
  });

  test('a deck exports in the format Anki imports', async ({ page }) => {
    await openApp(page);
    await page.getByLabel('Manage Capitals').click();
    const [download] = await Promise.all([
      page.waitForEvent('download'),
      page.locator('#deckGrid .deck-card', { hasText: 'Capitals' }).getByText('To Anki').click(),
    ]);
    expect(download.suggestedFilename()).toBe('Capitals_anki.txt');
    const stream = await download.createReadStream();
    const chunks = [];
    for await (const chunk of stream) chunks.push(chunk);
    const text = Buffer.concat(chunks).toString('utf8');

    expect(text).toContain('#separator:tab');
    expect(text).toContain('#deck column:3');
    expect(text).toContain('#tags column:4');
    const rows = text.split('\n').filter(line => line && !line.startsWith('#'));
    expect(rows).toHaveLength(10);
    const [question, answer, deck, tags] = rows[0].split('\t');
    expect(question).toBe('What is the capital of Portugal?');
    expect(answer).toBe('Lisbon');
    expect(deck).toBe('FlashStud::Geography::Capitals');
    expect(tags).not.toContain(' ');   // Anki tags cannot contain spaces
  });

  test('a deck survives a round trip out to Anki and back', async ({ page }) => {
    await openApp(page);
    await page.getByLabel('Manage Capitals').click();
    const [download] = await Promise.all([
      page.waitForEvent('download'),
      page.locator('#deckGrid .deck-card', { hasText: 'Capitals' }).getByText('To Anki').click(),
    ]);
    const stream = await download.createReadStream();
    const chunks = [];
    for await (const chunk of stream) chunks.push(chunk);

    await importText(page, 'Roundtrip.txt', Buffer.concat(chunks).toString('utf8'));
    await expect(page.locator('#statCards')).toHaveText('44');   // 34 plus the 10 read back
    await startQuiz(page, { count: 1, deck: 'Roundtrip' });
    await expect(page.locator('#studyQuestion')).toHaveText('What is the capital of Portugal?');
    await page.locator('#revealBtn').click();
    await expect(page.locator('#studyAnswer')).toHaveText('Lisbon');
  });

  test('a real .apkg imports end to end through the server', async ({ page }) => {
    // Built here rather than committed, so no binary fixture lives in the repo.
    const apkg = path.join(fs.mkdtempSync(path.join(os.tmpdir(), 'flashstud-apkg-')), 'French.apkg');
    execFileSync('python3', [path.join(__dirname, 'make_apkg_fixture.py'), apkg]);

    await openApp(page);
    await page.locator('#fileInput').setInputFiles(apkg);

    await expect(page.locator('#deckGrid')).toContainText('French');
    await expect(page.locator('#statCards')).toHaveText('37');

    await startQuiz(page, { count: 3, deck: 'French', order: 'original' });
    await expect(page.locator('#studyQuestion')).toHaveText('Bonjour');
    await page.locator('#revealBtn').click();
    // The HTML inside the package field is cleaned on the way through.
    await expect(page.locator('#studyAnswer')).toHaveText('Hello\nGood day');
  });

  test('an unreadable .apkg reports the server message instead of failing silently', async ({ page }) => {
    await openApp(page);
    await page.locator('#fileInput').setInputFiles({
      name: 'Broken.apkg',
      mimeType: 'application/octet-stream',
      buffer: Buffer.from('this is not a zip archive'),
    });
    await expect(page.locator('#toast')).toContainText('Import failed');
    await expect(page.locator('#toast')).toContainText('not a readable .apkg');
    await expect(page.locator('#statCards')).toHaveText('34');   // library untouched
  });
});
