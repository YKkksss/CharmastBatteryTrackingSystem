import { h, onDeactivated, onScopeDispose, ref } from 'vue';

import { Button, Modal, theme } from 'ant-design-vue';

import { $t } from '#/locales';

interface DialogDismissOptions {
  close: () => void | Promise<unknown>;
  isBusy?: () => boolean;
  isDirty: () => boolean;
  save?: () => void | Promise<unknown>;
  saveText?: () => string;
}

export function useDialogDismiss(options: DialogDismissOptions) {
  const { token } = theme.useToken();
  const saving = ref(false);
  let prompt: ReturnType<typeof Modal.confirm> | undefined;

  function destroyPrompt() {
    const current = prompt;
    prompt = undefined;
    current?.destroy();
  }

  onDeactivated(destroyPrompt);
  onScopeDispose(destroyPrompt);

  function discard() {
    if (saving.value || options.isBusy?.()) return;
    destroyPrompt();
    return options.close();
  }

  async function saveAndExit() {
    if (!prompt || saving.value || options.isBusy?.()) return;
    const current = prompt;
    saving.value = true;
    current.update({ keyboard: false, maskClosable: false });
    try {
      await options.save?.();
    } finally {
      if (prompt === current) destroyPrompt();
      saving.value = false;
    }
  }

  return function dismiss() {
    if (prompt || saving.value || options.isBusy?.()) return;
    if (!options.isDirty()) {
      void options.close();
      return;
    }

    const saveText = options.saveText?.();
    const current = Modal.confirm({
      centered: true,
      content: saveText
        ? $t('dialog-dismiss.actionHint', { action: saveText })
        : $t(
            options.save
              ? 'dialog-dismiss.saveHint'
              : 'dialog-dismiss.discardHint',
          ),
      maskClosable: true,
      onCancel: () => {
        if (prompt === current) prompt = undefined;
      },
      title: $t('dialog-dismiss.title'),
      width: 440,
      zIndex: token.value.zIndexPopupBase + 100,
      footer: () =>
        h('div', { class: 'mt-4 flex flex-wrap justify-end gap-2' }, [
          h(Button, { disabled: saving.value, onClick: destroyPrompt }, () =>
            $t('dialog-dismiss.keepEditing'),
          ),
          h(
            Button,
            { danger: true, disabled: saving.value, onClick: discard },
            () => $t('dialog-dismiss.discard'),
          ),
          options.save
            ? h(
                Button,
                {
                  type: 'primary',
                  loading: saving.value,
                  onClick: saveAndExit,
                },
                () => saveText ?? $t('dialog-dismiss.save'),
              )
            : null,
        ]),
    });
    prompt = current;
  };
}
