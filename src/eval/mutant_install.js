// Mutation installer shared by the QA benchmark (src/eval/mutants.py, injected with page.evaluate)
// and the healer benchmark's mutant server (src/eval/mutant_server.py, injected into the HTML).
// It is one arrow function expression taking {cls, renamed, rename, block, effects, delayMs, isFill, thirdParty}.
(args) => {
  const { cls, renamed, rename, block, effects, delayMs, isFill, thirdParty } = args;
  const hook = rename ? renamed : cls;
  if (rename) {
    // A refactor renames the stylesheet too: copy every rule that uses the old class.
    const escaped = cls.replace(/[.*+?^${}()|[\]\\-]/g, '\\$&');
    const uses = new RegExp('\\.' + escaped + '(?![\\w-])');
    const usesAll = new RegExp('\\.' + escaped + '(?![\\w-])', 'g');
    for (const sheet of Array.from(document.styleSheets)) {
      let rules;
      try { rules = Array.from(sheet.cssRules); } catch (err) { continue; }
      const copies = rules.filter((r) => r.selectorText && uses.test(r.selectorText))
                          .map((r) => r.cssText.replace(usesAll, '.' + renamed));
      for (const text of copies) { try { sheet.insertRule(text, sheet.cssRules.length); } catch (err) {} }
    }
    const apply = () => document.querySelectorAll('.' + CSS.escape(cls)).forEach((el) => {
      el.classList.remove(cls);
      el.classList.add(renamed);
    });
    apply();
    new MutationObserver(apply).observe(document.documentElement,
      { subtree: true, childList: true, attributes: true, attributeFilter: ['class'] });
  }
  if (delayMs > 0) {
    const style = document.createElement('style');
    style.textContent = '.' + CSS.escape(cls) + ' { display: none !important; }';
    document.head.append(style);
    setTimeout(() => style.remove(), delayMs);
  }
  const onHook = (e) => e.target instanceof Element && e.target.closest('.' + CSS.escape(hook));
  const isCommit = (e) => isFill ? (e.type === 'keydown' && e.key === 'Enter') : e.type === 'click';
  const once = () => { let done = false; return (fn) => { if (!done) { done = true; fn(); } }; };
  const fireOnce = once();
  const effectOnce = once();
  const failingSave = () => fetch('api/todos', { method: 'POST', body: '{}' }).catch(() => {});
  if (effects.length) {
    const run = () => {
      if (effects.includes('console_noise')) console.error('[analytics] Failed to flush event queue: quota exceeded');
      if (effects.includes('third_party_404')) { const img = new Image(); img.src = thirdParty + '/collect?e=' + Date.now(); }
      if (effects.includes('persist_fail')) failingSave();
    };
    // Capture phase on window: runs before any blocking listener and before the app, and an app
    // calling stopPropagation cannot hide it. The timeout lets the app's handler run first.
    window.addEventListener(isFill ? 'keydown' : 'click', (e) => {
      if (onHook(e) && isCommit(e)) effectOnce(() => setTimeout(run, 30));
    }, true);
  }
  if (block) {
    const events = isFill ? ['keydown', 'keypress', 'keyup', 'input', 'change']
                          : ['pointerdown', 'mousedown', 'pointerup', 'mouseup', 'click'];
    const stop = (e) => {
      if (!onHook(e)) return;
      e.stopImmediatePropagation();
      e.preventDefault();
      if (!isCommit(e)) return;
      if (block === 'throw') fireOnce(() => { throw new TypeError("Cannot read properties of undefined (reading 'completed')"); });
      if (block === 'request') fireOnce(failingSave);
    };
    events.forEach((type) => window.addEventListener(type, stop, true));
  }
}
