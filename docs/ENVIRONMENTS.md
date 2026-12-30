# Environments and configuration

| Environment | Purpose | Data | Secrets | Network access |
| ----------- | ------- | ---- | ------- | -------------- |
| **local** | A developer's machine. | Synthetic only. | Throwaway values in an untracked `.env`. | `compose.dev.yaml` services on 127.0.0.1. RatelLink calls go to the mock (`make mock`). |
| **test** | CI and automated tests. | Synthetic only. | Test-only placeholder keys. | None. No lab, no production. |
| **lab** | Today's core-cp and core-up (and the radio when it joins). | Test SIMs and synthetic customers. | Env files on the lab hosts, owner-only. | Lab network. This is where "touches the network" tests run. |
| **staging / pilot** | Pilot on staff SIMs (Week 7). TODO: decide before week 7 whether the pilot runs on the lab machines or new ones. | Staff lines only. | Env files on the hosts, owner-only. | VPN. |
| **production** | Customer service. | Real customers. | Env files on the hosts, owner-only, **outside Git**. | VPN only, except RatelPay and the payment webhook. |

## Rules

- Production secrets live **outside Git**, in environment files with owner-only permissions on each host. [Build Plan]
- `.env.example` has placeholders only, and documents every variable. Copy it to `.env` for local use. `.env` and friends are git-ignored; CI runs a secret scan.
- You can run everything locally without production credentials. If you cannot, that is a bug.
- `RATEL_ENV` is one of `local`, `test`, `lab`, `staging`, `production`. Code may use it for safety checks (refusing dangerous defaults), never for different business behavior.
- No developer has write access to production databases. [Build Plan]
- Lab and production credentials are never shared in chat, tickets or AI tools.
- Lab host addresses are not recorded here: they are public internet addresses and this repository is public. They are in the Build Plan and the team's private notes. `bss-app` and `ops` addresses are not yet confirmed. TODO: production host details, deployment credentials handling, network-team contact.

## Variables

See `.env.example`. By component:

| Component | Variables |
| --------- | --------- |
| all | `RATEL_ENV`, `LOG_LEVEL` |
| app | `DATABASE_URL`, `REDIS_URL`, `RATEL_LINK_BASE_URL`, `RATEL_LINK_API_KEY`, `METER_API_KEY`, `PAY_API_KEY`, `STAFF_COOKIE_SECURE`, `PAYSTACK_SECRET_KEY`, `PAYSTACK_BASE_URL`, `PAYMENT_CALLBACK_URL`, `PAYMENT_EMAIL_DOMAIN`, `PAYMENT_MIN_KOBO`, `PAYMENT_MAX_KOBO`, `VAT_RATE_BPS`, `WELCOME_PLAN_ID`, `RATING_AUTO_RENEW`, `CALL_CHARGING_FROM`, `FREE_CALL_NUMBERS`, `RATEL_NUMBER_PREFIXES`, `OFFNET_UNBILLED_CALLERS`, `NETWORK_COLLECTOR_KEYS`, `WELCOME_ATTACH_KEY`, `NETWORK_SITES`, `VOUCHER_PIN_KEY`, `BIA_BASE_URL`, `BIA_API_KEY` |
| ratel-link | `MONGO_URI` (localhost only), `OPEN5GS_DB_NAME`, `RATEL_LINK_DB_NAME`, `RATEL_LINK_KEY_FILE`, `RATEL_LINK_KEY_ID`, `RATEL_LINK_UE_POOL`, `RATEL_LINK_ATTACH_POOL`, `RATEL_LINK_VOICE_TEMPLATE_FILE`, `RATEL_LINK_API_KEY_MAX_AGE_DAYS`, `RATEL_LINK_API_KEY_ROTATION_OVERLAP_DAYS`, `RATEL_LINK_API_KEY_EXPIRY_WARN_DAYS` |
| meter-agent | `METER_AGENT_MODE`, `METER_API_BASE_URL`, `METER_API_KEY`, `METER_SPOOL_DIR`, `METER_AGENT_RATEL_LINK_API_KEY`, gate mode (ADR 0016): `METER_AGENT_GATE_MODE`, `METER_AGENT_GATE_INTERVAL_SECONDS`, `METER_AGENT_GATE_ALLOW_ADDRESSES`, `METER_AGENT_GATE_FAMILY`, `METER_AGENT_GATE_TABLE`, `METER_AGENT_GATE_BLOCKED_SET`, `METER_AGENT_GATE_ALLOWED_SET` |
| local containers | `POSTGRES_*`, `REDIS_PASSWORD`, `MONGO_ROOT_*` |

