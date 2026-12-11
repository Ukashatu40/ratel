// The Network page (ADR 0014): what core-cp, core-up and the voice VM last reported. Read only.
export type HostName = "core-cp" | "core-up" | "voice";
export interface ServiceState { name: string; state: string }
export interface HostReport { host: HostName; reportedAt: number | null; stale: boolean; services: ServiceState[] }
// up: null when the eNB is named in a site but has never connected.
export interface Enb { address: string; site: string | null; up: boolean | null; since: number | null; lastSeen: number | null }
// Phones lost their registration for calls: the count fell to half or less of the last hour's highest (by 3 or more).
export interface VolteDrop { fromCount: number; lowest: number; since: number }
export interface NetworkView { generatedAt: number; hosts: HostReport[]; enbs: Enb[]; counters: Record<string, number | null>; volteDrop: VolteDrop | null }
