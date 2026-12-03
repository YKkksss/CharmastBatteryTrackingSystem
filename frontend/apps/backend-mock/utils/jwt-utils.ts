import type { H3Event } from 'h3';

import { randomBytes } from 'node:crypto';

import { getHeader } from 'h3';
import jwt from 'jsonwebtoken';

import { localUser } from './mock-data';

const accessKey = randomBytes(32);
const refreshKey = randomBytes(32);

export function generateAccessToken() {
  return jwt.sign({ sub: localUser.username }, accessKey, { expiresIn: '1h' });
}

export function generateRefreshToken() {
  return jwt.sign({ sub: localUser.username }, refreshKey, { expiresIn: '1d' });
}

function verifyUser(token: string, key: Buffer) {
  try {
    const payload = jwt.verify(token, key, { algorithms: ['HS256'] });
    return typeof payload === 'object' && payload.sub === localUser.username
      ? localUser
      : null;
  } catch {
    return null;
  }
}

export function verifyAccessToken(event: H3Event) {
  const header = getHeader(event, 'authorization');
  return header?.startsWith('Bearer ') ? verifyUser(header.slice(7), accessKey) : null;
}

export function verifyRefreshToken(token: string) {
  return verifyUser(token, refreshKey);
}
