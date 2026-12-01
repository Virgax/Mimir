# ADR 0008: Per-user logon task, not a Windows service

Date: 2026-12-01 · Status: accepted

Windows services run in session 0 and cannot show or drive Word, Excel or Outlook on the
user's desktop, which phase 2 needs. Mimir runs as a scheduled task at the user's logon,
with restart on failure, under his own account (which also gives it his Credential Manager).
Office automation stays a separate interface (`OfficeDriver`) so that in phase 5 it can live
on the client while the service moves to the Mac Studio.
