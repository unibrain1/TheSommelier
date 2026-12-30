const still = matchMedia('(prefers-reduced-motion: reduce)').matches;
function count(el) {
  const n = +el.dataset.n, start = performance.now();
  // Frames can stop in a hidden tab, so a timer sets the true value.
  let done = false;
  setTimeout(() => { done = true; el.textContent = el.dataset.pre + n.toLocaleString('en-US'); }, 1600);
  (function step(now) {
    if (done) return;
    const p = Math.max(0, Math.min((now - start) / 1400, 1));
    el.textContent = el.dataset.pre + Math.round(n * (1 - (1 - p) ** 3)).toLocaleString('en-US');
    if (p < 1 && now - start < 1400) requestAnimationFrame(step);
  })(start);
}
if (!still && 'IntersectionObserver' in window) {
  document.documentElement.classList.add('js');
  const seen = new IntersectionObserver(entries => entries.forEach(e => {
    if (!e.isIntersecting) return;
    e.target.classList.add('on');
    e.target.querySelectorAll('.count').forEach(count);
    seen.unobserve(e.target);
  }), { threshold: 0.15 });
  document.querySelectorAll('.reveal').forEach(el => seen.observe(el));
}
const tip = document.getElementById('tip');
addEventListener('pointermove', e => {
  const m = e.target.closest && e.target.closest('[data-tip]');
  tip.style.display = m ? 'block' : 'none';
  if (!m) return;
  tip.textContent = m.dataset.tip;
  tip.style.left = Math.min(e.clientX + 12, innerWidth - 180) + 'px';
  tip.style.top = e.clientY + 12 + 'px';
});
