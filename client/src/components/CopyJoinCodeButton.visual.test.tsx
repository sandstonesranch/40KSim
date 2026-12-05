import { test, expect } from 'vitest';
import { render } from 'vitest-browser-react';
import { takeSnapshot } from '@uiverify/vitest';
import CopyJoinCodeButton from '../components/CopyJoinCodeButton';

test('copy join code button - idle', async () => {
  await render(<CopyJoinCodeButton joinCode="A1B2-C3D4" />);
  await takeSnapshot('idle');
  const button = document.querySelector('.game-room-copy-code');
  expect(button?.textContent?.trim()).toBe('Copy Join Code');
});

test('copy join code button - copied state', async () => {
  await render(<CopyJoinCodeButton joinCode="A1B2-C3D4" />);
  const button = document.querySelector<HTMLButtonElement>('.game-room-copy-code');
  if (!button) throw new Error('copy button not found');
  button.click();
  await expect.element(button).toHaveTextContent('Copied!');
  await takeSnapshot('copied');
});