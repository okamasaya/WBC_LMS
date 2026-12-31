/* バックエンドのAPIを呼ぶ最小の部品。画面側でこのまま使えます。
   const api = createApi();              同じサーバーのAPI
   const api = await createMockApi();    見本データ（GitHub Pages用。mock.mjs）
   どちらも await api('POST', '/exercises', {...}) の形で呼びます。仕様は backend/openapi.json。 */
export class ApiError extends Error {
    constructor(status, message) { super(message); this.status = status; }
}

export function createApi(base = '/api/v1') {
    // ログインすると値が変わるので、毎回Cookieから読む。
    const token = () => document.cookie.match(/(?:^|; )csrftoken=([^;]+)/)?.[1];
    return async function api(method, path, body) {
        if (method !== 'GET' && !token()) await fetch(`${base}/auth/csrf`);
        const response = await fetch(base + path, {
            method,
            headers: method === 'GET' ? {} : { 'Content-Type': 'application/json', 'X-CSRFToken': token() },
            body: body === undefined ? undefined : JSON.stringify(body)
        });
        const data = await response.json().catch(() => null);
        if (!response.ok) {
            const detail = data?.detail;
            throw new ApiError(response.status, typeof detail === 'string' ? detail : `エラー ${response.status}`);
        }
        return data;
    };
}
