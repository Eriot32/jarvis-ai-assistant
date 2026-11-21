import { h, icon } from '../dom';
import type { Backend } from '../types';
import { withBusy } from './toast';

/**
 * Three compact glass quick-action cards on the Home screen (References 2, 3 & 4).
 * Every card maps directly to a real, existing backend method.
 */
export function createQuickCards(backend: Backend): HTMLElement {
  const makeCard = (
    iconName: string,
    title: string,
    desc: string,
    actionLabel: string,
    ariaActionLabel: string,
    onAction: (btn: HTMLButtonElement) => void,
  ) => {
    const btn = h(
      'button',
      {
        class: 'qcard-btn',
        type: 'button',
        'aria-label': ariaActionLabel,
      },
      actionLabel,
    );
    btn.addEventListener('click', (e) => {
      e.stopPropagation();
      onAction(btn);
    });

    const card = h(
      'article',
      { class: 'qcard quick-card' },
      h(
        'div',
        { class: 'qcard-head' },
        h('span', { class: 'qcard-icon', 'aria-hidden': 'true' }, icon(iconName, 'size-4')),
        btn,
      ),
      h('h3', { class: 'qcard-title' }, title),
      h('p', { class: 'qcard-desc' }, desc),
    );
    return card;
  };

  const cardMic = makeCard(
    'wave',
    'Microphone Check',
    'Verify your active input hardware and ambient room levels.',
    'Run test',
    'Run microphone test',
    (btn) => void withBusy(btn, () => backend.testMicrophone()),
  );

  const cardVoice = makeCard(
    'speaker',
    'Voice Output',
    'Play a synthesized greeting on the selected audio output.',
    'Test voice',
    'Test voice output',
    (btn) => void withBusy(btn, () => backend.testVoice(), { silentOk: true }),
  );

  const cardScan = makeCard(
    'apps',
    'Scan My Apps',
    'Refresh the desktop catalog so Jarvis can launch apps by name.',
    'Scan apps',
    'Scan installed apps',
    (btn) => void withBusy(btn, () => backend.scanApps()),
  );

  return h('section', { class: 'quick-cards', 'aria-label': 'Quick actions' }, cardMic, cardVoice, cardScan);
}
