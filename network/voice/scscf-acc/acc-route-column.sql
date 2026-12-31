-- The carrier route of a call, on the S-CSCF's accounting tables (2026-12-31, network/voice/call-route).
-- Run once in the `scscf` schema, BEFORE the S-CSCF starts with `route=$avp(ratel_route)` in `db_extra`: a column
-- named there that does not exist makes every record fail. The S-CSCF that is running before the change names its
-- columns, so adding this one first does it no harm.
--
--   docker exec -i mysql mysql -uroot scscf < acc-route-column.sql
--
-- MySQL has no ADD COLUMN IF NOT EXISTS: a second run stops with "Duplicate column name", which is the right answer.
--
-- route: what the trunk gateway said about the call, or '' for a call that touched no carrier.
--   'ICN'            a call that came in from that carrier
--   'ICN=200'        a call we sent to that carrier, and the carrier's own final code
--   'ICN=503,MKEL=200'  the same once more than one carrier is tried: in order, the last one carried or ended the call
ALTER TABLE acc
  ADD COLUMN route VARCHAR(96) NOT NULL DEFAULT '';

ALTER TABLE missed_calls
  ADD COLUMN route VARCHAR(96) NOT NULL DEFAULT '';
