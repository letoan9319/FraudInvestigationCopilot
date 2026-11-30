"""Versioned synthetic queues for point-in-time forwarding experiments."""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from random import Random

from apps.api.app.graph.store import Case, Event

PROTOCOL = "forwarding-queues-v1"
QUEUES_PER_FAMILY = 5
FRESH_TEST_QUEUES_PER_FAMILY = 15
CASES_PER_QUEUE = 32
SPLITS = {"train": (0, 1, 2, 3), "validation": (4, 5, 6), "test": (7, 8, 9, 10),
          "test_fresh": (11, 12, 13, 14)}
# Forwarding topology: shared sink, two sinks, disjoint sinks, cycle.
# Each held-out family combines a different topology, timing, and payment mix.
FAMILIES = (
    ("shared-retail", 0, 2, 0.25), ("split-payments", 1, 8, 0.20),
    ("disjoint-market", 2, 4, 0.45), ("cycle-wallet", 3, 12, 0.15),
    ("shared-wallet", 0, 6, 0.20), ("split-disbursements", 1, 1, 0.55),
    ("cycle-retail", 3, 9, 0.35), ("shared-settlement", 0, 15, 0.50),
    ("disjoint-disbursements", 2, 3, 0.40), ("split-market", 1, 7, 0.30),
    ("cycle-mixed", 3, 11, 0.25),
    ("split-payroll-fresh", 1, 13, 0.62), ("shared-wallet-fresh", 0, 0, 0.15),
    ("cycle-settlement-fresh", 3, 19, 0.48), ("disjoint-retail-fresh", 2, 10, 0.33),
)


@dataclass(frozen=True)
class RankedCase:
    case: Case
    label: int
    family: str
    queue: str
    control: str | None


def generate_split(split: str) -> list[RankedCase]:
    start = datetime(2025, 1, 1, tzinfo=UTC)
    result = []
    for family_index in SPLITS[split]:
        family = FAMILIES[family_index]
        queue_count = FRESH_TEST_QUEUES_PER_FAMILY if split == "test_fresh" else QUEUES_PER_FAMILY
        for queue_index in range(queue_count):
            rng = Random(22075 + 4999 * family_index + 173 * queue_index)
            queue = f"q{family_index:02}-{queue_index:02}"
            anchor = start + timedelta(days=10 * family_index + queue_index)
            labels = [1] * (6 + queue_index % 5) + [0] * (CASES_PER_QUEUE - 6 - queue_index % 5)
            rng.shuffle(labels)
            queue_delay = rng.randint(-5, 6)
            for index, label in enumerate(labels):
                result.append(simulate(rng, label, family, queue, index, anchor, queue_delay))
    return result


def simulate(rng: Random, label: int, family: tuple, queue: str, index: int,
             anchor: datetime, queue_delay: int) -> RankedCase:
    name, topology, family_delay, business_mix = family
    prefix = f"{queue}-c{index:02}"
    anchor += timedelta(minutes=index)
    root = prefix + "-root"
    hubs = [prefix + f"-hub{i}" for i in range(2)]
    accounts = [prefix + f"-a{i}" for i in range(rng.randint(3, 7))]
    control = None if label else rng.choices(
        ("wifi", "refund", "payroll", "merchant", None), (16, 13, 12, 20, 39),
    )[0]
    events = []

    def add(kind, source, target, age, amount=None, status="COMPLETED", channel="TRANSFER"):
        timestamp = anchor - timedelta(minutes=age)
        arrival = timestamp + timedelta(minutes=rng.choice((0, 0, 0, 1, 3, 9, 40)))
        event = Event(f"{prefix}-e{len(events):03}", kind, source, target, timestamp, amount, status, channel)
        events.append((event, arrival))

    shared_sink = rng.random() < (0.65 if label else 0.46)
    coordinated = rng.random() < (0.66 if label else 0.33)
    business = control in {"payroll", "merchant"} or rng.random() < business_mix
    wifi = control == "wifi" or rng.random() < 0.27
    delay_bias = rng.gauss(family_delay + queue_delay, 14)
    for member, account in enumerate(accounts):
        amount = rng.randint(2, 38) * 100_000
        age = rng.randint(53, 190)
        internal = coordinated and rng.random() < 0.65
        channel = "PAYROLL" if control == "payroll" and rng.random() < 0.85 else "TRANSFER"
        add("transaction", root, account, age, amount, channel=channel)
        add("transaction", prefix + f"-p{member}", account, age + rng.randint(30, 110), amount // 4)
        if internal:
            device = prefix + "-shared"
        else:
            device = prefix + f"-device{member}"
        add("device_event", account, device, age + rng.randint(-15, 36))
        if wifi:
            add("ip_event", account, prefix + "-wifi", age + rng.randint(-5, 15))
        if shared_sink and topology != 2:
            destination = hubs[member % (2 if topology == 1 else 1)]
        else:
            destination = prefix + f"-sink{member}"
        # Timing is noisy and overlaps both outcomes. Correlation with local
        # coordination is stronger than any global time cutoff.
        fast = rng.random() < (0.77 if label and internal else 0.34 if label else 0.30)
        if control == "merchant":
            fast = rng.random() < 0.59
        delay = rng.randint(1, 22) if fast else rng.randint(7, 100)
        delay = max(1, round(delay + (0.22 if fast else 0.5) * delay_bias))
        if rng.random() < 0.15:
            delay = -rng.randint(1, 42)
        status = rng.choices(("COMPLETED", "FAILED", "PENDING"), (88, 7, 5))[0]
        refund = control == "refund" and member == 0 or rng.random() < 0.065
        if refund:
            destination = root
        add("transaction", account, destination, age - delay,
            round(amount * rng.uniform(0.25, 1.07)), status, "REFUND" if refund else "TRANSFER")
        if topology == 3 and destination in hubs and rng.random() < 0.45:
            add("transaction", destination, root, age - delay - rng.randint(2, 30), amount // 3)
    add("transaction", root, prefix + "-future", -3, 150_000)
    add("transaction", root, prefix + "-recorded-late", 1, 110_000)
    delayed, _ = events[-1]
    events[-1] = (delayed, anchor + timedelta(minutes=2))
    # Every method receives exactly the snapshot available at prediction time.
    facts = tuple(event for event, arrival in events if event.ts <= anchor and arrival <= anchor)
    case = Case(prefix, "Hồ sơ mô phỏng", root, "", anchor, facts,
                account_kinds=tuple((hub, "merchant") for hub in hubs) if business else ())
    return RankedCase(case, label, name, queue, control)
