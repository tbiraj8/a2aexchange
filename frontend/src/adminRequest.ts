export class ReauthenticationRequired extends Error {}

// Only a server challenge may start step-up. Never store or replay a mutation.
export async function adminRequest(url: string, init: RequestInit) {
  const response = await fetch(url, init);
  if (
    response.status === 403 &&
    response.headers.get("X-Exchange-Reauth") === "required"
  ) {
    const message =
      "This change requires a fresh MFA sign-in. No change was made.";
    if (
      window.confirm(
        message + " Sign in now? You’ll need to submit the change again.",
      )
    ) {
      location.assign("/api/auth/login");
    }
    throw new ReauthenticationRequired(message);
  }
  return response;
}
