import { test, expect } from 'vitest';
import { render } from 'vitest-browser-react';
import { takeSnapshot } from '@uiverify/vitest';
import RulesText from './RulesText';

test('rules text - closed', async () => {
  await render(<RulesText type="stratagem" name="Test Stratagem" faction="Space Marines" />);
  await takeSnapshot('closed');
  const summary = document.querySelector('details summary');
  expect(summary?.textContent?.trim()).toBe('Read Rules Text');
});

test('rules text - open shows loading or content', async () => {
  await render(<RulesText type="ability" name="Test Ability" faction="Orks" />);
  const details = document.querySelector('details');
  if (details) details.open = true;
  await takeSnapshot('open');
});