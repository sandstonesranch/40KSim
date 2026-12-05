import { test, expect } from 'vitest';
import { render } from 'vitest-browser-react';
import { takeSnapshot } from '@uiverify/vitest';
import { MemoryRouter } from 'react-router-dom';
import Navbar from './Navbar';

test('navbar', async () => {
  await render(
    <MemoryRouter initialEntries={['/roster']}>
      <Navbar />
    </MemoryRouter>,
  );
  await takeSnapshot('roster-route');
  expect(document.querySelector('.main-navigation')).toBeTruthy();
  expect(document.querySelectorAll('.navigation-link').length).toBe(5);
});