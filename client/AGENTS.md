# Before changing any component, page, or styles, read the making-ui-changes skill and follow it - reuse before you create, add/update the story or capture in the same change, check the blast radius on shared components, and prove the change with a visual test.

UI Verify setup: Vitest browser mode on the Playwright provider (`vitest.config.ts`, `vitest.setup.ts`).
- Visual tests live as `*.visual.test.tsx` next to the component and are captured automatically by `@uiverify/vitest`.
- Run: `npx vitest run` (writes `./uiverify-archive`), then `npx -y uiverify@1.12.0 upload --static-dir ./uiverify-archive --project blayderunnermedia/40k-sim --exit-zero-on-changes`.
- Fonts are loaded from @fontsource packages in `vitest.setup.ts` (not the Google Fonts CDN) so captures are self-contained. If you add a font or icon font, import it in `vitest.setup.ts` too.
- If a component needs app global CSS, import it in `vitest.setup.ts`.