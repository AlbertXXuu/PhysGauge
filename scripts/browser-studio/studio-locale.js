(() => {
  const selector = document.querySelector('#studio-language');
  if (!selector) return;
  const documentRoot = document.documentElement;
  const cookie = 'alvenx-locale';
  const copy = Array.from(document.querySelectorAll('[data-zh]'), element => ({
    element, english: element.textContent, chinese: element.dataset.zh,
  }));
  const labels = Array.from(document.querySelectorAll('[data-zh-label]'), element => ({
    element, english: element.getAttribute('aria-label'), chinese: element.dataset.zhLabel,
  }));
  const texts = [
    [".view-menu__panel [data-view='calibration'] .ax-glass-nav-label", 'Collision calibration', '碰撞校准'],
    [".view-menu__panel [data-view='learned'] .ax-glass-nav-label", 'Learned dynamics', '学习动力学'],
  ];
  for (const [query, english, chinese] of texts) {
    document.querySelectorAll(query).forEach(element => copy.push({ element, english, chinese }));
  }
  for (const [query, english, chinese] of [
    ["nav [data-view='calibration']", 'Collision calibration', '碰撞校准'],
    ["nav [data-view='learned']", 'Learned dynamics', '学习动力学'],
    ['.protocol-details summary', 'Technical protocol identifier', '技术协议标识'],
    ['[data-view-menu] summary', 'Views', '视图'],
  ]) {
    const parent = document.querySelector(query);
    if (!parent) continue;
    const element = parent.querySelector('.ax-glass-nav-label') || parent.firstChild;
    copy.push({ element, english, chinese });
  }
  labels.push({
    element: document.querySelector('[data-view-menu] summary'),
    english: 'Choose evidence view', chinese: '选择证据视图',
  });

  function queryLanguage() {
    return new URL(location.href).searchParams.get('lang');
  }

  function readPreference() {
    const language = queryLanguage();
    if (language === 'zh-CN' || language === 'zh') return 'zh-CN';
    if (language === 'en') return 'en';
    return document.cookie.split(/;\s*/).includes(`${cookie}=zh-CN`) ? 'zh-CN' : 'en';
  }

  function choose(language) {
    const chinese = language === 'zh-CN';
    documentRoot.lang = language;
    document.title = chinese ? '碰撞指标校准 · PhysGauge' : 'Collision metric calibration · PhysGauge';
    selector.value = language;
    for (const item of copy) item.element.textContent = chinese ? item.chinese : item.english;
    for (const item of labels) item.element.setAttribute('aria-label', chinese ? item.chinese : item.english);
    const recorded = document.querySelector('.studio-options a');
    if (recorded) recorded.href = chinese ? '/demos/physgauge/?lang=zh-CN' : '/demos/physgauge/';
    window.dispatchEvent(new Event('physgauge-language'));
  }

  selector.addEventListener('change', () => {
    const language = selector.value;
    const value = language === 'zh-CN' ? 'zh-CN; Max-Age=31536000' : '; Max-Age=0';
    document.cookie = `${cookie}=${value}; Path=/; SameSite=Lax${location.protocol === 'https:' ? '; Secure' : ''}`;
    if (queryLanguage()) {
      const url = new URL(location.href);
      url.searchParams.set('lang', language);
      history.replaceState(history.state, '', url);
    }
    choose(language);
  });
  window.addEventListener('pageshow', () => choose(readPreference()));
  choose(readPreference());
})();
