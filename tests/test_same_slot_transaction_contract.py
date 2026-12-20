"""Executable design fixture, not a filesystem adapter, recovery authority or CLI.

The four locations below are independently verified observations. None means a
positively absent name in a trusted, identifiable parent; UNREADABLE does not.
Run directly with Python. No project, disk or network inputs or writes.
"""

from dataclasses import dataclass, replace
from itertools import product
import unittest


MANUAL = "stop; preserve all entries for inspection"
READY = "original active; proposed tree staged"
GAP = "active slot empty; original parked"
VISIBLE = "proposed active; successor receipt missing"
SEALED = "proposed active; exact successor receipt recorded"
UNREADABLE = object()


@dataclass(frozen=True)
class Tree:
    # Opaque directory identity in addition to verified exact file contents.
    volume: str
    file_id: str
    markdown: bytes
    license_name: str
    license_bytes: bytes


@dataclass(frozen=True)
class Intent:
    operation: str
    original: Tree
    proposed: Tree
    # These IDs stand for canonical receipts already validated against checkout,
    # slot, both reviewed pins/files, parent generation and unique operation.
    parent: str
    successor: str


@dataclass(frozen=True)
class Seen:
    active: object
    staged: object
    parked: object
    head: object


def status(intent, seen):
    """Classify only. A result is not authorization to perform another step."""
    a, b = intent.original, intent.proposed
    if (not a.volume or a.volume != b.volume or not a.file_id or not b.file_id
            or a.file_id == b.file_id or not intent.parent or not intent.successor
            or intent.parent == intent.successor
            or (a.markdown, a.license_name, a.license_bytes)
            == (b.markdown, b.license_name, b.license_bytes)):
        return MANUAL
    return {
        Seen(a, b, None, intent.parent): READY,
        Seen(None, b, a, intent.parent): GAP,
        Seen(b, None, a, intent.parent): VISIBLE,
        Seen(b, None, a, intent.successor): SEALED,
    }.get(seen, MANUAL)


def select_current(anchor, lineage, journals):
    """Select only after authenticating local inputs. Lineage is the complete
    bounded inventory of canonical receipt links, in sequence, not an arbitrary
    chosen path; the adapter must reject omissions, forks, unsafe entries, etc.
    Tokens stand for independently validated transaction and receipt identities.
    """
    if not anchor:
        return None
    head, seen_receipts, sealed = anchor, {anchor}, {}
    for parent, successor, operation in lineage:
        if (not operation or not successor or parent != head or successor in seen_receipts
                or operation in sealed):
            return None
        head = successor
        seen_receipts.add(successor)
        sealed[operation] = (parent, successor)
    pending, by_op = None, {}
    for journal in journals:
        op = journal.operation
        if not op or not journal.successor or op in by_op:
            return None
        by_op[op] = journal
        if op in sealed:
            if sealed[op] != (journal.parent, journal.successor):
                return None
        elif pending is not None or journal.parent != head or journal.successor in seen_receipts:
            return None
        else:
            pending = journal
    if not sealed.keys() <= by_op.keys():
        return None  # This design retains the immutable intent for every seal.
    return head, pending, by_op[lineage[-1][2]] if lineage else None


def inspect_selected(selected, snapshot, resume_operation=None):
    if selected is None or selected[0] != snapshot.head:
        return MANUAL
    _, pending, tip = selected
    if resume_operation is not None and (pending is None or resume_operation != pending.operation):
        return MANUAL  # Deny the stale request, not an independent current check.
    current = pending if pending is not None else tip
    return status(current, snapshot) if current is not None else "verify legacy anchor normally"


