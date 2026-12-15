import type { LoginQuestion } from '#/api/core/auth';

export async function sealPassword(
  password: string,
  question: Pick<LoginQuestion, 'question' | 'public_key'>,
) {
  const { subtle } = crypto;
  if (!subtle || !question.public_key) throw new Error('安全登录不可用');
  const encoder = new TextEncoder();
  const context = encoder.encode(question.question);
  const algorithm = { name: 'ECDH', namedCurve: 'P-256' };
  const server = await subtle.importKey(
    'raw',
    Uint8Array.from(atob(question.public_key), (c) => c.charCodeAt(0)),
    algorithm,
    false,
    [],
  );
  const pair = await subtle.generateKey(algorithm, false, ['deriveBits']);
  const shared = await subtle.deriveBits(
    { name: 'ECDH', public: server },
    pair.privateKey,
    256,
  );
  const base = await subtle.importKey('raw', shared, 'HKDF', false, [
    'deriveKey',
  ]);
  const key = await subtle.deriveKey(
    {
      name: 'HKDF',
      hash: 'SHA-256',
      salt: context,
      info: encoder.encode('pbdmps/password'),
    },
    base,
    { name: 'AES-GCM', length: 256 },
    false,
    ['encrypt'],
  );
  const iv = crypto.getRandomValues(new Uint8Array(12));
  const ciphertext = await subtle.encrypt(
    { name: 'AES-GCM', iv, additionalData: context },
    key,
    encoder.encode(password),
  );
  const pub = await subtle.exportKey('raw', pair.publicKey);
  return btoa(
    String.fromCharCode(
      ...new Uint8Array(pub),
      ...iv,
      ...new Uint8Array(ciphertext),
    ),
  );
}
