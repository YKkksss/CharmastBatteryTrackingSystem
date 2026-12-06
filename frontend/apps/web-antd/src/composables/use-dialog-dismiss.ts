import { h, onDeactivated, onScopeDispose } from 'vue';

import { SquarePen, Trash2 } from '@vben/icons';

import { Button, Modal, theme } from 'ant-design-vue';

import { $t } from '#/locales';

interface DialogDismissOptions {
  close: () => void | Promise<unknown>;
  isBusy?: () => boolean;
  isDirty: () => boolean;
}

export function useDialogDismiss(options: DialogDismissOptions) {
  const { token } = theme.useToken();
  let prompt: ReturnType<typeof Modal.confirm> | undefined;

  function destroyPrompt() {
    const current = prompt;
    prompt = undefined;
    current?.destroy();
  }

  onDeactivated(destroyPrompt);
  onScopeDispose(destroyPrompt);

  function discard() {
    if (options.isBusy?.()) return;
    destroyPrompt();
    return options.close();
  }

  return function dismiss() {
    if (prompt || options.isBusy?.()) return;
    if (!options.isDirty()) {
      void options.close();
      return;
    }

    const current = Modal.confirm({
      centered: true,
      content: $t('dialog-dismiss.discardHint'),
      maskClosable: true,
      onCancel: () => {
        if (prompt === current) prompt = undefined;
      },
      title: $t('dialog-dismiss.title'),
      width: 440,
      zIndex: token.value.zIndexPopupBase + 100,
      footer: () =>
        h('div', { class: 'mt-4 flex flex-wrap justify-end gap-2' }, [
          h(
            Button,
            {
              icon: h(SquarePen, { 'aria-hidden': 'true', class: 'size-4' }),
              onClick: destroyPrompt,
            },
            () => $t('dialog-dismiss.keepEditing'),
          ),
          h(
            Button,
            {
              danger: true,
              icon: h(Trash2, { 'aria-hidden': 'true', class: 'size-4' }),
              onClick: discard,
            },
            () => $t('dialog-dismiss.discard'),
          ),
        ]),
    });
    prompt = current;
  };
}
