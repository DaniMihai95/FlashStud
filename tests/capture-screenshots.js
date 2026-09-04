// Regenerates the README images from the public sample decks.
//
//   node tests/capture-screenshots.js
//
// Playwright captures the page viewport only, so the images show the app and
// never the surrounding browser window, address bar or bookmarks.
const { chromium } = require('@playwright/test');
const { spawn, spawnSync } = require('node:child_process');
const path = require('node:path');
const fs = require('node:fs');

const PORT = 8767;
const BASE = `http://127.0.0.1:${PORT}`;
const ROOT = path.join(__dirname, '..');
const OUT = path.join(ROOT, 'docs', 'screenshots');

function startServer() {
  const child = spawn('python3', [path.join(__dirname, 'demo_server.py'), '--port', String(PORT)],
    { cwd: ROOT, stdio: ['ignore', 'pipe', 'inherit'] });
  return new Promise((resolve, reject) => {
    const timer = setTimeout(() => reject(new Error('demo server did not start')), 15000);
    child.stdout.on('data', chunk => {
      if (String(chunk).includes('running at')) { clearTimeout(timer); resolve(child); }
    });
    child.on('exit', code => { clearTimeout(timer); reject(new Error(`demo server exited with ${code}`)); });
  });
}

/** Grades a few cards so the dashboard shows a used app rather than an empty one. */
async function seedProgress(page, grades) {
  await page.locator('#heroStudyBtn').click();
  await page.locator('#quizCount').fill(String(grades.length));
  await page.locator('#beginQuizBtn').click();
  for (const grade of grades) {
    await page.locator('#revealBtn').click();
    await page.locator(`.grade-btn[data-grade="${grade}"]`).click();
  }
  await page.locator('button[data-route="home"]').first().click();
}

async function shoot(page, name) {
  // Wait out the toast as well as the flip and fade transitions, so a stray
  // "Quiz saved." bubble never lands in a README image.
  await page.locator('#toast.show').waitFor({ state: 'hidden', timeout: 8000 }).catch(() => {});
  await page.waitForTimeout(450);
  await page.screenshot({ path: path.join(OUT, `${name}.png`) });
  console.log('captured', `${name}.png`);
}

(async () => {
  fs.mkdirSync(OUT, { recursive: true });
  const server = await startServer();
  const browser = await chromium.launch();
  try {
    const context = await browser.newContext({
      viewport: { width: 1280, height: 860 },
      deviceScaleFactor: 2,
      reducedMotion: 'reduce',
    });
    const page = await context.newPage();
    await page.goto(`${BASE}/index.html`);
    await page.locator('#deckGrid .deck-card').first().waitFor();

    await seedProgress(page, ['Good', 'Easy', 'Good', 'Hard', 'Good', 'Easy', 'Good']);
    await page.reload();
    await page.locator('#deckGrid .deck-card').first().waitFor();
    await shoot(page, '01-dashboard');

    await page.locator('#heroStudyBtn').click();
    await page.locator('#setupView').waitFor();
    await shoot(page, '02-quiz-setup');

    await page.locator('#quizCount').fill('12');
    await page.locator('#beginQuizBtn').click();
    await page.locator('#studyView').waitFor();
    await page.locator('#revealBtn').click();
    await shoot(page, '03-study-card');

    await page.locator('#exitStudyBtn').click();
    await page.locator('button[data-route="practice"]').first().click();
    await page.locator('#practiceTasks').waitFor();
    await shoot(page, '04-practicals');

    await page.locator('button[data-route="home"]').first().click();
    await page.locator('#colorModeBtn').click();
    await shoot(page, '05-dark-mode');
  } finally {
    await browser.close();
    server.kill('SIGINT');
  }

  // Palette-compress in place, so a regenerated set never re-inflates the repo.
  const optimized = spawnSync('python3', [path.join(__dirname, 'optimize-screenshots.py')],
    { stdio: 'inherit' });
  if (optimized.status !== 0) throw new Error('screenshot optimization failed');
})().catch(error => { console.error(error); process.exit(1); });
