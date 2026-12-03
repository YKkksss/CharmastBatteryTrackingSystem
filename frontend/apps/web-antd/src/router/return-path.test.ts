import { describe, expect, it } from 'vitest';

import { safeReturnPath } from './return-path';

const home = '/dashboard/workspace';

describe('safeReturnPath', () => {
  it('restores an internal route with its search and anchor', () => {
    expect(safeReturnPath('/dashboard/workspace?brand=alpha#details', home)).toBe(
      '/dashboard/workspace?brand=alpha#details',
    );
  });

  it.each([
    undefined,
    ['/dashboard/workspace'],
    'https://external.example',
    '//external.example',
    '/%2fexternal.example',
    '/%5cexternal.example',
    '/\\external.example',
    '/auth/login?redirect=/dashboard',
    '/a/../AUTH/login',
    '/%61uth/login',
    '/broken%',
    '/path\nname',
  ])('rejects invalid or circular return targets: %j', (value) => {
    expect(safeReturnPath(value, home)).toBe(home);
  });
});
