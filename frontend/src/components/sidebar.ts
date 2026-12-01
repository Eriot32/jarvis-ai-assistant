import { h, icon, logo } from '../dom';
import type { Backend, ConversationSummary, Placement } from '../types';
import type { Store } from '../state/store';
import { toast, withBusy } from './toast';

type DateBucket = 'Pinned' | 'Today' | 'Yesterday' | 'Previous 7 days' | 'Earlier';

const BUCKET_ORDER: DateBucket[] = ['Pinned', 'Today', 'Yesterday', 'Previous 7 days', 'Earlier'];

function classifyBucket(c: ConversationSummary, now: Date): DateBucket {
  if (c.isPinned) return 'Pinned';
  const raw = c.lastMessageAt || c.updatedAt || c.createdAt;
  const dt = raw ? new Date(raw) : now;
  if (Number.isNaN(dt.getTime())) return 'Earlier';

  const startToday = new Date(now.getFullYear(), now.getMonth(), now.getDate()).getTime();
  const startYesterday = startToday - 86_400_000;
  const startWeek = startToday - 7 * 86_400_000;
  const ts = dt.getTime();
  if (ts >= startToday) return 'Today';
  if (ts >= startYesterday) return 'Yesterday';
  if (ts >= startWeek) return 'Previous 7 days';
  return 'Earlier';
}

function formatShortTime(raw?: string | null): string {
  if (!raw) return '';
  const dt = new Date(raw);
  if (Number.isNaN(dt.getTime())) return '';
  const now = new Date();
  const startToday = new Date(now.getFullYear(), now.getMonth(), now.getDate()).getTime();
  if (dt.getTime() >= startToday) {
    return dt.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
  }
  return dt.toLocaleDateString([], { month: 'short', day: 'numeric' });
}

/**
 * Slim floating left navigation rail with:
 * - Brand + compact New Chat button
 * - Home navigation + compact History toggle button (for <=960px slide-over drawer)
 * - Scrollable local Chat History (search, date grouping, pin, inline rename, delete confirmation, keyboard menu nav)
 * - Existing Controls section (Mic mute, Audio output device, Avatar placement, Settings)
 */