### RatelLink security settings

Decisions: [ADR 0006](adr/0006-ki-opc-encryption-at-rest.md) (encryption) and
[ADR 0007](adr/0007-api-key-verification-and-rotation.md) (API keys).

| Variable | Default | Rule |
| -------- | ------- | ---- |
| `RATEL_LINK_KEY_FILE` | none | Path to a file holding base64 of 32 random bytes. Required outside `local` and `test`; without a usable file RatelLink does not start. Must be a regular file owned by the service user with no group or other permissions. The key itself is never in an environment variable or in Git. |
| `RATEL_LINK_KEY_ID` | `1` | Id stored in each encrypted record, so a later key can be told apart. 1 to 32 characters: lowercase letters, digits, `.`, `_`, `-`. |
| `RATEL_LINK_UE_POOL` | `10.45.0.0/16` | The pool of fixed IPv4 addresses given to lines at activation (Build Plan). A private IPv4 network of at least 4 addresses. The network and broadcast addresses and the first host are never given out. TODO(network team): confirm which addresses in the lab pool are already taken. |
| `RATEL_LINK_ATTACH_POOL` | none | Attach-only addresses of router lines (ADR 0019), for example `10.45.127.0/24`. A private IPv4 network of at least 4 addresses that does not overlap `RATEL_LINK_UE_POOL` and lies inside the SMF's data subnet. core-up must drop its traffic (`deploy/core-up/ratel-attach.nft`). Unset: router mode is off and `POST /v1/lines/{imsi}/router-mode` answers 503. |
| `RATEL_LINK_VOICE_TEMPLATE_FILE` | none | Path to a subscriber document exported from the lab that has the `ims` session (extended JSON, as `mongosh` writes it). Only the `ims` session is read; the rest, including any key left in the file, is ignored. Keep the file outside the repository. Without it, activating a line with `voice: true` is refused with 503, and startup logs `startup.voice.template.not_configured`. See `docs/RATELCORE_INTEGRATION_FACTS.md` (N1). |
| `RATEL_LINK_API_KEY_MAX_AGE_DAYS` | `90` | Lifetime of each API key. 1 to 90. Values above 90 are rejected (Build Plan: rotated every 90 days). |
| `RATEL_LINK_API_KEY_ROTATION_OVERLAP_DAYS` | `7` | How long the old key keeps working after `rotate`. 1 to 30, and not longer than the key lifetime. |
| `RATEL_LINK_API_KEY_EXPIRY_WARN_DAYS` | `14` | `api_key.expiring` is logged for keys this close to expiry. 1 to 90. |

Callers present their key as `Authorization: Bearer <key>`. The env vars `RATEL_LINK_API_KEY`
(RatelBSS) and `METER_AGENT_RATEL_LINK_API_KEY` (the RatelMeter agent, which calls
`GET /v1/assignments`) hold the bare key value, `rlk_<api_key_id>.<secret>`. Each calling system has
its own key. The overlap and warning defaults are proposals for the project lead to confirm.

Settings classes (`services/*/config.py`) read the process environment. They do not read `.env`
files themselves; load `.env` with your shell or process manager.

## LTE recharge

Set `LTE_OPAY_MODE` to `off` (default), `sandbox` (non-production only), or `live`
(production only). Supply `LTE_OPAY_MERCHANT_ID`, `LTE_OPAY_PUBLIC_KEY` and
`LTE_OPAY_PRIVATE_KEY` from the dedicated LTE merchant through the service environment.
`LTE_PAY_ORIGIN` is the HTTPS origin of the isolated RatelPay host.
Keep `LTE_OPAY_TRANSFER` false and `LTE_OPAY_USSD_BANKS` an empty JSON object
until OPay enables those channels. Map each approved bank code to its display name.
`METER_AGENT_GATE_FREE_PORTAL` enables the dedicated recharge metering exception.
See the [LTE checkout runbook](runbooks/lte-checkout.md).
