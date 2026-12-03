import { defineEventHandler } from 'h3';
import { clearRefreshTokenCookie, getRefreshTokenFromCookie, setRefreshTokenCookie } from '~/utils/cookie-utils';
import { generateAccessToken, generateRefreshToken, verifyRefreshToken } from '~/utils/jwt-utils';
import { forbiddenResponse } from '~/utils/response';

export default defineEventHandler((event) => {
  const token = getRefreshTokenFromCookie(event);
  if (!token || !verifyRefreshToken(token)) {
    clearRefreshTokenCookie(event);
    return forbiddenResponse(event);
  }

  setRefreshTokenCookie(event, generateRefreshToken());
  return generateAccessToken();
});
