import { adminRequest } from "./adminRequest";
export class AuthError extends Error {}

export async function request(
  token: string,
  path: string,
  method = "GET",
  body?: object,
) {
  const response = await adminRequest("/api/" + path, {
    method,
    headers: {
      Authorization: "Bearer " + token,
      ...(body ? { "Content-Type": "application/json" } : {}),
    },
    body: body ? JSON.stringify(body) : undefined,
    cache: "no-store",
  });
  if (!response.ok) {
    const detail = (await response.json().catch(() => null))?.detail;
    const message =
      response.status === 401
        ? "Key expired or revoked. Disconnect and reconnect."
        : typeof detail === "string"
          ? detail
          : "Request failed (" + response.status + ")";
    if (response.status === 401 || response.status === 403)
      throw new AuthError(message);
    throw Error(message);
  }
  return response.json();
}
