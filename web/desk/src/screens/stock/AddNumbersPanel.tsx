import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Tabs } from "../../components/Tabs";
import { newIdempotencyKey } from "../../lib/api";
import { formatCount, formatMsisdn } from "../../lib/format";
import { addNumbers } from "./api";
import { expandRange, parseList, toStored, type Expanded } from "./numbers";
import type { StockAdded } from "./types";

type Mode = "one" | "range" | "list";
const MODES: { key: Mode; label: string }[] = [{ key: "one", label: "One number" }, { key: "range", label: "A range" }, { key: "list", label: "A list" }];

// Admins put numbers into stock here. New numbers are available to sell at once. The API refuses a number outside
// Ratelplus's own ranges, and skips one already in stock, so adding the same numbers again changes nothing.
export function AddNumbersPanel() {
  const queryClient = useQueryClient();
  const [mode, setMode] = useState<Mode>("one");
  const [one, setOne] = useState("");
  const [first, setFirst] = useState("");
  const [last, setLast] = useState("");
  const [list, setList] = useState("");
  const [done, setDone] = useState<StockAdded | null>(null);

  const typed = mode === "one" ? one : mode === "range" ? first + last : list;
  const picked: Expanded = typed.trim() === "" ? { numbers: [] }
    : mode === "one" ? (toStored(one) ? { numbers: [toStored(one) as string] } : { numbers: [], problem: "Type the number in full, for example 02064730100." })
    : mode === "range" ? (first.trim() && last.trim() ? expandRange(first, last) : { numbers: [] })
    : parseList(list);
  const n = picked.numbers.length;

  const add = useMutation({
    mutationFn: (numbers: string[]) => addNumbers(numbers, newIdempotencyKey()), // the same numbers again are skipped, so a retry is safe
    onSuccess: (result) => {
      setDone(result);
      setOne(""); setFirst(""); setLast(""); setList("");
      void queryClient.invalidateQueries({ queryKey: ["stock"] });
    },
  });
  const pick = (m: Mode) => { setMode(m); setDone(null); add.reset(); };
  const edit = (set: (v: string) => void) => (e: { target: { value: string } }) => { set(e.target.value); setDone(null); add.reset(); };

  return (
    <section className="stock-add">
      <Tabs label="How to add numbers" items={MODES} value={mode} onChange={pick} />

      {mode === "one" && (
        <div className="field"><label htmlFor="num-one">Number</label><input id="num-one" className="input" inputMode="tel" value={one} onChange={edit(setOne)} placeholder="02064730100" /></div>
      )}
      {mode === "range" && (
        <div className="stock-form">
          <div className="field"><label htmlFor="num-first">First number</label><input id="num-first" className="input" inputMode="tel" value={first} onChange={edit(setFirst)} placeholder="02064730100" /></div>
          <div className="field"><label htmlFor="num-last">Last number</label><input id="num-last" className="input" inputMode="tel" value={last} onChange={edit(setLast)} placeholder="02064730199" /></div>
        </div>
      )}
      {mode === "list" && (
        <div className="field"><label htmlFor="num-list">Numbers, one per line</label><textarea id="num-list" className="input" rows={8} value={list} onChange={edit(setList)} placeholder={"02064730100\n02064730105"} /></div>
      )}

      {picked.problem && <div className="alert alert--danger" role="alert" style={{ marginBottom: 12 }}>{picked.problem}</div>}
      {n > 0 && !picked.problem && (
        <p className="muted" style={{ marginBottom: 12 }}>
          {n === 1 ? formatMsisdn(picked.numbers[0]) : `${formatCount(n)} numbers, ${formatMsisdn(picked.numbers[0])} to ${formatMsisdn(picked.numbers[n - 1])}`}
        </p>
      )}
      {add.isError && <div className="alert alert--danger" role="alert" style={{ marginBottom: 12 }}>{add.error instanceof Error ? add.error.message : "Something went wrong"}</div>}
      <button type="button" className="btn" disabled={n === 0 || Boolean(picked.problem) || add.isPending} onClick={() => add.mutate(picked.numbers)}>
        {add.isPending ? "Adding..." : n > 1 ? `Add ${formatCount(n)} numbers` : "Add number"}
      </button>
      {done && (
        <div className="alert alert--warn" role="status" style={{ marginTop: 14 }}>
          Added {formatCount(done.added)} {done.added === 1 ? "number" : "numbers"}{done.skipped > 0 && `; ${formatCount(done.skipped)} already in stock`}. New numbers can be sold now.
        </div>
      )}
      <p className="muted stock-note">Only numbers in Ratelplus&apos;s own ranges are accepted. If one number is outside them, none is added: take those out and add the rest. SIMs are added under the SIMs tab.</p>
    </section>
  );
}
