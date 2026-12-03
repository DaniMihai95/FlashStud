/* Playback clock drives both original teaching slides and their visual reveals. */
window.createCtaiWatch = function ({readProgress, writeProgress, openMock, reportError, beforePlay}) {
  const view = document.getElementById('ctaiWatch');
  const get = name => document.getElementById('ctaiWatch' + name);
  const audio = get('Audio');
  const timeline = get('Time');
  const review = get('Review');
  const play = get('Play');
  let chapters = [];
  let chapterIndex = -1;
  let slideIndex = -1;
  let stageIndex = -1;
  let pendingTime = null;
  let mediaFailed = false;
  let savedAt = -10;
  let request = null;
  let stepItems = [];
  let outline = [];
  let figureWindow;
  let chart;
  let diagram;
  const chapter = () => chapters[chapterIndex];
  const clock = time => {
    const seconds = Math.max(0, Math.floor(time));
    return Math.floor(seconds / 60) + ':' + String(seconds % 60).padStart(2, '0');
  };

  function element(tag, value, className) {
    const node = document.createElement(tag);
    if (value) node.textContent = value;
    if (className) node.className = className;
    return node;
  }

  function button(label, action) {
    const node = element('button', label);
    node.type = 'button';
    node.addEventListener('click', action);
    return node;
  }

  function status(message = '') {
    get('Status').textContent = message;
    get('Status').hidden = !message;
  }

  function showReview(show) {
    review.hidden = !show;
    get('ReviewBtn').setAttribute('aria-expanded', String(show));
  }

  function updateChapterOptions() {
    const completed = readProgress().completed || {};
    const options = chapters.map((item, index) => {
      const prefix = item.version === completed[item.id] ? '✓ ' : '';
      const option = element('option', prefix + item.title);
      option.value = index;
      return option;
    });
    get('Select').replaceChildren(...options);
    get('Select').value = chapterIndex;
    const count = chapters.filter(item => completed[item.id] === item.version).length;
    get('Chapter').textContent = chapter().title + ' · ' + count + '/' + chapters.length + ' chapters complete';
  }

  function updateReview() {
    updateChapterOptions();
    outline = chapter().slides.map((slide, index) =>
      button(clock(slide.start) + '  ' + slide.title, () => seekSlide(chapterIndex, index)));
    get('Outline').replaceChildren(...outline);
    get('Question').textContent = chapter().recall;
    get('Answer').textContent = chapter().answer;
    for (const detail of review.querySelectorAll('details')) detail.open = false;
    get('Sources').replaceChildren(...chapter().sources.map(source => {
      const [note, url] = source.split(' | ');
      const item = element('li', note);
      if (url?.startsWith('https://')) {
        const link = element('a', 'Read source');
        link.href = url;
        link.target = '_blank';
        link.rel = 'noopener';
        item.append(' ', link);
      }
      return item;
    }));
    get('Mock').hidden = chapter().id !== 'recap';
    review.scrollTop = 0;
  }

  function makeFigure(figure) {
    const figureBox = element('figure', '', 'ctai-figure');
    figureWindow = element('div', '', 'ctai-figure-window');
    const heatmaps = figure.src.includes('heatmaps');
    figureWindow.dataset.plot = heatmaps ? 'heatmaps' : 'severing';
    const image = element('img');
    image.src = figure.src;
    image.alt = figure.alt;
    figureWindow.append(image);
    // Regions measured against the cropped course figure shown in the slide.
    const areas = heatmaps
      ? [[1, 10.8, 37, 13.9, 14], [1, 20.5, 65, 8.5, 13],
         [2, 44.6, 37, 6.7, 14], [2, 83.4, 65, 8.4, 13]]
      : [[1, 15.8, 19, 25.8, 56], [2, 15.8, 19, 25.8, 56]];
    for (const [stage, left, top, width, height] of areas) {
      const marker = element('mark');
      marker.dataset.stage = stage;
      marker.setAttribute('aria-hidden', 'true');
      Object.assign(marker.style, {left: left + '%', top: top + '%', width: width + '%', height: height + '%'});
      figureWindow.append(marker);
    }
    const original = element('a', 'Open original exam figure');
    original.href = figure.src;
    original.target = '_blank';
    original.rel = 'noopener';
    figureBox.append(figureWindow, original);
    return figureBox;
  }

  function makeDiagram(type) {
    const visual = element('div', '', 'ctai-diagram');
    visual.dataset.diagram = type;
    const grid = element('div', '', 'ctai-diagram-grid');
    grid.setAttribute('aria-hidden', 'true');
    const labels = type === 'xor' ? ['0', '1', '1', '0'] : Array(type === 'kernel' ? 49 : 196).fill('');
    grid.append(...labels.map(label => element('span', label, label === '1' ? 'positive' : '')));
    const caption = {
      xor: 'XOR truth table · rows and columns are the two binary inputs',
      kernel: 'A shared 3 × 3 kernel at example positions',
      patches: '14 × 14 image patches'
    }[type];
    visual.append(grid, element('small', caption));
    return visual;
  }

  function makeChart(data) {
    const graph = element('div', '', 'ctai-bars');
    for (const bar of data.bars) {
      const meter = element('meter');
      meter.min = 0;
      meter.max = 100;
      meter.value = bar.value;
      meter.setAttribute('aria-label', bar.label + ' accuracy');
      const row = element('div');
      row.append(element('span', bar.label), meter, element('strong', '≈ ' + bar.value + '%'));
      graph.append(row);
    }
    return graph;
  }

  function renderSlide(slide) {
    figureWindow = chart = diagram = null;
    get('Slide').dataset.kind = slide.kind;
    get('SlideTitle').textContent = slide.title;
    const body = get('SlideBody');
    body.replaceChildren();
    if (slide.figure) body.append(makeFigure(slide.figure));
    const diagramType = slide.kind === 'xor' ? 'xor' :
      slide.kind === 'grid' ? (chapter().id === '07-vision' ? 'patches' : 'kernel') : '';
    if (diagramType) {
      diagram = makeDiagram(diagramType);
      body.append(diagram);
    }
    if (slide.chart) {
      chart = makeChart(slide.chart);
      body.append(chart);
    }
    const steps = element('ol', '', 'ctai-steps');
    stepItems = slide.steps.map(item => {
      const li = element('li');
      li.append(element('strong', item.label), element('span', item.value));
      return li;
    });
    steps.append(...stepItems);
    body.append(steps);
    if (slide.note) body.append(element('p', slide.note));
    const lines = slide.learner ? [element('p', 'Learner. ' + slide.learner)] : [];
    lines.push(...slide.steps.map((item, index) =>
      element('p', (index === 0 ? 'Tutor. ' : '') + item.speech)));
    get('Transcript').replaceChildren(...lines);
    outline.forEach((item, index) => item.setAttribute('aria-current', index === slideIndex ? 'true' : 'false'));
    get('Stage').scrollTop = 0;
  }

  function reveal(slide, index) {
    stepItems.forEach((item, step) => {
      item.hidden = step > index;
      item.classList.toggle('ctai-current', index === step);
    });
    if (figureWindow) figureWindow.dataset.stage = index;
    if (chart) chart.hidden = index < slide.chart.stage;
    if (diagram?.dataset.diagram === 'xor') diagram.hidden = index < 2;
    if (diagram?.dataset.diagram === 'patches') {
      diagram.querySelector('.ctai-diagram-grid').children[0].classList.toggle('selected', index > 0);
    }
    if (diagram?.dataset.diagram === 'kernel') {
      [...diagram.querySelector('.ctai-diagram-grid').children].forEach((cell, cellIndex) => {
        const row = Math.floor(cellIndex / 7);
        const col = cellIndex % 7;
        cell.classList.toggle('selected', row >= index && row < index + 3 && col >= index && col < index + 3);
      });
    }
  }

  function follow(time) {
    const slides = chapter().slides;
    const nextSlide = slides.findLastIndex(item => item.start <= time);
    const slide = slides[Math.max(0, nextSlide)];
    const nextStage = Math.max(0, slide.steps.findLastIndex(item => item.start <= time));
    if (slideIndex !== nextSlide) {
      slideIndex = nextSlide;
      stageIndex = -1;
      renderSlide(slide);
    }
    if (stageIndex !== nextStage) {
      stageIndex = nextStage;
      reveal(slide, nextStage);
    }
    timeline.value = time;
    timeline.setAttribute('aria-valuetext', clock(time) + ' of ' + clock(chapter().duration));
    get('Clock').textContent = clock(time) + ' / ' + clock(chapter().duration);
    get('Prev').disabled = chapterIndex === 0 && slideIndex === 0;
    get('Next').disabled = chapterIndex === chapters.length - 1 && slideIndex === slides.length - 1;
  }

  function remember(finished = false) {
    if (!chapter()) return;
    const progress = readProgress();
    const seconds = pendingTime ?? audio.currentTime;
    const completed = {...progress.completed};
    if (finished) completed[chapter().id] = chapter().version;
    writeProgress({chapter: chapter().id, version: chapter().version, seconds, completed});
    savedAt = seconds;
  }

  async function startAudio() {
    if (mediaFailed) return;
    const source = audio.src;
    try {
      beforePlay();
      await audio.play();
      if (source === audio.src && !mediaFailed) status();
    } catch (error) {
      if (source === audio.src && view.open && !mediaFailed && error.name !== 'AbortError') {
        status('Tap Play to start the narration.');
      }
    }
  }

  function setChapter(index, seconds, playing = false) {
    if (chapter() && !audio.ended) {
      audio.pause();
      remember();
    }
    chapterIndex = index;
    slideIndex = stageIndex = -1;
    mediaFailed = false;
    savedAt = -10;
    audio.src = chapter().audio + '?v=' + chapter().version;
    timeline.max = chapter().duration;
    timeline.disabled = false;
    pendingTime = seconds;
    play.disabled = false;
    play.textContent = 'Play';
    status();
    updateReview();
    follow(seconds);
    remember();
    if (playing) startAudio();
  }

  function seek(seconds) {
    if (audio.readyState && !mediaFailed) audio.currentTime = seconds;
    pendingTime = audio.readyState && !mediaFailed ? null : seconds;
    follow(seconds);
    remember();
  }

  function seekSlide(targetChapter, targetSlide) {
    const seconds = chapters[targetChapter].slides[targetSlide].start;
    if (targetChapter === chapterIndex) seek(seconds);
    else setChapter(targetChapter, seconds, !audio.paused);
  }

  function move(direction) {
    const target = slideIndex + direction;
    if (target >= 0 && target < chapter().slides.length) {
      seekSlide(chapterIndex, target);
      return;
    }
    const nextChapter = chapterIndex + direction;
    if (!chapters[nextChapter]) return;
    seekSlide(nextChapter, direction > 0 ? 0 : chapters[nextChapter].slides.length - 1);
  }

  audio.addEventListener('loadedmetadata', () => {
    if (pendingTime !== null) {
      const position = Math.min(pendingTime, audio.duration);
      audio.currentTime = position;
      pendingTime = null;
      follow(position);
    }
  });
  audio.addEventListener('timeupdate', () => {
    if (!view.open || pendingTime !== null) return;
    follow(audio.currentTime);
    if (Math.abs(audio.currentTime - savedAt) >= 5) remember();
  });
  audio.addEventListener('pause', () => {
    if (!audio.paused) return;
    play.textContent = 'Play';
    if (view.open && !audio.ended) remember();
  });
  audio.addEventListener('play', () => { play.textContent = 'Pause'; });
  audio.addEventListener('ended', () => {
    remember(true);
    if (chapterIndex + 1 < chapters.length) setChapter(chapterIndex + 1, 0, true);
    else {
      play.textContent = 'Replay';
      updateChapterOptions();
      showReview(true);
      get('QuestionBox').open = true;
    }
  });
  audio.addEventListener('error', () => {
    if (!view.open || !chapter()) return;
    mediaFailed = true;
    play.disabled = true;
    status('The narration could not load. Use Next, the playback slider, or Review to follow the slides.');
  });
  timeline.addEventListener('input', () => seek(Number(timeline.value)));
  get('Prev').addEventListener('click', () => move(-1));
  get('Replay').addEventListener('click', () => seekSlide(chapterIndex, slideIndex));
  get('Next').addEventListener('click', () => move(1));
  play.addEventListener('click', () => {
    if (audio.paused) {
      if (audio.ended) seek(0);
      startAudio();
    } else audio.pause();
  });
  get('Select').addEventListener('change', event => seekSlide(Number(event.target.value), 0));
  get('ReviewBtn').addEventListener('click', () => showReview(review.hidden));
  get('Close').addEventListener('click', () => view.close());
  get('Mock').addEventListener('click', () => { view.close(); openMock(); });
  view.addEventListener('close', () => {
    audio.pause();
    if (chapter()) remember();
    const url = new URL(location.href);
    if (url.searchParams.get('watch') === 'ctai') {
      url.searchParams.delete('watch');
      history.replaceState(null, '', url);
    }
  });
  window.addEventListener('pagehide', () => { if (view.open && chapter()) remember(); });
  document.addEventListener('visibilitychange', () => {
    if (document.visibilityState === 'hidden' && view.open && chapter()) remember();
  });

  async function open() {
    if (view.open) return;
    try {
      request ||= fetch('/watch/ctai.json', {cache: 'no-cache'}).then(async response => {
        if (!response.ok) throw new Error('Presentation unavailable');
        const result = await response.json();
        if (!result.chapters?.length) throw new Error('No chapters found');
        return result.chapters;
      });
      chapters = await request;
      if (view.open) return;
      const progress = readProgress();
      const index = Math.max(0, chapters.findIndex(item => item.id === progress.chapter));
      const item = chapters[index];
      const position = progress.version === item.version && progress.seconds >= 0 &&
        progress.seconds < item.duration - .3 ? progress.seconds : 0;
      chapterIndex = -1;
      view.showModal();
      const url = new URL(location.href);
      url.searchParams.set('watch', 'ctai');
      history.replaceState(null, '', url);
      showReview(false);
      setChapter(index, position);
      play.focus();
    } catch (error) {
      request = null;
      reportError('The CTAI presentation could not load. Check that FlashStud is running and try again.');
      console.warn('CTAI presentation:', error);
    }
  }

  return {open};
};
