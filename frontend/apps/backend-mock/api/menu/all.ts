import { eventHandler } from 'h3';
import { verifyAccessToken } from '~/utils/jwt-utils';
import { workspaceMenu } from '~/utils/mock-data';
import { unAuthorizedResponse, useResponseSuccess } from '~/utils/response';

export default eventHandler((event) => {
  if (!verifyAccessToken(event)) {
    return unAuthorizedResponse(event);
  }
  return useResponseSuccess([workspaceMenu]);
});
