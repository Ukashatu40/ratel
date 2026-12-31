import type { FreeSim } from "./types";

// A SIM is sold with its own number (decided by the project lead on 2026-12-08, docs/desk-ux-specification.md;
// TODO: write the rule into docs/PRODUCT_RULES.md). A Ratelplus IMSI is 62100 followed by the national number, so the
// number that belongs to a SIM is 234 and the last ten digits of its IMSI.
export const matchingNumber = (imsi: string): string => `234${imsi.slice(-10)}`;

// What someone types to find a SIM: the last digits printed on the card, or of its number. A whole number said the
// usual way (0806 and seven more digits) loses its 0, which is not stored; a 0 at the start of "last digits" is kept.
export const typedDigits = (typed: string): string => {
  const digits = typed.replace(/\D/g, "");
  return digits.length === 11 && digits.startsWith("0") ? digits.slice(1) : digits;
};

export const matchesSim = (sim: FreeSim, digits: string): boolean =>
  sim.iccid.endsWith(digits) || matchingNumber(sim.imsi).endsWith(digits);
