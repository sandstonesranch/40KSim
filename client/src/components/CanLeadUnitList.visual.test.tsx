import { test, expect, vi } from 'vitest';
import { render } from 'vitest-browser-react';
import { takeSnapshot } from '@uiverify/vitest';
import CanLeadUnitList from './CanLeadUnitList';

test('selecting a leadable unit requests its datasheet by unit ID', async () => {
  const onSelectUnit = vi.fn();
  await render(
    <CanLeadUnitList
      units={[{ id: 'intercessors-id', name: 'Intercessor Squad' }]}
      onSelectUnit={onSelectUnit}
    />,
  );
  await takeSnapshot('leadable-units');

  const unitButton = document.querySelector<HTMLButtonElement>('[data-unit-id="intercessors-id"]');
  expect(unitButton).not.toBeNull();
  unitButton?.click();

  expect(onSelectUnit).toHaveBeenCalledWith('intercessors-id');
});
