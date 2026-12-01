# ADR 0006: English and French only (amends spec section 1)

Date: 2026-12-01 · Status: accepted

The brief said English and Spanish. The owner has since specified English or French.

- Every reply, plan, approval, brief and UI string is in English or French, following the
  language the user wrote in (`i18n.detect`), else the configured default.
- Mimir still reads incoming content in any language (e.g. Spanish mail) and answers about
  it in English or French.
- The embedding model must be multilingual (at least EN/FR/ES) so search works across them.
