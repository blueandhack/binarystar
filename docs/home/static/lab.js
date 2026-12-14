const theme = document.querySelector('#theme');
const system = matchMedia('(prefers-color-scheme: dark)');
function setTheme(dark) {
  document.documentElement.dataset.theme = dark ? 'dark' : 'light';
  theme.setAttribute('aria-pressed', String(dark));
}
let preference;
try { preference = localStorage.getItem('lab-theme'); } catch {}
setTheme(preference ? preference === 'dark' : system.matches);
system.addEventListener('change', () => {
  if (!preference) setTheme(system.matches);
});
theme.hidden = false;
theme.addEventListener('click', () => {
  setTheme(theme.getAttribute('aria-pressed') !== 'true');
  preference = document.documentElement.dataset.theme;
  try { localStorage.setItem('lab-theme', preference); } catch {}
});

const modes = document.querySelector('.switch');
const buttons = modes.querySelectorAll('button');
function selectMode(selected) {
  for (const button of buttons) {
    button.setAttribute('aria-pressed', String(button === selected));
    document.getElementById(button.getAttribute('aria-controls')).hidden = button !== selected;
  }
}
for (const button of buttons) {
  button.addEventListener('click', () => selectMode(button));
}
selectMode(buttons[0]);
modes.hidden = false;
