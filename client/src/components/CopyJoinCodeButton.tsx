import { useEffect, useId, useState } from 'react';
import { copyText } from '../utils/clipboard';

const COPIED_LABEL_MS = 1500;

type CopyState = 'idle' | 'copied' | 'failed';

/**
 * "Copy Join Code" button. The label reads "Copied!" for 1.5 seconds after a copy.
 * A polite live region announces the result, because a screen reader does not reliably
 * read out a label change on the focused button.
 */
export default function CopyJoinCodeButton({ joinCode }: { joinCode: string }) {
  const [state, setState] = useState<CopyState>('idle');
  const statusId = useId();

  useEffect(() => {
    if (state !== 'copied') return;
    const timerId = window.setTimeout(() => setState('idle'), COPIED_LABEL_MS);
    return () => window.clearTimeout(timerId);
  }, [state]);

  async function copy() {
    try {
      await copyText(joinCode);
      setState('copied');
    } catch (error) {
      console.error('Failed to copy the join code', error);
      setState('failed');
    }
  }

  return (
    <span className="game-copy-join-code">
      <button
        type="button"
        className="game-room-copy-code"
        aria-describedby={statusId}
        disabled={!joinCode}
        onClick={() => void copy()}
      >
        {state === 'copied' ? 'Copied!' : 'Copy Join Code'}
      </button>
      {/* Always rendered, so screen readers are already watching it when it changes. */}
      <span
        id={statusId}
        className={state === 'failed' ? 'game-copy-join-code-status failed' : 'game-copy-join-code-status'}
        role="status"
        aria-live="polite"
      >
        {state === 'copied'
          ? `Join code ${joinCode} copied to the clipboard.`
          : state === 'failed'
            ? 'Could not copy. Select the code and copy it manually.'
            : ''}
      </span>
    </span>
  );
}
