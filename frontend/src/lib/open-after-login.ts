/**
 * Go to a page after logging in, with a full page load. The router may have remembered, from
 * when this visitor was a guest, that the page sends them to /login (it preloads links like
 * Buy); router.replace() would follow that memory and stay on the login page.
 * `path` must come from safeNext(), so it can't lead to another site.
 */
export function openAfterLogin(path: string): void {
  window.location.replace(path);
}
