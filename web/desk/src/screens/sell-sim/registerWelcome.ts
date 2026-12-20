import { activateWelcome } from "./api";
import type { CreatedLine } from "./types";

export async function registerWelcome(line: CreatedLine): Promise<CreatedLine> {
  if (line.state === "active") return line;
  if (line.state !== "awaiting_activation") throw new Error("Review the line status.");
  const result = await activateWelcome(line.lineId);
  if (result.lineId !== line.lineId || result.imsi !== line.imsi || result.msisdn !== line.msisdn ||
      result.planId !== line.planId || result.state !== "active") throw new Error("Check this line in Lines.");
  return result;
}
