/**
 * Copy text to the clipboard.
 *
 * Uses the Clipboard API where it is available. It is missing in older browsers and on
 * pages served over plain http from another machine (not a secure context), and can be
 * refused by permissions; in those cases this falls back to selecting the text in a
 * hidden <textarea> and running the legacy copy command. Rejects if both fail.
 */
export async function copyText(text: string): Promise<void> {
  if (window.isSecureContext && navigator.clipboard?.writeText) {
    try {
      await navigator.clipboard.writeText(text);
      return;
    } catch {
      // Refused (for example, the page is not focused): try the fallback below.
    }
  }
  if (!copyWithTextarea(text)) {
    throw new Error('The browser did not allow copying to the clipboard.');
  }
}

function copyWithTextarea(text: string): boolean {
  const textarea = document.createElement('textarea');
  textarea.value = text;
  // Keep it out of sight and out of the layout, but selectable. readOnly stops the
  // on-screen keyboard opening on phones.
  textarea.setAttribute('readonly', '');
  textarea.setAttribute('aria-hidden', 'true');
  textarea.style.position = 'fixed';
  textarea.style.top = '0';
  textarea.style.left = '0';
  textarea.style.width = '1px';
  textarea.style.height = '1px';
  textarea.style.opacity = '0';
  textarea.style.pointerEvents = 'none';

  // Selecting the textarea moves focus; give it back to the button afterwards.
  const previouslyFocused = document.activeElement instanceof HTMLElement ? document.activeElement : null;
  document.body.appendChild(textarea);
  textarea.select();
  textarea.setSelectionRange(0, text.length);
  let copied = false;
  try {
    // Deprecated, but it is the only option where the Clipboard API is unavailable.
    copied = document.execCommand('copy');
  } catch {
    copied = false;
  } finally {
    document.body.removeChild(textarea);
    previouslyFocused?.focus();
  }
  return copied;
}
