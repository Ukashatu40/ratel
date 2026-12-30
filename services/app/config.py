from __future__ import annotations

from typing import Literal

from pydantic import AwareDatetime, Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=None, extra="ignore")

    ratel_env: Literal["local", "test", "lab", "staging", "production"] = "local"
    log_level: str = "INFO"
    database_url: SecretStr = SecretStr("postgresql+psycopg://localhost/ratel_bss")
    redis_url: SecretStr = SecretStr("redis://127.0.0.1:6379/0")
    ratel_link_base_url: str = "http://127.0.0.1:4010"
    ratel_link_api_key: SecretStr | None = None
    # The NIN check for KYC (BIA, decided 2026-12-14). Each lookup is charged to the BIA wallet.
    # Unset: the check is off and RatelDesk says so.
    bia_base_url: str = "https://verifyapi.bia.com.ng"
    bia_api_key: SecretStr | None = None
    # No default. Unset (or empty, or the CHANGE_ME placeholder) means the usage API refuses every
    # request, and outside local and test the app refuses to start (see app/main.py).
    meter_api_key: SecretStr | None = None
    # The key the reverse proxy adds to the public voucher redemption route, which RatelPay's page
    # calls without one (a browser cannot keep a secret). Same rules as meter_api_key.
    pay_api_key: SecretStr | None = None
    # ADR 0015: the key for finding a card from its PIN alone (domain/pins.py pin_lookup). Made
    # once with `openssl rand -hex 32` and never changed: changing it makes every printed card that
    # is not used yet unredeemable by PIN alone. Kept like the other keys, outside the database and
    # its backups. Unset: RatelDesk cannot print cards, and a PIN alone is not accepted.
    voucher_pin_key: SecretStr | None = None
    # Separate LTE merchant. No fallback to VoIP or another provider.
    lte_opay_mode: Literal["off", "sandbox", "live"] = "off"
    lte_opay_merchant_id: SecretStr | None = None
    lte_opay_public_key: SecretStr | None = None
    lte_opay_private_key: SecretStr | None = None
    lte_opay_transfer: bool = False
    lte_opay_ussd_banks: dict[str, str] = {}
    lte_pay_origin: str = "https://pay.ratelplus.net.ng"

    # Paystack, the first payment gateway (decision 6; OPay after the demo). Payments stay switched
    # off, and their routes answer 503, until the key, the page to return to and the email domain
    # are all set. The key is a secret: only ever in the env file, never in Git or a log.
    paystack_secret_key: SecretStr | None = None
    paystack_base_url: str = "https://api.paystack.co"
    # Where Paystack sends the customer after paying: the RatelPay page.
    payment_callback_url: str | None = None
    # Paystack requires an email for every payment, and RatelPay shows nothing personal (TOP-2), so
    # each payment uses pay@<this domain> instead of the customer's own. TODO(PRD).
    payment_email_domain: str | None = None
    # TODO(PRD): sanity bounds, not product values.
    payment_min_kobo: int = Field(default=10_000, ge=1)
    payment_max_kobo: int = Field(default=100_000_000, ge=1)

    # The staff cookie is sent over HTTPS only. Off for local and test, where there is no TLS.
    staff_cookie_secure: bool = True
    # Existing Ratel Week (3 GB, 7 days) plan used as the network profile for new SIMs.
    # Omit to leave the existing paid flow in place until rollout.
    welcome_plan_id: int = Field(default=0, ge=0)
    # VAT in basis points (750 = 7.5%), recorded as its own ledger entry on every purchase.
    # TODO(finance): the rate is finance's to confirm (decision 7).
    vat_rate_bps: int = Field(default=750, ge=0, le=10_000)
    # Whether the rating job buys a line's plan again when its wallet covers it, so a top-up brings
    # data back by itself. TODO(PRD): a product decision, so it is off until the deployment says so.
    rating_auto_renew: bool = False
    # When voice calls start being paid from airtime (docs/catalogue.md), with its UTC offset, for
    # example 2026-11-25T12:00:00+00:00. Calls that ended before it are marked done, at no cost.
    # Unset: the call-charging job charges no call at all, so a deployment never charges by accident
    # the test calls made before launch.
    call_charging_from: AwareDatetime | None = None
    # Numbers a call to is never refused or limited, even with no airtime (ADR 0013): emergency 112,
    # 199, and customer care once it has a number. Comma separated, as dialled.
    free_call_numbers: str = "112,199"
    # Ratelplus's own number ranges, as 234-form prefixes, comma separated (for example 2342064730).
    # A number in them is a Ratelplus number for call rates and texts even without a line in
    # RatelBSS, as SIMs put straight into the HSS have none. Empty: only live lines count.
    ratel_number_prefixes: str = ""
    # SIMs with no line in RatelBSS (test SIMs put straight into the HSS) that may still call other
    # networks once call charging is on, as 234-form numbers, comma separated. Every other such SIM
    # is refused off-net then: nobody would pay the carrier for its calls (ADR 0018). Before
    # CALL_CHARGING_FROM it changes nothing.
    offnet_unbilled_callers: str = ""
    # The network page (ADR 0014). Each network VM's collector key, as host=key pairs, comma
    # separated: core-cp=..., core-up=..., voice=... A key names its VM, so one VM cannot report for
    # another. Unset: every report is refused and the page shows every VM as silent.
    network_collector_keys: SecretStr | None = None
    # eNB sites by name, so the page says "Bayero" and not an address: Name=address,address;Name=...
    # Real addresses live only in the settings file on bss-app, never in this repository.
    network_sites: str = ""
    welcome_attach_key: SecretStr | None = None

    @field_validator("call_charging_from", mode="before")
    @classmethod
    def _empty_start_means_off(cls, value: object) -> object:
        """`CALL_CHARGING_FROM=` with nothing after it means unset: no call is charged."""
        return None if isinstance(value, str) and not value.strip() else value

    @property
    def meter_api_key_value(self) -> str | None:
        """The configured usage API key, or None when it is unset, empty or the placeholder."""
        if self.meter_api_key is None:
            return None
        value = self.meter_api_key.get_secret_value().strip()
        return None if value in ("", "CHANGE_ME") else value

    @property
    def network_collector_keys_value(self) -> dict[str, str]:
        """host -> key for the network VMs whose key is set (not empty, not the placeholder)."""
        if self.network_collector_keys is None:
            return {}
        keys: dict[str, str] = {}
        for part in self.network_collector_keys.get_secret_value().split(","):
            host, _, key = part.partition("=")
            host, key = host.strip(), key.strip()
            if host in ("core-cp", "core-up", "voice") and key not in ("", "CHANGE_ME"):
                keys[host] = key
        return keys

    @property
    def voucher_pin_key_value(self) -> bytes | None:
        """The PIN lookup key, or None while unset or a placeholder (under 32 characters)."""
        if self.voucher_pin_key is None:
            return None
        value = self.voucher_pin_key.get_secret_value().strip()
        return value.encode() if len(value) >= 32 and value != "CHANGE_ME" else None

    @property
    def pay_api_key_value(self) -> str | None:
        """The configured redemption key, or None when it is unset, empty or the placeholder."""
        if self.pay_api_key is None:
            return None
        value = self.pay_api_key.get_secret_value().strip()
        return None if value in ("", "CHANGE_ME") else value

    @property
    def paystack_secret_key_value(self) -> str | None:
        """The Paystack key, or None when it is unset, empty or the placeholder."""
        if self.paystack_secret_key is None:
            return None
        value = self.paystack_secret_key.get_secret_value().strip()
        return None if value in ("", "CHANGE_ME") else value

    @property
    def bia_api_key_value(self) -> str | None:
        """The BIA key for the NIN check, or None when it is unset, empty or the placeholder."""
        if self.bia_api_key is None:
            return None
        value = self.bia_api_key.get_secret_value().strip()
        return None if value in ("", "CHANGE_ME") else value

    @property
    def payments_enabled(self) -> bool:
        return bool(
            self.paystack_secret_key_value
            and self.payment_callback_url
            and self.payment_email_domain
        )

    @property
    def payment_payer_email(self) -> str:
        return f"pay@{self.payment_email_domain}"
