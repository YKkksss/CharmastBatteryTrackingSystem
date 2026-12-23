import { ref } from 'vue';
import { requestClient } from '#/api/request';

export const categories = {
  all: '全部消息',
  alert: '系统告警',
  recovery: '故障恢复',
  review: '审核通知',
  business: '业务通知',
  security: '安全通知',
} as const;

export interface Notice {
  id: string;
  topic: 'alert' | 'review' | 'result' | 'security' | 'recovery';
  category: Exclude<keyof typeof categories, 'all'>;
  incident_status: 'active' | 'recovered' | null;
  recipient_scope: 'admin' | 'personal';
  title: string;
  body: string;
  seen: boolean;
  created_at: string;
}

export interface Feed {
  total: number;
  unread: number;
  items: Notice[];
}

export const unreadCount = ref(0);
export const readVersion = ref(0);

export async function getNotifications(
  params: {
    category?: keyof typeof categories;
    page_size: number;
    page?: number;
    read_state?: 'all' | 'read' | 'unread';
    start_date?: string;
    end_date?: string;
    q?: string;
  },
  signal?: AbortSignal,
) {
  const version = readVersion.value;
  const response = await requestClient.get<Feed>('/notifications', {
    params,
    signal,
    showErrorMessage: false,
  });
  if (!signal?.aborted && version === readVersion.value)
    unreadCount.value = response.unread;
  return response;
}

export async function markRead(ids: string[] | 'all') {
  if (ids === 'all') {
    await requestClient.post('/notifications/read');
  } else if (ids.length) {
    await requestClient.post('/notifications/read-batch', { ids });
  } else return;
  readVersion.value++;
}

export function noticeTime(value: string) {
  return new Date(value).toLocaleString('sv-SE', { timeZone: 'Asia/Shanghai' });
}

export function relatedPage(item: Notice, allowsPage: (code: string) => boolean) {
  if (item.category === 'review') {
    return allowsPage('page.reviews')
      ? { path: '/manage/reviews', label: '前往审核中心' }
      : undefined;
  }
  if (item.recipient_scope === 'personal') {
    if (item.category === 'security')
      return { path: '/manage/me/security', label: '查看个人信息' };
    return;
  }
  if (allowsPage('page.settings') && item.title.includes('备份'))
    return { path: '/manage/settings?section=backups', label: '查看数据备份' };
  if (allowsPage('page.settings') && item.title.includes('飞书'))
    return { path: '/manage/settings?section=channels', label: '查看消息渠道' };
  if (allowsPage('page.files') && item.title.includes('文件库容量'))
    return { path: '/manage/files', label: '前往文件库' };
  if (allowsPage('page.members') && (item.title.includes('成员') || item.title.includes('管理员账号')))
    return { path: '/manage/team/members', label: '查看成员' };
}
