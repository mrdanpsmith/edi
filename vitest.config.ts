// Test configuration. Vitest reads this file in preference to vite.config.ts,
// and merges the build config in below so tests resolve modules exactly as the
// build does.
//
// It is a separate file so that `vite build` never loads test code, whatever
// the frontend stages of Dockerfile and Dockerfile.pyzip copy.
import { defineConfig, mergeConfig } from 'vitest/config'
import { playwright } from '@vitest/browser-playwright'
import viteConfig from './vite.config.ts'
import { browserCommands } from './frontend/tests/support/commands.ts'

const TEST_EXCLUDE = ['**/node_modules/**', '**/.cache/**', '**/.npm/**', '**/dist/**', '**/dist-app/**', '**/build/**', '**/coverage-py/**']

export default mergeConfig(
  viteConfig,
  defineConfig({
    test: {
      exclude: TEST_EXCLUDE,
      // Two projects (see docs/development.md, "Browser tests"):
      //   unit    -- frontend/**/*.test.ts in jsdom: fast, no layout.
      //   browser -- frontend/tests/browser/*.browser.test.ts in headless Chromium via
      //              Playwright: real layout and trusted input, no Python.
      // `npm test` and `npm run coverage` run only `unit`; `npm run test:browser`
      // runs `browser`.
      projects: [
        {
          extends: true,
          test: {
            name: 'unit',
            environment: 'jsdom',
            setupFiles: ['./frontend/tests/unit-setup.ts'],
            exclude: [...TEST_EXCLUDE, 'frontend/tests/browser/**'],
          },
        },
        {
          extends: true,
          test: {
            name: 'browser',
            include: ['frontend/tests/browser/**/*.browser.test.ts'],
            // Installs window.bridge before any test file (and so before
            // frontend/shell/bridge.ts) loads; see frontend/tests/support/fake-bridge.ts.
            setupFiles: ['./frontend/tests/support/fake-bridge.ts'],
            browser: {
              enabled: true,
              headless: true,
              provider: playwright(),
              // Roughly the shell's default window, not Vitest's phone-sized one.
              viewport: { width: 1280, height: 900 },
              instances: [{ browser: 'chromium' }],
              screenshotFailures: true,
              commands: browserCommands,
            },
          },
        },
      ],
      coverage: {
        provider: 'v8',
        // 'html' is the browsable report the CI job ships as an artifact; the
        // rest are machine-readable (cobertura feeds the badges branch, lcov is
        // for editors/IDEs). The text one is what the run summary tails.
        reporter: ['text', 'lcov', 'cobertura', 'html'],
        // There is no coverage.all in v4: the v8 provider globs include after a
        // full run and reports whatever it never loaded, so a module no test
        // imports lands at 0% instead of quietly leaving the denominator. So a
        // single-file re-run skips it (cleanOnRerun), and "npm run coverage" is
        // the report that counts. Test files leave the report by their own rule
        // (Vitest 4's coverage.exclude default is empty); frontend/tests/ is
        // excluded here because its helpers and harness are test code without
        // a test-file name.
        include: ['frontend/**'],
        exclude: ['frontend/tests/**'],
      },
    },
  }),
)
