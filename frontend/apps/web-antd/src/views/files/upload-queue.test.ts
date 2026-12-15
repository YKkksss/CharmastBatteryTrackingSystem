import type { UploadSession } from '#/api/core/files';

import { beforeEach, describe, expect, it, vi } from 'vitest';

import { libraryApi } from '#/api/core/files';

import { createUploadItem, runUploadQueue } from './upload-queue';

vi.mock('#/api/core/files', () => ({
  libraryApi: {
    addVersion: vi.fn(),
    create: vi.fn(),
    getUpload: vi.fn(),
    start: vi.fn(),
    transfer: vi.fn(),
    verify: vi.fn(),
  },
}));

vi.mock('#/api/request', () => ({
  getApiErrorCode: (error: { response?: { data?: { code?: string } } }) =>
    error.response?.data?.code,
  getApiMessage: (error: Error, fallback: string) => error.message || fallback,
}));

vi.mock('#/locales', () => ({ $t: (key: string) => key }));

const api = vi.mocked(libraryApi);
const sessions = new Map<string, UploadSession>();

function request(name: string, brand?: string, modelIds?: string[]) {
  const item = createUploadItem(
    new File(['sample'], name, { type: 'image/png' }),
  );
  if (!item) throw new Error('测试文件无法进入队列');
  return { brand, item, modelIds };
}

function session(id: string) {
  const record = sessions.get(id);
  if (!record) throw new Error('缺少上传会话');
  return record;
}

beforeEach(() => {
  vi.resetAllMocks();
  sessions.clear();
  api.start.mockImplementation(async (source) => {
    if (sessions.size >= 4) throw new Error('待完成的上传会话过多');
    const record: UploadSession = {
      byte_size: source.size,
      error: null,
      id: source.name,
      media_type: source.type,
      sha256: null,
      status: 'pending',
      upload_target: null,
    };
    sessions.set(record.id, record);
    return { ...record };
  });
  api.getUpload.mockImplementation(async (id) => ({ ...session(id) }));
  api.transfer.mockImplementation(async ({ id }) => {
    session(id).status = 'uploaded';
  });
  api.verify.mockImplementation(async (id) => {
    session(id).status = 'ready';
  });
  api.create.mockImplementation(async ({ upload_id }) => {
    expect(session(upload_id).status).toBe('ready');
    sessions.delete(upload_id);
    return {
      reused_blob: false,
    } as Awaited<ReturnType<typeof libraryApi.create>>;
  });
});

