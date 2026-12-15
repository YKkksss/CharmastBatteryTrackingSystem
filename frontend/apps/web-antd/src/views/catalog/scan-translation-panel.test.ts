import type { ScanTranslations } from '#/api/core/scan-translations';

import { createApp, h, nextTick } from 'vue';

import { expect, it, vi } from 'vitest';

import { scanTranslationErrorMessage } from '#/api/core/scan-translations';

import ScanTranslationPanel from './scan-translation-panel.vue';

const { get, post, request } = vi.hoisted(() => ({
  get: vi.fn(),
  post: vi.fn(),
  request: vi.fn(),
}));

vi.mock('#/locales', () => ({ $t: (key: string) => key }));
vi.mock('#/api/request', () => ({
  getApiErrorCode: (error: { code?: string }) => error.code,
  getApiErrorDetails: (error: { details?: unknown }) => error.details,
  getApiMessage: (_error: unknown, fallback: string) => fallback,
  requestClient: { get, post, request },
}));

it('仅对指定语言翻译，重译确认后覆盖，原文和排队语言不可重复提交', async () => {
  const target = { brandId: 'brand', modelId: 'model', qrId: 'qr' };
  const state: ScanTranslations = {
    languages: [
      { done: 1, error: null, locale: 'en', status: 'source', total: 1 },
      { done: 1, error: null, locale: 'cs', status: 'ready', total: 1 },
      { done: 0, error: null, locale: 'hr', status: 'failed', total: 1 },
      { done: 0, error: null, locale: 'fr', status: 'queued', total: 1 },
    ],
    source_locale: 'en',
    source_units: { a: 'Battery' },
    units: { cs: { a: 'Baterie' } },
  };
  get.mockResolvedValue(state);
  post.mockResolvedValue(state);
  const root = document.createElement('div');
  document.body.append(root);
  const app = createApp({ render: () => h(ScanTranslationPanel, { target, version: 1 }) });
  app.mount(root);
  const buttons = (key: string, el: ParentNode = root) => [...el.querySelectorAll('button')]
    .filter((b) => b.textContent?.trim() === 'scan-translations.' + key);
  try {
    await vi.waitFor(() => expect(buttons('translate')).toHaveLength(2));
    expect(buttons('translate')[1]?.disabled).toBe(true);
    buttons('translate')[0]!.click();
    await vi.waitFor(() => expect(post.mock.calls[0]?.[1]).toEqual({ locales: ['hr'], replace: true }));
    await nextTick();
    buttons('retranslate')[0]!.click();
    await vi.waitFor(() => expect(buttons('retranslate', document)).toHaveLength(2));
    expect(post).toHaveBeenCalledTimes(1);
    buttons('retranslate', document)[1]!.click();
    await vi.waitFor(() => expect(post.mock.calls[1]?.[1]).toEqual({ locales: ['cs'], replace: true }));
  } finally {
    app.unmount();
    root.remove();
  }
});

it.each([
  ['translation_actor_missing', 'actorMissing'],
  ['translation_permission_revoked', 'permissionRevoked'],
  ['translation_target_unavailable', 'targetUnavailable'],
])('显示翻译任务停止原因 %s', (code, message) => {
  expect(scanTranslationErrorMessage(code)).toBe(
    `scan-translations.taskError.${message}`,
  );
});

it('保留冲突字段的输入，只提交用户确认保留的改动并使用最新版本', async () => {
  const target = { brandId: 'brand', modelId: 'model', qrId: 'qr' };
  const source = {
    'layout.h1': 'Page title',
    'layout.title': 'Browser title',
    'ui.close': 'Close',
  };
  const initial: ScanTranslations = {
    languages: [{ done: 2, error: null, locale: 'fr', status: 'partial', total: 3 }],
    revisions: { fr: { 'layout.title': 'r1', 'ui.close': 'r2' } },
    source_locale: 'en',
    source_units: source,
    units: { fr: { 'layout.title': 'Ancien titre', 'ui.close': 'Fermer' } },
  };
  get.mockResolvedValue(initial);
  request
    .mockRejectedValueOnce({
      code: 'SCAN_TRANSLATION_CONFLICT',
      details: {
        fields: [
          { current_revision: 'r3', current_text: 'Titre A', key: 'layout.h1' },
          { current_revision: 'r4', current_text: 'Navigateur A', key: 'layout.title' },
        ],
      },
    })
    .mockResolvedValueOnce(initial);

  const container = document.createElement('div');
  document.body.append(container);
  const app = createApp({
    render: () => h(ScanTranslationPanel, { target, version: 1 }),
  });
  app.mount(container);

  function button(key: string, root: ParentNode = document) {
    return [...root.querySelectorAll('button')].find(
      (element) =>
        element.textContent?.trim() === `scan-translations.${key}`,
    );
  }

  function textarea(key: string) {
    return document.querySelector<HTMLTextAreaElement>(
      `textarea[aria-label="scan-translations.translation · ${key}"]`,
    )!;
  }

  async function fill(key: string, value: string) {
    const input = textarea(key);
    input.value = value;
    input.dispatchEvent(new Event('input', { bubbles: true }));
    await nextTick();
  }

  try {
    await vi.waitFor(() => expect(button('proofread', container)).toBeDefined());
    button('proofread', container)!.click();
    await vi.waitFor(() => expect(textarea('layout.h1')).toBeTruthy());
    await fill('layout.h1', 'Titre B');
    await fill('layout.title', 'Navigateur B');
    await fill('ui.close', 'Fermez');
    button('save')!.click();

    await vi.waitFor(() =>
      expect(button('conflict.keepMine')).toBeDefined(),
    );
    expect(request.mock.calls[0]?.[1]?.data.expected_revisions).toEqual({
      'layout.h1': null,
      'layout.title': 'r1',
      'ui.close': 'r2',
    });
    expect(button('save')?.disabled).toBe(true);
    expect(document.body.textContent).toContain('Titre A');
    expect(textarea('layout.h1').value).toBe('Titre B');
    button('conflict.keepMine')!.click();
    await nextTick();
    expect(button('save')?.disabled).toBe(true);
    button('conflict.useLatest')!.click();
    await nextTick();
    expect(textarea('layout.title').value).toBe('Navigateur A');
    expect(button('save')?.disabled).toBe(false);
    button('save')!.click();
    await vi.waitFor(() => expect(request).toHaveBeenCalledTimes(2));
    expect(request.mock.calls[1]?.[1]?.data).toEqual({
      expected_revisions: { 'layout.h1': 'r3', 'ui.close': 'r2' },
      locale: 'fr',
      source_units: { 'layout.h1': 'Page title', 'ui.close': 'Close' },
      values: { 'layout.h1': 'Titre B', 'ui.close': 'Fermez' },
    });
  } finally {
    app.unmount();
    container.remove();
  }
});
