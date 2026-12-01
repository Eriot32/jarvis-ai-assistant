import { copyFileSync, createReadStream, existsSync, mkdirSync, statSync } from 'node:fs';
import { resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { defineConfig, type Plugin } from 'vite';
import tailwindcss from '@tailwindcss/vite';

const ROOT = fileURLToPath(new URL('.', import.meta.url));
const AVATAR_DIR = resolve(ROOT, '..', 'vtuber-assets');
const AVATAR_CLIPS = [
  'while-silent.webm',
  'while-talking-or-answering.webm',
  'while-silent.mp4',
  'while-talking-or-answering.mp4',
];

/**
 * Avatar clips live in ../vtuber-assets (shared with the legacy UI).
 * Dev: serve them under /media/. Build: copy them into dist/media/ so the
 * packaged UI is fully self-contained (no CDN, no path outside dist).
 */
function avatarMedia(): Plugin {
  return {
    name: 's1lf1-avatar-media',
    configureServer(server) {
      server.middlewares.use('/media', (req, res, next) => {
        const name = (req.url ?? '').replace(/^\//, '').split('?')[0];
        if (!AVATAR_CLIPS.includes(name)) return next();
        const file = resolve(AVATAR_DIR, name);
        if (!existsSync(file)) return next();
        res.setHeader('Content-Type', name.endsWith('.webm') ? 'video/webm' : 'video/mp4');
        res.setHeader('Content-Length', String(statSync(file).size));
        createReadStream(file).pipe(res);
      });
    },
    writeBundle(options) {
      const out = resolve(options.dir ?? resolve(ROOT, 'dist'), 'media');
      mkdirSync(out, { recursive: true });
      for (const clip of AVATAR_CLIPS) {
        const src = resolve(AVATAR_DIR, clip);
        if (existsSync(src)) copyFileSync(src, resolve(out, clip));
        else this.warn(`avatar clip missing: ${src}`);
      }
    },
  };
}

export default defineConfig({
  base: './',
  plugins: [tailwindcss(), avatarMedia()],
  build: {
    outDir: 'dist',
    emptyOutDir: true,
    target: 'es2022',
    rollupOptions: {
      input: {
        main: resolve(ROOT, 'index.html'),
        floating: resolve(ROOT, 'floating.html'),
      },
      output: {
        manualChunks(id) {
          if (id.includes('node_modules/highlight.js')) return 'vendor-highlight';
          if (id.includes('node_modules/katex') || id.includes('node_modules/marked-katex-extension')) {
            return 'vendor-katex';
          }
          if (
            id.includes('node_modules/marked') ||
            id.includes('node_modules/marked-highlight') ||
            id.includes('node_modules/dompurify')
          ) {
            return 'vendor-markdown';
          }
          return undefined;
        },
      },
    },
  },
});