describe('文件库上传队列', () => {
  it('同一版本重试复用上传会话和入库键', async () => {
    const item = {
      ...request('replacement.png'),
      targetFileId: 'file-id',
      category: 'ignored',
    };
    api.addVersion
      .mockRejectedValueOnce(new Error('请求中断'))
      .mockResolvedValueOnce({
        reused_blob: false,
      } as Awaited<ReturnType<typeof libraryApi.addVersion>>);
    const signal = new AbortController().signal;
    await expect(runUploadQueue([item], signal)).resolves.toBe(0);
    await expect(runUploadQueue([item], signal)).resolves.toBe(1);
    expect(api.transfer).toHaveBeenCalledTimes(1);
    expect(api.create).not.toHaveBeenCalled();
    expect(api.addVersion.mock.calls[0]?.[1]).not.toHaveProperty('category_id');
    expect(api.addVersion.mock.calls[0]).toEqual(api.addVersion.mock.calls[1]);
  });

  it('批量上传带入分类，更改分类后重试只重新提交入库信息', async () => {
    const first = { ...request('one.png'), category: 'manual' };
    const second = { ...request('two.png'), category: 'manual' };
    const signal = new AbortController().signal;
    api.create.mockRejectedValueOnce(new Error('分类已停用'));
    expect(await runUploadQueue([first, second], signal)).toBe(1);
    expect(api.create.mock.calls.map(([body]) => body.category_id)).toEqual([
      'manual',
      'manual',
    ]);
    const failed = first.item.error ? first : second;
    failed.category = 'image';
    expect(await runUploadQueue([failed], signal)).toBe(1);
    expect(api.transfer).toHaveBeenCalledTimes(2);
    expect(api.create.mock.calls[2]?.[0].category_id).toBe('image');
    expect(api.create.mock.calls[2]?.[1]).not.toBe(
      api.create.mock.calls[0]?.[1],
    );
  });

  it('保留本地文件名，允许无标签或只填型号标签', async () => {
    const work = [
      request('untagged.png'),
      request('model.png', undefined, ['model-b']),
    ];
    await expect(
      runUploadQueue(work, new AbortController().signal),
    ).resolves.toBe(2);
    const payloads = api.create.mock.calls.map(([payload]) => payload);
    expect(payloads).toEqual(
      expect.arrayContaining([
        expect.objectContaining({
          display_name: 'untagged.png',
          model_ids: undefined,
          owner_brand_id: undefined,
        }),
        expect.objectContaining({
          display_name: 'model.png',
          model_ids: ['model-b'],
          owner_brand_id: undefined,
        }),
      ]),
    );
    expect(payloads.every((payload) => !payload.category_id)).toBe(true);
  });

  it('限制并行传输数量，并可在会话限额内连续完成六个文件', async () => {
    const work = [
      request('one.png'),
      request('two.png', 'brand-b', ['model-c']),
      request('three.png'),
      request('four.png'),
      request('five.png'),
      request('six.png'),
    ];
    const gate = Promise.withResolvers<void>();
    api.transfer.mockImplementation(async ({ id }) => {
      await gate.promise;
      session(id).status = 'uploaded';
    });
    const result = runUploadQueue(work, new AbortController().signal);

    await vi.waitFor(() => expect(api.transfer).toHaveBeenCalledTimes(2));
    expect(api.start).toHaveBeenCalledTimes(2);
    gate.resolve();

    await expect(result).resolves.toBe(6);
    expect(sessions.size).toBe(0);
    expect(api.create.mock.calls.map(([payload]) => payload)).toContainEqual(
      expect.objectContaining({
        display_name: 'two.png',
        model_ids: ['model-c'],
        owner_brand_id: 'brand-b',
        upload_id: 'two.png',
      }),
    );
    expect(work.every(({ item }) => item.stage === 'saved')).toBe(true);
  });

  it('传输失败不阻断其他文件，重试沿用该文件的上传会话', async () => {
    const first = request('first.png');
    const second = request('second.png');
    api.transfer.mockRejectedValueOnce(new Error('传输中断'));
    const signal = new AbortController().signal;

    await expect(runUploadQueue([first, second], signal)).resolves.toBe(1);
    expect(first.item.error).toBe('传输中断');
    expect(second.item.stage).toBe('saved');

    await expect(runUploadQueue([first], signal)).resolves.toBe(1);
    expect(api.start).toHaveBeenCalledTimes(2);
    expect(first.item.stage).toBe('saved');
  });

  it('重复文件等待选择时保留校验结果，确定版本后只重试入库', async () => {
    const work = request('duplicate.png');
    api.create.mockRejectedValueOnce({
      message: '请确认复用版本',
      response: {
        data: {
          code: 'FILE_DUPLICATE_AMBIGUOUS',
          details: {
            candidates: [
              {
                display_name: '既有文件',
                file_version_id: 'existing-version',
                original_filename: 'original.png',
                version_no: 1,
              },
            ],
          },
        },
      },
    });
    const signal = new AbortController().signal;
    await expect(runUploadQueue([work], signal)).resolves.toBe(0);
    expect(work.item.stage).toBe('ready');
    expect(work.item.reuseOptions.map((option) => option.value)).toEqual([
      'existing-version',
    ]);

    work.item.reuseVersion = 'existing-version';
    await expect(runUploadQueue([work], signal)).resolves.toBe(1);
    expect(api.transfer).toHaveBeenCalledTimes(1);
    expect(api.create).toHaveBeenLastCalledWith(
      expect.objectContaining({ reuse_file_version_id: 'existing-version' }),
      expect.any(String),
      signal,
    );
  });

  it('中途停止后不会开始队列中尚未处理的文件', async () => {
    const work = [request('one.png'), request('two.png'), request('three.png')];
    const controller = new AbortController();
    api.transfer.mockImplementation(
      async (_session, _file, _progress, signal) => {
        await new Promise<void>((_resolve, reject) => {
          signal.addEventListener('abort', () => reject(signal.reason), {
            once: true,
          });
        });
      },
    );
    const result = runUploadQueue(work, controller.signal);
    await vi.waitFor(() => expect(api.transfer).toHaveBeenCalledTimes(2));
    controller.abort();
    await expect(result).resolves.toBe(0);
    expect(api.start).toHaveBeenCalledTimes(2);
    expect(api.create).not.toHaveBeenCalled();
    expect(
      work.every(({ item }) => item.stage === 'waiting' && !item.error),
    ).toBe(true);
  });
});
