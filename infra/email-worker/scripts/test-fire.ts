// Send one real alert through Resend, as the production cron would, with the API pointed at an address that does
// not answer (docs/runbooks/alerts.md, "Test fire"). Node runs it directly: doppler run -p apron -c prd -- node <this>.
import { monitor } from "../src/monitor.ts";

const store = new Map<string, string>();
const env = process.env;
await monitor({
  API_BASE_URL: "https://unreachable.invalid",
  WEB_BASE_URL: env.WEB_BASE_URL,
  METRICS_TOKEN: env.METRICS_TOKEN,
  RESEND_API_KEY: env.RESEND_API_KEY,
  ALERT_EMAIL_TO: env.ALERT_EMAIL_TO,
  ALERT_EMAIL_FROM: env.ALERT_EMAIL_FROM,
  MONITOR_STATE: {
    get: async (key: string) => store.get(key) ?? null,
    put: async (key: string, value: string) => void store.set(key, value),
  } as unknown as KVNamespace,
});
