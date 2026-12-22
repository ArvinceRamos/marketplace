// Always this computer: these tests place and cancel orders, so they must never reach the live site.
export const SITE_URL = "http://localhost:3100";
export const API_URL = "http://localhost:8000";
/** Must match the password the demo data was loaded with. Public by design. */
export const DEMO_PASSWORD = process.env.DEMO_PASSWORD || "try-the-demo";
