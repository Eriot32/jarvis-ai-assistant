/** Markdown renderer for bot messages: GFM, syntax highlighting (cached), LaTeX, sanitized, safe external links. */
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

const SAFE_LINK_RE = /^(https?:\/\/[^\s/$.?#].[^\s]*|mailto:[^\s@]+@[^\s@]+\.[^\s@]+)$/i;

/** Bounded LRU cache for highlighted code blocks so streaming replies don't re-tokenize completed blocks every frame. */
const HIGHLIGHT_CACHE_LIMIT = 96;
const highlightCache = new Map<string, string>();

function cachedHighlight(code: string, lang: string): string {
  const language = lang && hljs.getLanguage(lang) ? lang : 'plaintext';
  const key = `${language}\0${code}`;
  const hit = highlightCache.get(key);
  if (hit !== undefined) {
    highlightCache.delete(key);
    highlightCache.set(key, hit);
    return hit;
  }
  const highlighted = hljs.highlight(code, { language, ignoreIllegals: true }).value;
  if (highlightCache.size >= HIGHLIGHT_CACHE_LIMIT) {
    const oldest = highlightCache.keys().next().value;
    if (oldest !== undefined) highlightCache.delete(oldest);
  }
  highlightCache.set(key, highlighted);
  return highlighted;
}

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
      return cachedHighlight(code, lang);
    },
  }),
);
markdown.use(markedKatex({ throwOnError: false, nonStandard: true }));
markdown.setOptions({ gfm: true, breaks: false });

function languageOf(pre: Element): string {
  const match = pre.querySelector('code')?.className.match(/language-([\w+#.-]+)/);
  return match ? match[1] : 'text';
}

export function isSafeExternalUrl(href: string | null | undefined): boolean {
  if (!href) return false;
  return SAFE_LINK_RE.test(href.trim());
}

/**
 * Post-process sanitized HTML:
 * 1. Wrap `<pre>` blocks in `.code-block` with language label + Copy button (and `.hljs` class on `<code>`).
 * 2. Harden all `<a>` links (`target="_blank"`, `rel="noopener noreferrer"`, strip unsafe schemes).
 */
function decorateMarkdownHtml(html: string): string {
  const template = document.createElement('template');
  template.innerHTML = html;

  for (const a of Array.from(template.content.querySelectorAll('a'))) {
    const rawHref = (a.getAttribute('href') || '').trim();
    if (!isSafeExternalUrl(rawHref)) {
      a.removeAttribute('href');
      a.removeAttribute('target');
      a.classList.add('md-link-disabled');
      continue;
    }
    a.setAttribute('href', rawHref);
    a.setAttribute('target', '_blank');
    a.setAttribute('rel', 'noopener noreferrer');
    a.classList.add('md-link');
  }

  // A formula the model got wrong reads as plain code, not a red parse error.
  for (const broken of Array.from(template.content.querySelectorAll('.katex-error'))) {
    const fallback = document.createElement('code');
    fallback.textContent = broken.textContent || '';
    broken.replaceWith(fallback);
  }

  for (const pre of Array.from(template.content.querySelectorAll('pre'))) {
    const codeEl = pre.querySelector('code');
    if (codeEl) codeEl.classList.add('hljs');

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
    button.setAttribute('aria-label', `Copy ${label.textContent} code`);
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
  return decorateMarkdownHtml(clean);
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
const boundContainers = new WeakSet<HTMLElement>();

function openSafeExternalLink(href: string): void {
  if (!isSafeExternalUrl(href)) return;
  const api = (window as unknown as { pywebview?: { api?: { open_external_url?: (u: string) => Promise<unknown> } } })
    .pywebview?.api;
  if (api && typeof api.open_external_url === 'function') {
    void api.open_external_url(href).catch(() => {
      window.open(href, '_blank', 'noopener,noreferrer');
    });
    return;
  }
  window.open(href, '_blank', 'noopener,noreferrer');
}

/**
 * Delegated listener for both code-block Copy buttons AND safe external Markdown links
 * inside a chat container so links never navigate the PyWebView shell away from J.A.R.V.I.S.
 */
export function bindCopy(container: HTMLElement): void {
  if (boundContainers.has(container)) return;
  boundContainers.add(container);

  container.addEventListener('click', (event) => {
    const target = event.target;
    if (!(target instanceof Element)) return;

    // 1. Intercept Markdown links so WebView2 never navigates the main app window
    const link = target.closest<HTMLAnchorElement>('a');
    if (link && container.contains(link)) {
      event.preventDefault();
      event.stopPropagation();
      const href = link.getAttribute('href');
      if (href && isSafeExternalUrl(href)) {
        openSafeExternalLink(href);
      }
      return;
    }

    // 2. Handle code-block Copy button
    const button = target.closest<HTMLElement>('button.copy-btn');
    if (!button || !container.contains(button)) return;
    const code = button.closest('.code-block')?.querySelector('pre');
    if (!code) return;

    void writeClipboard(code.innerText.replace(/\n$/, '')).then((ok) => {
      if (!ok) return;
      button.textContent = 'Copied';
      button.dataset.copied = '1';
      const pending = resetTimers.get(button);
      if (pending) window.clearTimeout(pending);
      resetTimers.set(
        button,
        window.setTimeout(() => {
          button.textContent = 'Copy';
          delete button.dataset.copied;
          resetTimers.delete(button);
        }, 1200),
      );
    });
  });
}
