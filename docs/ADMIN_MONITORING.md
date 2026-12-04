# Admin analytics and monitoring

## Password-protected admin console

1. Apply the migrations in supabase/migrations to the Supabase project. Configure SUPABASE_URL and SUPABASE_PUBLISHABLE_KEY on the server.
2. Create or identify the admin's email/password user in Supabase Authentication. Insert the verified user's UUID into public.account_admin_roles using the Supabase SQL editor. The legacy ADMIN_USER_IDS setting remains an optional server-side allowlist. To allow sign-in as admin, set ADMIN_LOGIN_EMAIL to the admin's verified email. Set a strong unique password in Supabase Auth.
3. Set SUPABASE_ANALYTICS_SECRET_KEY to a Supabase project secret key beginning with sb_secret_. Keep it in server environment configuration. The analytics table and recording function are denied to ordinary signed-in accounts.
4. Restart the server and visit /admin. Sign in using the admin account's email or configured admin alias and password. The backend verifies the access token and UUID for every dashboard request.

The dashboard has 7- and 30-day UTC windows. It shows searches, failures, empty results, browse searches, source warnings and mean latency. History starts when the feature is enabled. It stores daily counters and durations without query text, IP addresses, user IDs or resume data. Live source health is for the serving process.

## Prometheus and Grafana

1. Set a long random METRICS_TOKEN in the app's server environment. Put the same value in Prometheus's credentials file. Keep both out of git.
2. Use ops/prometheus.yml with Prometheus and keep ops/internrank-alerts.yml beside it. Set the credential file path and target for the machine running Prometheus. The provided target assumes Prometheus and InternRank run on the same machine. Use HTTPS when scraping across the network.
3. Add Prometheus as a Grafana data source and import ops/grafana-dashboard.json. Select that data source in the dashboard.

Route and upstream counters can be charted as rates. The p95 metrics are per-instance gauges based on a bounded rolling sample. The scrape is best suited to a long-running process with a consistent target. On a serverless deployment, cold starts reset process counters and multiple instances report different values. Supabase search history continues across those resets.

The supplied rules alert when the target is unreachable for five minutes or a source circuit breaker stays open for five minutes. Configure Alertmanager notification routing in your monitoring environment.
