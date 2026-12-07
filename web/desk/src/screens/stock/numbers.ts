// Turning what a person types into numbers in the stored form (234 and ten digits), for adding numbers to stock.
// Pure: no network. The API checks everything again, and also that each number is in Ratelplus's own ranges.

export const MAX_NUMBERS = 10_000; // per request, as the API allows

// "0206 473 0000", "+234 206 473 0000" or "2342064730000" -> "2342064730000". Null when it is not a full number.
export function toStored(input: string): string | null {
  const d = input.replace(/[\s().-]/g, "").replace(/^\+/, "");
  if (!/^\d+$/.test(d)) return null;
  const stored = d.length === 11 && d.startsWith("0") ? `234${d.slice(1)}` : d;
  return /^234\d{10}$/.test(stored) ? stored : null;
}

export interface Expanded { numbers: string[]; problem?: string }

// Every number from the first to the last, both included.
export function expandRange(first: string, last: string): Expanded {
  const from = toStored(first), to = toStored(last);
  if (!from || !to) return { numbers: [], problem: "Type the first and the last number in full, for example 02064730100." };
  const a = Number(from), b = Number(to); // 13 digits fit a JavaScript number exactly
  if (b < a) return { numbers: [], problem: "The last number comes before the first." };
  const count = b - a + 1;
  if (count > MAX_NUMBERS) return { numbers: [], problem: `That is ${count.toLocaleString("en-NG")} numbers; at most ${MAX_NUMBERS.toLocaleString("en-NG")} at a time.` };
  return { numbers: Array.from({ length: count }, (_, i) => String(a + i)) };
}

// One number per line (commas and semicolons separate too). Spaces inside a number are fine.
export function parseList(text: string): Expanded {
  const entries = text.split(/[\n,;]+/).map((s) => s.trim()).filter(Boolean);
  const numbers: string[] = [], seen = new Set<string>();
  for (const [i, entry] of entries.entries()) {
    const n = toStored(entry);
    if (!n) return { numbers: [], problem: `Entry ${i + 1} is not a full number. Use 0206..., +234 206... or 234206....` };
    if (seen.has(n)) return { numbers: [], problem: `Entry ${i + 1} repeats an earlier number.` };
    seen.add(n);
    numbers.push(n);
  }
  if (numbers.length > MAX_NUMBERS) return { numbers: [], problem: `That is ${numbers.length.toLocaleString("en-NG")} numbers; at most ${MAX_NUMBERS.toLocaleString("en-NG")} at a time.` };
  return { numbers };
}