class TransactionContract(unittest.TestCase):
    def setUp(self):
        self.a = Tree("volume", "dir-A", b"A", "LICENSE", b"terms 1")
        self.b = Tree("volume", "dir-B", b"B", "LICENSE.md", b"terms 2")
        self.tx = Intent("update-1", self.a, self.b, "anchor", "successor-1")

    def test_crashes_before_and_after_each_logical_publication(self):
        # Symbolically apply the three namespace operations in order. No real
        # filesystem mutation. A second crash at the same boundary is a no-op.
        active, staging, parked, head = self.a, self.b, None, self.tx.parent
        trace = [Seen(active, staging, parked, head)]
        active, parked = None, active
        trace.append(Seen(active, staging, parked, head))
        active, staging = staging, None
        trace.append(Seen(active, staging, parked, head))
        head = self.tx.successor
        trace.append(Seen(active, staging, parked, head))
        for snap, expected in zip(trace, (READY, GAP, VISIBLE, SEALED)):
            for _ in range(2):
                self.assertEqual(status(self.tx, snap), expected)

    def test_all_other_observations_stop_in_small_finite_domain(self):
        # Independent invariant: three distinct legal physical shapes and one
        # extra valid receipt state. Every mixed, duplicated, lost or foreign
        # entry, stale/fork head, or inspection error must stop.
        copied = replace(self.a, file_id="foreign-same-content")
        changed_license = replace(self.b, license_bytes=b"not reviewed")
        nodes = (None, self.a, self.b, copied, changed_license, UNREADABLE)
        heads = (self.tx.parent, self.tx.successor, "fork", UNREADABLE)
        counts = {}
        for active, staged, parked, head in product(nodes, nodes, nodes, heads):
            tag = status(self.tx, Seen(active, staged, parked, head))
            counts[tag] = counts.get(tag, 0) + 1
        self.assertEqual(counts, {READY: 1, GAP: 1, VISIBLE: 1, SEALED: 1, MANUAL: 860})

    def test_no_adoption_of_matching_foreign_or_unreadable_target(self):
        for value in (replace(self.a, file_id="replacement"),
                      replace(self.b, file_id="replacement"), UNREADABLE):
            self.assertEqual(status(self.tx, Seen(value, self.b, self.a, self.tx.parent)), MANUAL)

    def test_both_files_matter_even_when_directory_id_is_unchanged(self):
        foreign = (replace(self.b, markdown=b"changed"),
                   replace(self.b, license_name="OTHER"),
                   replace(self.b, license_bytes=b"different"))
        for item in foreign:
            self.assertEqual(status(self.tx, Seen(item, None, self.a, self.tx.successor)), MANUAL)
        # A legitimate license-only change is not a no-op and must be reviewed.
        license_only = replace(self.b, markdown=self.a.markdown)
        tx = replace(self.tx, proposed=license_only)
        self.assertEqual(status(tx, Seen(self.a, license_only, None, tx.parent)), READY)

    def test_unproven_or_degenerate_intents_do_not_admit_a_transaction(self):
        for tx in (replace(self.tx, successor=self.tx.parent), replace(self.tx, successor=""),
                   replace(self.tx, proposed=replace(self.b, volume="another")),
                   replace(self.tx, original=replace(self.a, file_id="")),
                   replace(self.tx, proposed=replace(self.b, file_id=self.a.file_id)),
                   replace(self.tx, proposed=replace(self.a, file_id="different-but-same-bytes"))):
            self.assertEqual(status(tx, Seen(tx.original, tx.proposed, None, tx.parent)), MANUAL)

    def test_receipt_is_not_proof_of_directory_publication(self):
        self.assertEqual(status(self.tx, Seen(self.a, self.b, None, self.tx.successor)), MANUAL)
        self.assertEqual(status(self.tx, Seen(None, self.b, self.a, self.tx.successor)), MANUAL)
        self.assertEqual(status(self.tx, Seen(self.b, None, self.a, "fork")), MANUAL)

    def test_two_generations_retire_old_intent_without_blocking_current_verification(self):
        fwd = self.tx
        rev = Intent("rollback-2", self.b, replace(self.a, file_id="dir-C"), fwd.successor, "successor-2")
        first = [(fwd.parent, fwd.successor, fwd.operation)]
        both = first + [(rev.parent, rev.successor, rev.operation)]
        held = [rev, fwd]  # Directory enumeration order must not select a journal.
        in_progress = select_current(fwd.parent, first, held)
        gap = Seen(None, rev.proposed, rev.original, rev.parent)
        self.assertEqual(inspect_selected(in_progress, gap), GAP)
        self.assertEqual(inspect_selected(in_progress, gap, fwd.operation), MANUAL)
        self.assertEqual(inspect_selected(in_progress, gap, rev.operation), GAP)
        done = select_current(fwd.parent, both, held)
        live = Seen(rev.proposed, None, rev.original, rev.successor)
        self.assertEqual(inspect_selected(done, live), SEALED)
        for old in (fwd.operation, rev.operation):
            self.assertEqual(inspect_selected(done, live, old), MANUAL)
        # A different or duplicated pending intent, a broken chain, or a
        # substituted historical successor is not a retired, matching intent.
        self.assertIsNone(select_current(fwd.parent, first, held + [replace(rev, operation="other")]))
        self.assertIsNone(select_current(fwd.parent, both[::-1], held))
        self.assertIsNone(select_current(fwd.parent, both, [rev, replace(fwd, successor="other")]))
        self.assertIsNone(select_current(fwd.parent, both, [rev]))

    def test_rollback_is_fresh_transaction_not_reuse_of_original_intent(self):
        a2 = replace(self.a, file_id="dir-C")
        reverse = Intent("rollback-2", self.b, a2, self.tx.successor, "successor-2")
        start = Seen(self.b, a2, None, reverse.parent)
        done = Seen(a2, None, self.b, reverse.successor)
        self.assertEqual(status(reverse, start), READY)
        self.assertEqual(status(reverse, done), SEALED)
        # Even byte-identical A after rollback cannot reopen the old A->B intent.
        self.assertEqual(status(self.tx, done), MANUAL)
        self.assertEqual(status(reverse, replace(start, head=self.tx.parent)), MANUAL)


if __name__ == "__main__":
    unittest.main()
