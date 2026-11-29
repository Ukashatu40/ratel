# ADR 0015: a recharge card has one 16 digit PIN, loaded by SMS

- **Status:** Accepted (project lead, 2026-11-29)
- **Date:** 2026-11-29
- **Deciders:** the project lead
- **Related:** [PRODUCT_RULES.md](../PRODUCT_RULES.md) (vouchers), [runbooks/voucher-batches.md](../runbooks/voucher-batches.md), [SECURITY_AND_PRIVACY.md](../SECURITY_AND_PRIVACY.md)

## Context

The first cards (printed 2026-11-28) had a 20 digit card number and a 14 digit PIN, and the customer
sent both: `CARD <34 digits>` to 555. It worked at the Sharada site, but customers found 34 digits
too many to type without a mistake. Cards also said `*123*...#`, and USSD is not offered.

The card number was there to find the card quickly and to count failed tries per card. With the PIN
alone, the app must find the card from the PIN, and the PIN is stored only as a slow scrypt hash
(about 40 ms), so it cannot be searched.

## Decision

- **Cards printed from now on have one 16 digit PIN**: 15 random digits and a Luhn check digit,
  about 10^15 choices. The customer texts `CARD <PIN>` (or the PIN alone) to 555, spaces allowed, or
  types it on the RatelPay page. The card number stays on the card, small, as the **serial** for
  stock and customer care, and is never needed to recharge.
- **Finding the card.** Each card also stores `pin_lookup`, an HMAC-SHA256 of the PIN with a key only
  bss-app holds (`VOUCHER_PIN_KEY`). It is unique and used only to find the card; the scrypt hash is
  still checked before any credit. Someone with the database alone cannot test PINs without the key.
- **Guessing.** Failed tries are counted per phone number (5 an hour, table `voucher_pin_attempt`),
  because there is no card number to count by. A mistyped PIN (wrong check digit) is refused at once
  and not counted, so customers are not locked out for typos. With 5 tries an hour per number, a
  guesser needs on the order of 10^13 numbers' worth of hours per card hit.
- **Older cards keep working** with their card number and PIN (34 digits by SMS, or on RatelPay).
- **The card says SMS only**: "To load, text CARD and the PIN to 555". No USSD line.
- `VOUCHER_PIN_KEY` is made once with `openssl rand -hex 32`, kept in `/etc/ratel-app/ratel-app.env`,
  and **never changed**: every card printed with a key is found with that key only. Without it,
  printing and PIN-alone recharge answer 503.

## Alternatives considered

| Option | Why not |
| ------ | ------- |
| Keep 34 digits | Customers struggle; the reason for this change. |
| A shorter PIN (12 digits) | 10^11 choices with a few thousand cards live makes guessing across many phone numbers realistic. 16 digits keeps the odds remote and is what other operators print. |
| Store the PIN in plain text or with a fast hash only | A database leak would give away every unused card. The HMAC key lives outside the database. |
| Count failures per card | There is no card to count by until the PIN matches one. Per phone number is what can be counted. |

## Consequences

- Migration `9b2f4e7a1c63` adds `voucher.pin_lookup` and `voucher_pin_attempt`. Its downgrade refuses
  while any card has a `pin_lookup`.
- Losing `VOUCHER_PIN_KEY` makes every unused card printed with it unusable: back it up with the
  rest of `/etc/ratel-app` and lock those batches if it is ever lost.
- A thief with many SIMs gets 5 tries an hour per SIM. Customer care can see failed tries per number.
