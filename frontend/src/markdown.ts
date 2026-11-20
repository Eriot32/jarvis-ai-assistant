/** Markdown renderer for bot messages: GFM, syntax highlighting, LaTeX, sanitized. */
import { Marked } from 'marked';
import { markedHighlight } from 'marked-highlight';
import markedKatex from 'marked-katex-extension';
import hljs from 'highlight.js';
import DOMPurify from 'dompurify';
import 'highlight.js/styles/github-dark.css';
import 'katex/dist/katex.min.css';

/** Fenced block (closed or still streaming) or inline code span; odd indexes are code. */
const CODE_SPLIT = /(```[\s\S]*?(?:```|$)|`[^`\n]*`)/;

const BLOCK_MATH = /\\\[([\s\S]*?)\\\]/g;
const INLINE_MATH = /\\\(([\s\S]*?)\\\)/g;

/** Turn LaTeX delimiters into `$`/`$$` so the katex extension can parse them. */
export function normalizeMath(src: string): string {
  return src
    .split(CODE_SPLIT)
    .map((part, index) =>
      index % 2 === 1
        ? part
        : part
            .replace(BLOCK_MATH, (_match, body: string) => `\n$$\n${body.trim()}\n$$\n`)
            .replace(INLINE_MATH, (_match, body: string) => `$${body.trim()}$`),
    )
    .join('');
}

const markdown = new Marked();
markdown.use(
  markedHighlight({
    langPrefix: 'language-',
    highlight(code, lang) {
      const language = lang && hljs.getLanguage(lang) ? lang : 'plaintext';
      return hljs.highlight(code, { language, ignoreIllegals: true }).value;
    },
  }),
);
markdown.use(markedKatex({ throwOnError: false, nonStandard: true }));
markdown.setOptions({ gfm: true, breaks: false });

function languageOf(pre: Element): string {
  const match = pre.querySelector('code')?.className.match(/language-([\w+#.-]+)/);
  return match ? match[1] : 'text';
}

/** Wrap each `<pre>` in a code block frame with a language label and copy button. */
function decorateCodeBlocks(html: string): string {
  const template = document.createElement('template');
  template.innerHTML = html;
  for (const pre of Array.from(template.content.querySelectorAll('pre'))) {
    const block = document.createElement('div');
    block.className = 'code-block';

    const head = document.createElement('div');
    head.className = 'code-head';
    const label = document.createElement('span');
    label.className = 'code-lang';
    label.textContent = languageOf(pre);
    const button = document.createElement('button');
    button.type = 'button';
    button.className = 'copy-btn';
    button.textContent = 'Copy';
    head.append(label, button);

    pre.replaceWith(block);
    block.append(head, pre);
  }
  return template.innerHTML;
}

export function renderMarkdown(src: string): string {
  const html = markdown.parse(normalizeMath(src), { async: false });
  const clean = DOMPurify.sanitize(html, {
    USE_PROFILES: { html: true, svg: true, mathMl: true },
  });
  return decorateCodeBlocks(clean);
}

function legacyCopy(text: string): boolean {
  const area = document.createElement('textarea');
  area.value = text;
  area.setAttribute('readonly', '');
  area.style.position = 'fixed';
  area.style.opacity = '0';
  document.body.append(area);
  area.select();
  const ok = document.execCommand('copy');
  area.remove();
  return ok;
}

async function writeClipboard(text: string): Promise<boolean> {
  try {
    await navigator.clipboard.writeText(text);
    return true;
  } catch {
    return legacyCopy(text);
  }
}

const resetTimers = new WeakMap<HTMLElement, number>();

/** One delegated listener for every copy button inside the chat container. */
export function bindCopy(container: HTMLElement): void {
  container.addEventListener('click', (event) => {
    const target = event.target;
    if (!(target instanceof Element)) return;
    const button = target.closest<HTMLElement>('button.copy-btn');
    if (!button || !container.contains(button)) return;
    const code = button.closest('.code-block')?.querySelector('pre');
    if (!code) return;

    void writeClipboard(code.innerText.replace(/\n$/, '')).then((ok) => {
      if (!ok) return;
      button.textContent = 'Copied';
      const pending = resetTimers.get(button);
      if (pending) window.clearTimeout(pending);
      resetTimers.set(
        button,
        window.setTimeout(() => {
          button.textContent = 'Copy';
          resetTimers.delete(button);
        }, 1200),
      );
    });
  });
}
