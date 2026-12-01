# Network enforcement

Two layers.

1. **In code (the real allowlist).** All outbound HTTP goes through `mimir.net`, which
   refuses any host not listed exactly in config, plain http, IP literals, unlisted loopback
   ports, and redirects to unlisted hosts. It ignores proxy environment variables.
   Default hosts: `login.microsoftonline.com`, `graph.microsoft.com`, `accounts.google.com`,
   `oauth2.googleapis.com`, `gmail.googleapis.com`. File downloads from OneDrive/SharePoint
   redirect to the tenant's SharePoint host (e.g. `<tenant>.sharepoint.com`); add it to
   `network.extra_hosts` when the files connector is switched on.

2. **Windows Firewall (defence in depth).** Windows Firewall filters by IP and port, not by
   hostname, so it cannot express the allowlist. `installer/firewall.ps1` blocks Mimir's
   Python interpreter from every outbound TCP port except 443 and from all UDP to the
   internet, and blocks inbound connections. Loopback (UI, service, model runtime) is
   unaffected. On Intune/Defender-managed devices, FQDN-based rules can be added centrally.

The model runtime (Ollama) is bound to `127.0.0.1` by the installer and only needs the
network when the operator pulls models.