export function createSidebar(store: Store, backend: Backend, onOpenSettings: () => void): HTMLElement {
  let historyDrawerOpen = false;

  const brand = h(
    'div',
    { class: 'rail-brand' },
    h('div', { class: 'brand-mark', 'aria-hidden': 'true' }, logo('size-4')),
    h('span', { class: 'rail-brand-text' }, 'S1LF1'),
  );

  const btnNewChat = h(
    'button',
    { class: 'rail-new-chat', type: 'button', 'data-action': 'new-chat', title: 'New Chat (Ctrl+K)', 'aria-label': 'New Chat' },
    h('span', { class: 'rail-icon' }, icon('plus', 'size-4')),
    h('span', { class: 'rail-label' }, 'New Chat'),
  );

  const btnHome = h(
    'button',
    { class: 'rail-item', type: 'button', 'data-nav': 'home', title: 'Home', 'aria-label': 'Home' },
    h('span', { class: 'rail-icon' }, icon('home', 'size-4')),
    h('span', { class: 'rail-label' }, 'Home'),
  );

  const btnHistoryToggle = h(
    'button',
    {
      class: 'rail-item rail-history-toggle',
      type: 'button',
      'data-action': 'toggle-history',
      title: 'Chat History',
      'aria-label': 'Toggle chat history',
      'aria-expanded': 'false',
    },
    h('span', { class: 'rail-icon' }, icon('history', 'size-4')),
    h('span', { class: 'rail-label' }, 'History'),
  );

  const navGroup = h(
    'nav',
    { class: 'rail-nav', 'aria-label': 'Workspace navigation' },
    btnNewChat,
    h('span', { class: 'rail-section-label' }, 'Workspace'),
    btnHome,
    btnHistoryToggle,
  );

  // --- Chat History Section ---
  let searchQuery = '';
  let searchResults: ConversationSummary[] | null = null;
  let searchTimer: ReturnType<typeof setTimeout> | null = null;
  let openMenuId: string | null = null;
  let confirmDeleteId: string | null = null;
  let renamingId: string | null = null;

  const searchInput = h('input', {
    class: 'history-search-input',
    type: 'search',
    placeholder: 'Search chats...',
    'aria-label': 'Search chat history',
    autocomplete: 'off',
  });
  const searchWrap = h(
    'div',
    { class: 'history-search' },
    h('span', { class: 'history-search-icon', 'aria-hidden': 'true' }, icon('search', 'size-3.5')),
    searchInput,
  );

  const btnHistoryDrawerClose = h(
    'button',
    {
      class: 'btn btn-icon history-drawer-close',
      type: 'button',
      'aria-label': 'Close chat history drawer',
      title: 'Close history',
    },
    icon('close', 'size-3.5'),
  );
  const historyDrawerHead = h(
    'div',
    { class: 'history-drawer-head' },
    h('span', { class: 'rail-section-label history-section-title' }, 'History'),
    btnHistoryDrawerClose,
  );

  const historyList = h('div', { class: 'history-list', role: 'list', 'aria-label': 'Chat history' });
  const historyBackdrop = h('div', { class: 'history-drawer-backdrop', 'aria-hidden': 'true' });

  const setHistoryDrawerOpen = (open: boolean, restoreFocus = false) => {
    if (historyDrawerOpen === open) return;
    historyDrawerOpen = open;
    railEl.classList.toggle('is-history-open', open);
    btnHistoryToggle.classList.toggle('is-active', open);
    btnHistoryToggle.setAttribute('aria-expanded', String(open));
    if (open) {
      setTimeout(() => searchInput.focus(), 40);
    } else if (restoreFocus) {
      btnHistoryToggle.focus();
    }
  };

  btnHistoryToggle.addEventListener('click', (e) => {
    e.stopPropagation();
    setHistoryDrawerOpen(!historyDrawerOpen, true);
  });
  btnHistoryDrawerClose.addEventListener('click', () => setHistoryDrawerOpen(false, true));
  historyBackdrop.addEventListener('click', () => setHistoryDrawerOpen(false, true));

  btnNewChat.addEventListener('click', async () => {
    setHistoryDrawerOpen(false);
    const res = await backend.createConversation().catch(() => null);
    if (!res?.ok) {
      toast(res?.message ?? 'Could not start a new chat.', 'error');
      return;
    }
    const textarea = document.querySelector<HTMLTextAreaElement>('.composer-input');
    setTimeout(() => textarea?.focus(), 60);
  });

  btnHome.addEventListener('click', () => {
    setHistoryDrawerOpen(false);
    store.set({ view: 'home' });
  });

  const closeMenus = (restoreTriggerId?: string | null) => {
    if (openMenuId !== null || confirmDeleteId !== null) {
      const prevId = restoreTriggerId ?? openMenuId;
      openMenuId = null;
      confirmDeleteId = null;
      renderHistory();
      if (restoreTriggerId && prevId) {
        const trigger = historyList.querySelector<HTMLButtonElement>(
          `.history-row[data-conv-id="${prevId}"] .history-more-btn`,
        );
        trigger?.focus();
      }
    }
  };
  document.addEventListener('click', () => closeMenus());

  window.addEventListener('keydown', (e) => {
    if (e.key === 'Escape') {
      if (openMenuId !== null) {
        e.stopPropagation();
        closeMenus(openMenuId);
      } else if (historyDrawerOpen) {
        e.stopPropagation();
        setHistoryDrawerOpen(false, true);
      }
    }
  });

  window.addEventListener('resize', () => {
    if (window.innerWidth > 960 && historyDrawerOpen) {
      setHistoryDrawerOpen(false);
    }
  });

  const runSearch = async (q: string) => {
    const clean = q.trim();
    if (!clean) {
      searchResults = null;
      renderHistory();
      return;
    }
    try {
      const found = await backend.searchConversations(clean);
      if (searchQuery.trim() === clean) {
        searchResults = found;
        renderHistory();
      }
    } catch {
      // keep existing view on transient error
    }
  };

  searchInput.addEventListener('input', () => {
    searchQuery = searchInput.value;
    if (searchTimer) clearTimeout(searchTimer);
    if (!searchQuery.trim()) {
      searchResults = null;
      renderHistory();
      return;
    }
    searchTimer = setTimeout(() => void runSearch(searchQuery), 140);
  });

  function renderHistory(): void {
    const s = store.get();
    const items = searchResults !== null ? searchResults : s.conversations;
    historyList.replaceChildren();

    if (!items.length) {
      const emptyMsg = searchQuery.trim() ? 'No matching chats.' : 'No saved chats yet.';
      const emptyEl = h('div', { class: 'history-empty' }, h('p', { class: 'history-empty-text' }, emptyMsg));
      historyList.append(emptyEl);
      return;
    }

    const now = new Date();
    const grouped = new Map<DateBucket, ConversationSummary[]>();
    for (const c of items) {
      const bucket = classifyBucket(c, now);
      const arr = grouped.get(bucket) ?? [];
      arr.push(c);
      grouped.set(bucket, arr);
    }

    let renderedIndex = 0;
    const totalCount = items.length;

    for (const bucket of BUCKET_ORDER) {
      const list = grouped.get(bucket);
      if (!list || !list.length) continue;

      historyList.append(h('div', { class: 'history-group-label' }, bucket));
      for (const c of list) {
        renderedIndex++;
        const flipUp = totalCount >= 3 && renderedIndex === totalCount;
        const isActive = c.id === s.activeConversationId && s.view === 'chat';
        const isRenaming = renamingId === c.id;
        const isMenuOpen = openMenuId === c.id;
        const isConfirming = confirmDeleteId === c.id;

        const row = h('div', {
          class: `history-row${isActive ? ' is-active' : ''}${c.isPinned ? ' is-pinned' : ''}`,
          role: 'listitem',
          'data-conv-id': c.id,
        });

        if (isRenaming) {
          const editInput = h('input', {
            class: 'history-rename-input',
            type: 'text',
            value: c.title,
            'aria-label': 'Rename conversation',
          });
          let committed = false;
          const commitRename = async () => {
            if (committed) return;
            committed = true;
            const nextTitle = editInput.value.trim();
            renamingId = null;
            if (nextTitle && nextTitle !== c.title) {
              const res = await backend.renameConversation(c.id, nextTitle).catch(() => null);
              if (!res?.ok) toast(res?.message ?? 'Could not rename chat.', 'error');
            }
            renderHistory();
          };
          editInput.addEventListener('keydown', (e) => {
            e.stopPropagation();
            if (e.key === 'Enter') {
              e.preventDefault();
              void commitRename();
            } else if (e.key === 'Escape') {
              e.preventDefault();
              committed = true;
              renamingId = null;
              renderHistory();
            }
          });
          editInput.addEventListener('blur', () => void commitRename());
          editInput.addEventListener('click', (e) => e.stopPropagation());
          row.append(editInput);
          setTimeout(() => {
            editInput.focus();
            editInput.select();
          }, 0);
        } else {
          const selectBtn = h(
            'button',
            {
              class: 'history-select',
              type: 'button',
              title: `${c.title}${c.lastMessageAt ? ` Â· ${formatShortTime(c.lastMessageAt)}` : ''}`,
            },
            h(
              'span',
              { class: 'history-title-line' },
              c.isPinned ? h('span', { class: 'history-pin-mark', 'aria-label': 'Pinned' }, icon('pin', 'size-3')) : null,
              h('span', { class: 'history-title' }, c.title),
            ),
            c.matchExcerpt
              ? h('span', { class: 'history-excerpt' }, c.matchExcerpt)
              : h('span', { class: 'history-time' }, formatShortTime(c.lastMessageAt || c.updatedAt)),
          );
          selectBtn.addEventListener('click', async () => {
            closeMenus();
            setHistoryDrawerOpen(false);
            const res = await backend.getConversation(c.id).catch(() => null);
            if (!res?.ok) {
              const msg = res?.message ?? 'Could not open conversation.';
              toast(msg, 'error');
              // Drop stale/ghost entries so the sidebar list stays consistent:
              // every remaining entry is openable.
              if (c.id) {
                store.set({
                  conversations: store
                    .get()
                    .conversations.filter((x) => x.id !== c.id),
                });
                renderHistory();
              }
              return;
            }
          });

          const moreBtn = h(
            'button',
            {
              class: 'history-more-btn',
              type: 'button',
              'aria-label': `Conversation actions for ${c.title}`,
              'aria-haspopup': 'menu',
              'aria-expanded': String(isMenuOpen),
              title: 'More actions',
            },
            icon('moreHorizontal', 'size-3.5'),
          );
          moreBtn.addEventListener('click', (e) => {
            e.stopPropagation();
            confirmDeleteId = null;
            openMenuId = openMenuId === c.id ? null : c.id;
            renderHistory();
          });

          row.append(selectBtn, moreBtn);

          if (isMenuOpen) {
            const menu = h('div', {
              class: `history-menu${flipUp ? ' is-up' : ''}`,
              role: 'menu',
              'aria-label': `Actions for ${c.title}`,
            });
            menu.addEventListener('click', (e) => e.stopPropagation());
            menu.addEventListener('keydown', (e) => {
              const menuItems = [...menu.querySelectorAll<HTMLButtonElement>('button[role="menuitem"]')];
              if (!menuItems.length) return;
              const idx = menuItems.indexOf(document.activeElement as HTMLButtonElement);
              if (e.key === 'ArrowDown') {
                e.preventDefault();
                menuItems[(idx + 1) % menuItems.length].focus();
              } else if (e.key === 'ArrowUp') {
                e.preventDefault();
                menuItems[(idx - 1 + menuItems.length) % menuItems.length].focus();
              } else if (e.key === 'Home') {
                e.preventDefault();
                menuItems[0].focus();
              } else if (e.key === 'End') {
                e.preventDefault();
                menuItems[menuItems.length - 1].focus();
              } else if (e.key === 'Escape') {
                e.preventDefault();
                e.stopPropagation();
                closeMenus(c.id);
              }
            });

            if (isConfirming) {
              const btnConfirmDel = h(
                'button',
                {
                  class: 'history-menu-item is-danger',
                  type: 'button',
                  role: 'menuitem',
                  'data-menu-action': 'confirm-delete',
                },
                icon('trash', 'size-3.5'),
                'Confirm delete',
              );
              btnConfirmDel.addEventListener('click', async () => {
                openMenuId = null;
                confirmDeleteId = null;
                const res = await backend.deleteConversation(c.id).catch(() => null);
                if (!res?.ok) toast(res?.message ?? 'Could not delete chat.', 'error');
                else if (searchQuery.trim()) void runSearch(searchQuery);
              });
              const btnCancelDel = h(
                'button',
                { class: 'history-menu-item', type: 'button', role: 'menuitem' },
                icon('close', 'size-3.5'),
                'Cancel',
              );
              btnCancelDel.addEventListener('click', () => {
                confirmDeleteId = null;
                renderHistory();
              });
              menu.append(btnConfirmDel, btnCancelDel);
            } else {
              const btnRename = h(
                'button',
                { class: 'history-menu-item', type: 'button', role: 'menuitem', 'data-menu-action': 'rename' },
                icon('edit', 'size-3.5'),
                'Rename',
              );
              btnRename.addEventListener('click', () => {
                openMenuId = null;
                renamingId = c.id;
                renderHistory();
              });

              const btnPin = h(
                'button',
                { class: 'history-menu-item', type: 'button', role: 'menuitem', 'data-menu-action': 'pin' },
                icon('pin', 'size-3.5'),
                c.isPinned ? 'Unpin' : 'Pin',
              );
              btnPin.addEventListener('click', async () => {
                openMenuId = null;
                const res = await backend.pinConversation(c.id, !c.isPinned).catch(() => null);
                if (!res?.ok) toast(res?.message ?? 'Could not update pin.', 'error');
                else if (searchQuery.trim()) void runSearch(searchQuery);
              });

              const btnDel = h(
                'button',
                {
                  class: 'history-menu-item is-danger',
                  type: 'button',
                  role: 'menuitem',
                  'data-menu-action': 'delete',
                },
                icon('trash', 'size-3.5'),
                'Delete',
              );
              btnDel.addEventListener('click', () => {
                confirmDeleteId = c.id;
                renderHistory();
              });

              menu.append(btnRename, btnPin, btnDel);
            }
            row.append(menu);
            setTimeout(() => {
              menu.querySelector<HTMLButtonElement>('button[role="menuitem"]')?.focus();
            }, 0);
          }
        }

        historyList.append(row);
      }
    }
  }

  const historySection = h(
    'section',
    { class: 'rail-history', 'aria-label': 'Chat history' },
    historyDrawerHead,
    searchWrap,
    historyList,
  );

  // --- Controls menu (preserved single authoritative home for hardware/display/settings controls) ---
  const voiceStatusPill = h('span', { class: 'rail-voice-pill', 'aria-hidden': 'true' }, 'ON');
  const btnVoice = h(
    'button',
    {
      class: 'rail-item rail-util rail-voice-toggle is-on',
      type: 'button',
      'data-action': 'toggle-voice-assistant',
      role: 'switch',
      'aria-checked': 'true',
      'aria-label': 'Voice Assistant',
      title: 'Voice Assistant is ON " click to disable microphone listening and spoken TTS replies',
    },
    h('span', { class: 'rail-icon' }, icon('wave', 'size-4')),
    h('span', { class: 'rail-label' }, 'Voice Assistant'),
    voiceStatusPill,
  );
  let voiceBusy = false;
  btnVoice.addEventListener('click', async () => {
    if (voiceBusy) return;
    voiceBusy = true;
    const want = !store.get().voiceEnabled;
    try {
      const res = await withBusy(btnVoice, () => backend.setVoiceEnabled(want), { silentOk: true });
      if (res?.ok) {
        store.set({ voiceEnabled: res.enabled });
      }
    } finally {
      voiceBusy = false;
    }
  });

  const btnMic = h(
    'button',
    { class: 'rail-item rail-util btn-mic', type: 'button', 'aria-pressed': 'false' },
    h('span', { class: 'rail-icon' }, icon('mic', 'size-4')),
    h('span', { class: 'rail-label' }, 'Mic on'),
  );
  btnMic.addEventListener('click', async () => {
    if (!store.get().voiceEnabled) return;
    const want = !store.get().micMuted;
    store.set({ micBusy: true });
    const res = await withBusy(btnMic, () => backend.setMicMuted(want), { silentOk: true });
    store.set({ micBusy: false, ...(res ? { micMuted: res.muted } : {}) });
  });

  const speaker = h('select', { class: 'rail-select select', 'aria-label': 'Audio output device' });
  speaker.addEventListener('change', async () => {
    const prev = store.get().selectedSpeaker;
    const res = await backend.setSpeaker(speaker.value).catch(() => null);
    if (res?.ok) store.set({ selectedSpeaker: speaker.value });
    else {
      speaker.value = prev;
      toast(res?.message ?? 'Could not change output device.', 'error');
    }
  });
  const speakerRow = h(
    'div',
    { class: 'rail-field', title: 'Audio output device' },
    h('span', { class: 'rail-icon', 'aria-hidden': 'true' }, icon('speaker', 'size-4')),
    speaker,
  );

  const placement = h(
    'select',
    { class: 'rail-select select', 'aria-label': 'Avatar placement' },
    h('option', { value: 'center' }, 'Center panel'),
    h('option', { value: 'floating' }, 'Floating window'),
  );
  placement.addEventListener('change', async () => {
    const want = placement.value as Placement;
    const res = await backend.setPlacement(want).catch(() => null);
    if (res?.ok) store.set({ placement: want });
    else {
      placement.value = store.get().placement;
      toast(res?.message ?? 'Could not move the avatar.', 'error');
    }
  });
  const placementRow = h(
    'div',
    { class: 'rail-field', title: 'Avatar placement' },
    h('span', { class: 'rail-icon', 'aria-hidden': 'true' }, icon('floatWin', 'size-4')),
    placement,
  );

  const btnSettings = h(
    'button',
    { class: 'rail-item rail-util', type: 'button', 'aria-label': 'Open settings', title: 'Settings (Ctrl+,)' },
    h('span', { class: 'rail-icon' }, icon('settings', 'size-4')),
    h('span', { class: 'rail-label' }, 'Settings'),
  );
  btnSettings.addEventListener('click', () => {
    setHistoryDrawerOpen(false);
    onOpenSettings();
  });

  const foot = h(
    'div',
    { class: 'rail-foot', role: 'group', 'aria-label': 'Controls' },
    h('span', { class: 'rail-section-label' }, 'Controls'),
    btnVoice,
    btnMic,
    speakerRow,
    placementRow,
    btnSettings,
  );

  let lastSpeakers = '';
  store.subscribe((s, prev) => {
    btnHome.classList.toggle('is-active', s.view === 'home');
    btnHome.setAttribute('aria-current', s.view === 'home' ? 'page' : 'false');

    const voiceOn = s.voiceEnabled !== false;
    btnVoice.classList.toggle('is-on', voiceOn);
    btnVoice.classList.toggle('is-off', !voiceOn);
    btnVoice.setAttribute('aria-checked', String(voiceOn));
    btnVoice.title = voiceOn
      ? 'Voice Assistant is ON " click to disable microphone listening and spoken TTS replies'
      : 'Voice Assistant is OFF " click to enable microphone listening and spoken TTS replies';
    voiceStatusPill.textContent = voiceOn ? 'ON' : 'OFF';

    const micIcon = btnMic.querySelector('.rail-icon');
    const micLbl = btnMic.querySelector('.rail-label');
    if (micIcon) micIcon.replaceChildren(icon(!voiceOn || s.micMuted ? 'micOff' : 'mic', 'size-4'));
    if (micLbl) micLbl.textContent = !voiceOn ? 'Mic unavailable' : s.micMuted ? 'Mic off' : 'Mic on';
    btnMic.disabled = !voiceOn;
    btnMic.classList.toggle('is-unavailable', !voiceOn);
    btnMic.classList.toggle('is-muted', voiceOn && s.micMuted);
    btnMic.classList.toggle('is-off', !voiceOn || s.micMuted);
    btnMic.setAttribute('aria-pressed', String(voiceOn && s.micMuted));
    btnMic.title = !voiceOn
      ? 'Microphone unavailable while Voice Assistant is off'
      : s.micMuted
        ? 'Unmute microphone'
        : 'Mute microphone';

    const spkKey = s.speakers.join('\0');
    if (spkKey !== lastSpeakers) {
      lastSpeakers = spkKey;
      speaker.replaceChildren(...s.speakers.map((name) => h('option', { value: name }, name)));
    }
    speaker.value = s.selectedSpeaker;
    placement.value = s.placement;

    if (
      s.conversations !== prev.conversations ||
      s.activeConversationId !== prev.activeConversationId ||
      s.view !== prev.view ||
      s === prev
    ) {
      if (searchQuery.trim() && s.conversations !== prev.conversations) {
        void runSearch(searchQuery);
      } else {
        renderHistory();
      }
    }
  });

  const railEl = h(
    'aside',
    { class: 'sidebar-rail', 'aria-label': 'Sidebar navigation' },
    brand,
    navGroup,
    historyBackdrop,
    historySection,
    foot,
  );
  return railEl;
}

