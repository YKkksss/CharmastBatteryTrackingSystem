import type { ScanPageLayout } from '#/api/core/brand-page-template';

import { createApp, h, nextTick, shallowRef } from 'vue';
import { expect, it, vi } from 'vitest';

import ScanPageLayoutFields from './scan-page-layout-fields.vue';

vi.mock('#/locales', () => ({ $t: (key: string) => key }));
vi.mock('#/composables/use-staff-permissions', () => ({
  useStaffPermissions: () => ({ allowsPage: () => true, allows: () => true }),
}));
vi.mock('#/api/core/files', () => ({ attachmentContentUrl: () => '#' }));
vi.mock('#/views/files/upload-dialog.vue', () => ({ default: {} }));
vi.mock('./external-attachment-dialog.vue', () => ({ default: {} }));
vi.mock('./attachment-library-picker.vue', () => ({
  default: {
    props: ['brandId'],
    emits: ['select'],
    template: `<button id="pick" @click="$emit('select', {id:'file',display_name:'Report'}, {id:'version',grant_id:'grant',media_type:'application/pdf',original_filename:'report.pdf'})">{{brandId}}</button>`,
  },
}));

it('品牌模板的合规文件栏目从本品牌文件库添加报告，并可编辑及移除', async () => {
  const draft = shallowRef<ScanPageLayout>({});
  const container = document.createElement('div');
  const app = createApp({
    render: () => h(ScanPageLayoutFields, {
      brandId: 'sample-brand',
      useBrandWebsite: true,
      hideTitles: true,
      sections: ['declaration', 'reports'].map((key) => ({
        key, number: '11', label: key, groups: [], fields: [], attachments: [],
      })),
      modelValue: draft.value,
      'onUpdate:modelValue': (value) => { draft.value = value; },
    }),
  });
  document.body.append(container);
  try {
    app.mount(container);
    await nextTick();
    const buttons = (label: string) => [...container.querySelectorAll('button')]
      .filter((button) => button.textContent?.includes(label));
    expect(buttons('content-editor.addAttachment')).toHaveLength(2);
    buttons('content-editor.addAttachment')[1]!.click();
    await vi.waitFor(() => expect(document.querySelector('#pick')?.textContent).toBe('sample-brand'));
    document.querySelector<HTMLButtonElement>('#pick')!.click();
    await nextTick();
    expect(draft.value.default_attachments?.[0]).toMatchObject({
      role: 'report', grant_id: 'grant', file_version_id: 'version',
    });
    const name = container.querySelector<HTMLInputElement>('[data-content-field] input')!;
    name.value = 'Custom report';
    name.dispatchEvent(new Event('input'));
    await nextTick();
    expect(draft.value.default_attachments?.[0]?.display_name).toBe('Custom report');
    buttons('content-editor.remove')[0]!.click();
    expect(draft.value.default_attachments).toEqual([]);
  } finally {
    app.unmount();
    container.remove();
  }
});
