# Microsoft Entra app registration (phase 1, draft)

Done by the operator in the tenant that holds the user's mailbox. Tenant ID and client ID go
in the local config only, never in the repository.

1. Entra admin center → App registrations → New registration.
   Name: `Mimir (local)`. Supported accounts: this organisational directory only.
   Redirect URI: platform **Public client/native**, `http://localhost`.
2. Authentication → Allow public client flows: **Yes**. No client secret, no certificate.
3. API permissions → Microsoft Graph → **Delegated**:
   phase 1: `User.Read`, `offline_access`, `Mail.Read`, `Calendars.Read`, `Chat.Read`,
   `Files.Read.All`, `Sites.Read.All`, `People.Read`.
   phase 2 adds: `Mail.ReadWrite`, `Mail.Send`, `Calendars.ReadWrite`, `Files.ReadWrite.All`,
   `ChatMessage.Send`.
4. Consent: these delegated scopes are generally user-consentable, but many tenants disable
   user consent or require admin approval for `*.All` scopes. Check the tenant's consent
   policy; if needed, an admin grants consent for the user.
5. Copy the Directory (tenant) ID and Application (client) ID into the local config when the
   Graph connector lands.

During the tenant-to-tenant migration, the app is registered again in the new tenant and the
source is re-pointed and re-indexed (supported operation in phase 1).
