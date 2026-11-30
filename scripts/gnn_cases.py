"""Independent simulated outcomes and point-in-time neighborhoods for the ranking experiment."""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from random import Random

from apps.api.app.graph.store import Case, Event

SPLIT_FAMILIES = {"train": (0, 1, 2), "validation": (3,), "test": (4,)}
EXPECTED_SIZES = {"train": 180, "validation": 60, "test": 60}


@dataclass(frozen=True)
class Example:
    case: Case
    label: int
    family: int


def generate(seed: int) -> dict[str, list[Example]]:
    rng = Random(seed)
    start = datetime(2026, 8, 1, tzinfo=UTC)
    data = {}
    for split, families in SPLIT_FAMILIES.items():
        rows = []
        for family in families:
            labels = [0] * 40 + [1] * 20
            rng.shuffle(labels)
            for index, label in enumerate(labels):
                as_of = start + timedelta(days=family * 7, hours=index)
                rows.append(Example(_simulate(rng, family, index, label, as_of), label, family))
        data[split] = rows
    return data


def _simulate(rng: Random, family: int, index: int, label: int, as_of: datetime) -> Case:
    prefix = f"S{family}-{index}"
    root = f"{prefix}-root"
    hub = f"{prefix}-hub"
    recipient_count = rng.randint(3, 6)
    recipients = [f"{prefix}-recipient-{i}" for i in range(recipient_count)]
    events = []

    def event(kind: str, source: str, target: str, minutes: int, amount: int | None = None):
        events.append(Event(
            f"{prefix}-e{len(events):03}", kind, source, target, as_of - timedelta(minutes=minutes), amount,
        ))

    # Outcome is assigned before observing features or running rules. Each mechanism overlaps
    # across labels to include benign lookalikes and suspicious cases with weak signals.
    pooled = rng.random() < (0.76 if label else 0.35)
    linked = rng.random() < (0.60 if label else 0.29)
    public_wifi = rng.random() < 0.55
    returns = rng.random() < (0.42 if label else 0.19)
    merchant = rng.random() < (0.28 if label else 0.50)
    account_kinds = ((hub, "merchant"),) if merchant else ()
    hop_delay = (8, 24, 15, 37, 19)[family]

    for i, recipient in enumerate(recipients):
        amount = rng.randint(2_000, 35_000) * 100
        first_time = 80 + rng.randint(0, 30) + i * 3
        event("transaction", root, recipient, first_time, amount)
        second_target = hub if pooled and (i < 2 or rng.random() < 0.8) else f"{prefix}-shop-{i}"
        event("transaction", recipient, second_target, first_time - hop_delay, amount * rng.randint(45, 97) // 100)
        if rng.random() < 0.65:
            event("transaction", f"{prefix}-client-{i}", recipient, first_time + 20, rng.randint(10_000, 900_000))
        device = f"{prefix}-device-shared" if linked and i < 2 else f"{prefix}-device-{i}"
        event("device_event", recipient, device, first_time + rng.randint(2, 30))
        if public_wifi:
            event("ip_event", recipient, f"{prefix}-wifi", first_time + 3)
    if returns and pooled:
        event("transaction", hub, root, 11, rng.randint(100_000, 5_000_000))
    if family in (1, 3, 4):
        event("transaction", hub, f"{prefix}-merchant-out", 9, rng.randint(50_000, 700_000))
    # Simulate late-arriving data. Features and baselines both ignore events after as_of.
    event("transaction", root, f"{prefix}-after", -10, 400_000)
    return Case(prefix, "Hồ sơ mô phỏng", root, "", as_of, tuple(events), account_kinds=account_kinds)


def neighborhood(case: Case) -> tuple[set[str], list[Event]]:
    events = case.events_in_window(case.as_of - timedelta(hours=24), case.as_of)
    nodes = {case.root}
    for _ in range(2):
        nearby = (event for event in events if nodes.intersection((event.source, event.target)))
        nodes |= {node for event in nearby for node in (event.source, event.target)}
    return nodes, [event for event in events if {event.source, event.target} <= nodes]
