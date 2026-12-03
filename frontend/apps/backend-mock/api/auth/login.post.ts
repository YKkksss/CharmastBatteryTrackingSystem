import { defineEventHandler, readBody, setResponseStatus } from 'h3';
import { clearRefreshTokenCookie, setRefreshTokenCookie } from '~/utils/cookie-utils';
import { generateAccessToken, generateRefreshToken } from '~/utils/jwt-utils';
import { localUser } from '~/utils/mock-data';
import { forbiddenResponse, useResponseError, useResponseSuccess } from '~/utils/response';

export default defineEventHandler(async (event) => {
  const password = process.env.PBDMPS_MOCK_PASSWORD;
  if (!password) {
    setResponseStatus(event, 503);
    return useResponseError('本地联调账号尚未配置口令');
  }

  const credentials = await readBody(event);
  if (credentials?.username !== localUser.username || credentials?.password !== password) {
    clearRefreshTokenCookie(event);
    return forbiddenResponse(event, '账号或密码错误');
  }

  setRefreshTokenCookie(event, generateRefreshToken());
  return useResponseSuccess({ accessToken: generateAccessToken() });
});
